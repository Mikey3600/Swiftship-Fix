"""Reconciliation engine and summary queries implementing docs/SPEC.md."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from swiftship.config import CONTRACTED_RATES_USD, DEFAULT_AS_OF, STALLED_EVENT_TYPES
from swiftship.db import init_db
from swiftship.parsing import parse_timestamp


def _parse_utc(ts: str) -> datetime:
    normalized = parse_timestamp(ts)
    return datetime.fromisoformat(normalized[:-1] + "+00:00").astimezone(timezone.utc)


def _pct_cents(value_usd_cents: int, tier: str) -> int:
    pct = Decimal("0.10") if tier == "Enterprise" else Decimal("0.05")
    return int((Decimal(value_usd_cents) * pct).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _events_by_order(conn: sqlite3.Connection) -> dict[str, list[dict[str, Any]]]:
    rows = conn.execute(
        "SELECT event_id, order_id, event_type, event_time FROM events ORDER BY event_time ASC, event_id ASC"
    ).fetchall()
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(row["order_id"], []).append(dict(row))
    return grouped


def _load_orders(conn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT order_id, tier, carrier, value_cents, currency, value_usd_cents, promised_at, status
        FROM orders
        ORDER BY order_id ASC
        """
    ).fetchall()
    return {row["order_id"]: dict(row) for row in rows}


def _load_invoices(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT invoice_id, order_id, carrier, amount_cents, currency, amount_usd_cents, record_type
        FROM invoices
        ORDER BY invoice_id ASC
        """
    ).fetchall()
    return [dict(row) for row in rows]


def _make_exception(
    exc_type: str,
    subtype: str,
    order_id: str,
    carrier: str,
    tier: str,
    impact_cents: int,
    evidence: dict[str, Any],
) -> dict[str, Any]:
    return {
        "type": exc_type,
        "subtype": subtype,
        "order_id": order_id,
        "carrier": carrier,
        "tier": tier,
        "impact_cents": int(impact_cents),
        "evidence": json.dumps(evidence, sort_keys=True),
    }


def find_sla_breaches(
    orders: dict[str, dict[str, Any]],
    events_by_order: dict[str, list[dict[str, Any]]],
    refund_claims_by_order: dict[str, list[dict[str, Any]]],
    as_of_dt: datetime,
) -> list[dict[str, Any]]:
    """Detect non-cancelled orders delivered after promised_at or undelivered past promised_at."""
    results: list[dict[str, Any]] = []
    as_of_iso = as_of_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    for order_id, order in orders.items():
        if order["status"] == "cancelled":
            continue

        promised_dt = _parse_utc(order["promised_at"])
        order_events = events_by_order.get(order_id, [])
        delivered_events = [e for e in order_events if e["event_type"] == "Delivered"]

        breached = False
        subtype = ""
        delivered_at: str | None = None

        if delivered_events:
            first_delivered = delivered_events[0]
            delivered_dt = _parse_utc(first_delivered["event_time"])
            if delivered_dt > promised_dt:
                breached = True
                subtype = "late_delivery"
                delivered_at = first_delivered["event_time"]
        elif as_of_dt > promised_dt:
            breached = True
            subtype = "missed_delivery"

        if not breached:
            continue

        claims = refund_claims_by_order.get(order_id, [])
        if claims:
            impact_cents = sum(c["amount_usd_cents"] for c in claims)
            impact_source = "refund_claim"
            claim_ids = [c["invoice_id"] for c in claims]
        else:
            impact_cents = _pct_cents(order["value_usd_cents"], order["tier"])
            impact_source = "tier_penalty"
            claim_ids = []

        results.append(
            _make_exception(
                exc_type="sla_breach",
                subtype=subtype,
                order_id=order_id,
                carrier=order["carrier"],
                tier=order["tier"],
                impact_cents=impact_cents,
                evidence={
                    "promised_at": order["promised_at"],
                    "delivered_at": delivered_at,
                    "as_of": as_of_iso,
                    "order_value_usd_cents": order["value_usd_cents"],
                    "impact_source": impact_source,
                    "refund_claim_ids": claim_ids,
                    "impact_cents": impact_cents,
                },
            )
        )

    return results


def find_billing_overcharges(
    orders: dict[str, dict[str, Any]],
    invoices: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Detect duplicate invoices, cancelled orders billed, and rate variance above tolerance."""
    results: list[dict[str, Any]] = []
    seen_charge_keys: dict[tuple[str, int, str], str] = {}

    for inv in invoices:
        if inv["record_type"] != "carrier_charge":
            continue

        order_id = inv["order_id"]
        if order_id not in orders:
            # Orphans are handled by find_orphans
            continue

        order = orders[order_id]
        sig = (order_id, inv["amount_cents"], inv["currency"])

        # Duplicate billing: flag ONLY as duplicate
        if sig in seen_charge_keys:
            results.append(
                _make_exception(
                    exc_type="billing_overcharge",
                    subtype="duplicate",
                    order_id=order_id,
                    carrier=inv["carrier"],
                    tier=order["tier"],
                    impact_cents=inv["amount_usd_cents"],
                    evidence={
                        "invoice_id": inv["invoice_id"],
                        "original_invoice_id": seen_charge_keys[sig],
                        "amount_cents": inv["amount_cents"],
                        "currency": inv["currency"],
                        "amount_usd_cents": inv["amount_usd_cents"],
                    },
                )
            )
            continue

        seen_charge_keys[sig] = inv["invoice_id"]

        # Cancelled order billed: whole invoice impact
        if order["status"] == "cancelled":
            results.append(
                _make_exception(
                    exc_type="billing_overcharge",
                    subtype="cancelled_order_billed",
                    order_id=order_id,
                    carrier=inv["carrier"],
                    tier=order["tier"],
                    impact_cents=inv["amount_usd_cents"],
                    evidence={
                        "invoice_id": inv["invoice_id"],
                        "order_status": order["status"],
                        "amount_cents": inv["amount_cents"],
                        "currency": inv["currency"],
                        "amount_usd_cents": inv["amount_usd_cents"],
                    },
                )
            )
            continue

        # Rate variance against contracted rate
        contracted_usd = CONTRACTED_RATES_USD.get(inv["carrier"])
        if contracted_usd is None:
            continue

        contracted_cents = int((contracted_usd * Decimal("100")).quantize(Decimal("1")))
        tolerance_cents = max(
            500,
            int((Decimal(contracted_cents) * Decimal("0.02")).quantize(Decimal("1"), rounding=ROUND_HALF_UP)),
        )
        diff_cents = inv["amount_usd_cents"] - contracted_cents
        if diff_cents > tolerance_cents:
            results.append(
                _make_exception(
                    exc_type="billing_overcharge",
                    subtype="rate_variance",
                    order_id=order_id,
                    carrier=inv["carrier"],
                    tier=order["tier"],
                    impact_cents=diff_cents,
                    evidence={
                        "invoice_id": inv["invoice_id"],
                        "billed_usd_cents": inv["amount_usd_cents"],
                        "contracted_usd_cents": contracted_cents,
                        "tolerance_cents": tolerance_cents,
                        "variance_cents": diff_cents,
                        "currency": inv["currency"],
                        "original_amount_cents": inv["amount_cents"],
                    },
                )
            )

    return results


def find_stalled_shipments(
    orders: dict[str, dict[str, Any]],
    events_by_order: dict[str, list[dict[str, Any]]],
    sla_breached_order_ids: set[str],
    as_of_dt: datetime,
) -> list[dict[str, Any]]:
    """Detect shipments whose latest event is in-flight and more than 48 hours before as_of."""
    results: list[dict[str, Any]] = []
    as_of_iso = as_of_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    cutoff = as_of_dt - timedelta(hours=48)

    for order_id, order in orders.items():
        if order["status"] == "cancelled":
            continue
        order_events = events_by_order.get(order_id, [])
        if not order_events:
            continue

        latest = order_events[-1]
        if latest["event_type"] not in STALLED_EVENT_TYPES:
            continue

        latest_dt = _parse_utc(latest["event_time"])
        if latest_dt >= cutoff:
            continue

        already_sla = order_id in sla_breached_order_ids
        impact_cents = 0 if already_sla else _pct_cents(order["value_usd_cents"], order["tier"])
        hours_since = int((as_of_dt - latest_dt).total_seconds() // 3600)

        results.append(
            _make_exception(
                exc_type="stalled",
                subtype="stalled_in_transit",
                order_id=order_id,
                carrier=order["carrier"],
                tier=order["tier"],
                impact_cents=impact_cents,
                evidence={
                    "latest_event_id": latest["event_id"],
                    "latest_event_type": latest["event_type"],
                    "latest_event_time": latest["event_time"],
                    "as_of": as_of_iso,
                    "hours_stalled": hours_since,
                    "zeroed_by_sla_breach": already_sla,
                    "order_value_usd_cents": order["value_usd_cents"],
                    "impact_cents": impact_cents,
                },
            )
        )

    return results


def find_orphans(
    orders: dict[str, dict[str, Any]],
    events_by_order: dict[str, list[dict[str, Any]]],
    invoices: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Detect tracking or billing records referencing no valid ERP order."""
    results: list[dict[str, Any]] = []

    for inv in invoices:
        order_id = inv["order_id"]
        if order_id in orders:
            continue
        impact_cents = inv["amount_usd_cents"] if inv["record_type"] == "carrier_charge" else 0
        results.append(
            _make_exception(
                exc_type="orphan",
                subtype="billing_orphan",
                order_id=order_id,
                carrier=inv["carrier"],
                tier="UNKNOWN",
                impact_cents=impact_cents,
                evidence={
                    "invoice_id": inv["invoice_id"],
                    "record_type": inv["record_type"],
                    "amount_cents": inv["amount_cents"],
                    "currency": inv["currency"],
                    "amount_usd_cents": inv["amount_usd_cents"],
                    "missing": "order",
                },
            )
        )

    for order_id, order_events in events_by_order.items():
        if order_id in orders:
            continue
        latest = order_events[-1]
        results.append(
            _make_exception(
                exc_type="orphan",
                subtype="tracking_orphan",
                order_id=order_id,
                carrier="UNKNOWN",
                tier="UNKNOWN",
                impact_cents=0,
                evidence={
                    "event_ids": [e["event_id"] for e in order_events],
                    "latest_event_type": latest["event_type"],
                    "latest_event_time": latest["event_time"],
                    "missing": "order",
                },
            )
        )

    return results


def find_conflicts(
    orders: dict[str, dict[str, Any]],
    events_by_order: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    """Detect non-Delivered events after Delivered, or shipment events on cancelled orders."""
    results: list[dict[str, Any]] = []

    for order_id, order in orders.items():
        order_events = events_by_order.get(order_id, [])
        if not order_events:
            continue

        if order["status"] == "cancelled":
            results.append(
                _make_exception(
                    exc_type="conflict",
                    subtype="event_on_cancelled_order",
                    order_id=order_id,
                    carrier=order["carrier"],
                    tier=order["tier"],
                    impact_cents=0,
                    evidence={
                        "event_ids": [e["event_id"] for e in order_events],
                        "event_times": [e["event_time"] for e in order_events],
                        "order_status": "cancelled",
                    },
                )
            )
            continue

        delivered_dt: datetime | None = None
        delivered_event: dict[str, Any] | None = None
        for ev in order_events:
            ev_dt = _parse_utc(ev["event_time"])
            if ev["event_type"] == "Delivered":
                if delivered_dt is None:
                    delivered_dt = ev_dt
                    delivered_event = ev
            elif delivered_dt is not None and ev_dt > delivered_dt:
                results.append(
                    _make_exception(
                        exc_type="conflict",
                        subtype="event_after_delivered",
                        order_id=order_id,
                        carrier=order["carrier"],
                        tier=order["tier"],
                        impact_cents=0,
                        evidence={
                            "delivered_event_id": delivered_event["event_id"] if delivered_event else None,
                            "delivered_at": delivered_event["event_time"] if delivered_event else None,
                            "conflicting_event_id": ev["event_id"],
                            "conflicting_event_type": ev["event_type"],
                            "conflicting_event_time": ev["event_time"],
                        },
                    )
                )

    return results


def reconcile(conn: sqlite3.Connection, as_of: str = DEFAULT_AS_OF) -> list[dict[str, Any]]:
    """Run all reconciliation checks and replace the exceptions table atomically."""
    init_db(conn)
    as_of_dt = _parse_utc(as_of)
    orders = _load_orders(conn)
    events_by_order = _events_by_order(conn)
    invoices = _load_invoices(conn)

    refund_claims_by_order: dict[str, list[dict[str, Any]]] = {}
    for inv in invoices:
        if inv["record_type"] == "refund_claim":
            refund_claims_by_order.setdefault(inv["order_id"], []).append(inv)

    sla = find_sla_breaches(orders, events_by_order, refund_claims_by_order, as_of_dt)
    sla_order_ids = {exc["order_id"] for exc in sla}
    billing = find_billing_overcharges(orders, invoices)
    stalled = find_stalled_shipments(orders, events_by_order, sla_order_ids, as_of_dt)
    orphans = find_orphans(orders, events_by_order, invoices)
    conflicts = find_conflicts(orders, events_by_order)

    all_exceptions = sla + billing + stalled + orphans + conflicts

    conn.execute("DELETE FROM exceptions")
    conn.executemany(
        """
        INSERT INTO exceptions (type, subtype, order_id, carrier, tier, impact_cents, evidence)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                exc["type"],
                exc["subtype"],
                exc["order_id"],
                exc["carrier"],
                exc["tier"],
                exc["impact_cents"],
                exc["evidence"],
            )
            for exc in all_exceptions
        ],
    )
    conn.commit()
    return all_exceptions


def _filter_clause(
    carrier: str | None = None,
    tier: str | None = None,
    exc_type: str | None = None,
) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if carrier and carrier != "All":
        clauses.append("carrier = ?")
        params.append(carrier)
    if tier and tier != "All":
        clauses.append("tier = ?")
        params.append(tier)
    if exc_type and exc_type != "All":
        clauses.append("type = ?")
        params.append(exc_type)
    if not clauses:
        return "", params
    return "WHERE " + " AND ".join(clauses), params


def get_exceptions(
    conn: sqlite3.Connection,
    carrier: str | None = None,
    tier: str | None = None,
    exc_type: str | None = None,
) -> list[dict[str, Any]]:
    where_sql, params = _filter_clause(carrier, tier, exc_type)
    rows = conn.execute(
        f"""
        SELECT exception_id, type, subtype, order_id, carrier, tier, impact_cents, evidence
        FROM exceptions
        {where_sql}
        ORDER BY impact_cents DESC, type ASC, order_id ASC
        """,
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def get_total_at_risk(
    conn: sqlite3.Connection,
    carrier: str | None = None,
    tier: str | None = None,
    exc_type: str | None = None,
) -> int:
    where_sql, params = _filter_clause(carrier, tier, exc_type)
    row = conn.execute(
        f"SELECT COALESCE(SUM(impact_cents), 0) FROM exceptions {where_sql}",
        params,
    ).fetchone()
    return int(row[0])


def get_by_type(
    conn: sqlite3.Connection,
    carrier: str | None = None,
    tier: str | None = None,
    exc_type: str | None = None,
) -> dict[str, int]:
    where_sql, params = _filter_clause(carrier, tier, exc_type)
    rows = conn.execute(
        f"""
        SELECT type, COALESCE(SUM(impact_cents), 0) AS total_cents
        FROM exceptions
        {where_sql}
        GROUP BY type
        ORDER BY total_cents DESC, type ASC
        """,
        params,
    ).fetchall()
    return {row["type"]: int(row["total_cents"]) for row in rows}


def get_by_carrier(
    conn: sqlite3.Connection,
    carrier: str | None = None,
    tier: str | None = None,
    exc_type: str | None = None,
) -> dict[str, int]:
    where_sql, params = _filter_clause(carrier, tier, exc_type)
    rows = conn.execute(
        f"""
        SELECT carrier, COALESCE(SUM(impact_cents), 0) AS total_cents
        FROM exceptions
        {where_sql}
        GROUP BY carrier
        HAVING total_cents > 0
        ORDER BY total_cents DESC, carrier ASC
        """,
        params,
    ).fetchall()
    return {row["carrier"]: int(row["total_cents"]) for row in rows}


def get_top_fixes(
    conn: sqlite3.Connection,
    limit: int = 3,
    carrier: str | None = None,
    tier: str | None = None,
    exc_type: str | None = None,
) -> list[dict[str, Any]]:
    where_sql, params = _filter_clause(carrier, tier, exc_type)
    rows = conn.execute(
        f"""
        SELECT type, COUNT(*) AS count, COALESCE(SUM(impact_cents), 0) AS impact_cents
        FROM exceptions
        {where_sql}
        GROUP BY type
        ORDER BY impact_cents DESC, type ASC
        LIMIT ?
        """,
        [*params, limit],
    ).fetchall()
    return [
        {"type": row["type"], "count": int(row["count"]), "impact_cents": int(row["impact_cents"])}
        for row in rows
    ]


def get_kpis(
    conn: sqlite3.Connection,
    carrier: str | None = None,
    tier: str | None = None,
    exc_type: str | None = None,
) -> dict[str, Any]:
    total_at_risk_cents = get_total_at_risk(conn, carrier, tier, exc_type)

    # Non-cancelled orders denominator (respecting carrier and tier filters)
    ord_clauses = ["status != 'cancelled'"]
    ord_params: list[Any] = []
    if carrier and carrier != "All":
        ord_clauses.append("carrier = ?")
        ord_params.append(carrier)
    if tier and tier != "All":
        ord_clauses.append("tier = ?")
        ord_params.append(tier)
    non_cancelled_orders = int(
        conn.execute(
            f"SELECT COUNT(*) FROM orders WHERE {' AND '.join(ord_clauses)}",
            ord_params,
        ).fetchone()[0]
    )

    sla_where, sla_params = _filter_clause(carrier, tier, exc_type)
    sla_prefix = f"{sla_where} AND " if sla_where else "WHERE "
    breached_orders = int(
        conn.execute(
            f"SELECT COUNT(DISTINCT order_id) FROM exceptions {sla_prefix}type = 'sla_breach'",
            sla_params,
        ).fetchone()[0]
    )
    sla_breach_rate = (breached_orders / non_cancelled_orders) if non_cancelled_orders > 0 else 0.0

    overcharge_row = conn.execute(
        f"""
        SELECT COUNT(*), COALESCE(SUM(impact_cents), 0)
        FROM exceptions
        {sla_prefix}type = 'billing_overcharge'
        """,
        sla_params,
    ).fetchone()
    overcharge_count = int(overcharge_row[0])
    overcharge_cents = int(overcharge_row[1])

    quarantine_count = int(conn.execute("SELECT COUNT(*) FROM quarantine").fetchone()[0])

    return {
        "total_at_risk_cents": total_at_risk_cents,
        "breached_orders": breached_orders,
        "non_cancelled_orders": non_cancelled_orders,
        "sla_breach_rate": sla_breach_rate,
        "overcharge_count": overcharge_count,
        "overcharge_cents": overcharge_cents,
        "quarantine_count": quarantine_count,
    }


def get_filter_options(conn: sqlite3.Connection) -> dict[str, list[str]]:
    carriers = [
        r[0]
        for r in conn.execute(
            "SELECT DISTINCT carrier FROM exceptions ORDER BY carrier ASC"
        ).fetchall()
    ]
    tiers = [
        r[0]
        for r in conn.execute(
            "SELECT DISTINCT tier FROM exceptions ORDER BY tier ASC"
        ).fetchall()
    ]
    types = [
        r[0]
        for r in conn.execute(
            "SELECT DISTINCT type FROM exceptions ORDER BY type ASC"
        ).fetchall()
    ]
    return {"carriers": carriers, "tiers": tiers, "types": types}


def get_record_details(conn: sqlite3.Connection, order_id: str) -> dict[str, Any]:
    order_row = conn.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
    event_rows = conn.execute(
        "SELECT * FROM events WHERE order_id = ? ORDER BY event_time ASC, event_id ASC",
        (order_id,),
    ).fetchall()
    invoice_rows = conn.execute(
        "SELECT * FROM invoices WHERE order_id = ? ORDER BY invoice_id ASC",
        (order_id,),
    ).fetchall()
    return {
        "order": dict(order_row) if order_row else None,
        "events": [dict(r) for r in event_rows],
        "invoices": [dict(r) for r in invoice_rows],
    }


def get_quarantine_records(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT source, raw_record, reason FROM quarantine ORDER BY source ASC, reason ASC"
    ).fetchall()
    return [dict(r) for r in rows]
