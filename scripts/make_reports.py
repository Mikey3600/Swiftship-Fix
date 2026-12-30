"""Generate deterministic Markdown diagnosis and email templates from SQLite.

No LLM is used. Every order ID, invoice ID, timestamp, and dollar figure comes
directly from the database and docs/SPEC.md constants.

Usage:
    python scripts/make_reports.py --db swiftship.db --out docs
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from swiftship.config import CONTRACTED_RATES_USD, DEFAULT_AS_OF
from swiftship.db import connect_db
from swiftship.ingest import ingest_folder
from swiftship.parsing import parse_timestamp
from swiftship.reconcile import get_record_details, reconcile


def _fmt_usd(cents: int) -> str:
    return f"${Decimal(cents) / Decimal(100):,.2f}"


def _due_date(as_of: str, days: int) -> str:
    dt = datetime.fromisoformat(parse_timestamp(as_of)[:-1] + "+00:00").astimezone(timezone.utc)
    return (dt + timedelta(days=days)).strftime("%Y-%m-%d")


def _contracted_cents(carrier: str) -> int | None:
    rate = CONTRACTED_RATES_USD.get(carrier)
    if rate is None:
        return None
    return int(rate * Decimal(100))


def _describe_exception(
    exc: dict[str, Any],
    details: dict[str, Any],
    as_of: str,
) -> tuple[str, str, str]:
    """Return (plain_english_cause, invoice_vs_contracted, next_action)."""
    ev = json.loads(exc["evidence"])
    order = details["order"]
    events = details["events"]
    invoices = details["invoices"]
    charges = [inv for inv in invoices if inv["record_type"] == "carrier_charge"]

    if charges:
        inv = charges[0]
        contracted = _contracted_cents(inv["carrier"])
        if contracted is not None:
            inv_line = (
                f"Invoice `{inv['invoice_id']}` billed {_fmt_usd(inv['amount_usd_cents'])} "
                f"against contracted rate {_fmt_usd(contracted)} ({inv['carrier']})."
            )
        else:
            inv_line = (
                f"Invoice `{inv['invoice_id']}` billed {_fmt_usd(inv['amount_usd_cents'])} "
                f"(no contracted rate on file for `{inv['carrier']}`)."
            )
    else:
        inv_line = "No `carrier_charge` invoice is on file for this order."

    etype = exc["type"]
    subtype = exc["subtype"]

    if etype == "sla_breach":
        if subtype == "late_delivery":
            cause = (
                f"Order `{exc['order_id']}` was delivered at `{ev['delivered_at']}`, "
                f"which is after the promised time `{ev['promised_at']}`. "
                f"The tracking feed does not record the underlying reason for the delay."
            )
        else:
            latest_note = (
                f"The latest recorded event is `{events[-1]['event_type']}` at `{events[-1]['event_time']}`."
                if events
                else "No tracking events are recorded for this order."
            )
            cause = (
                f"Order `{exc['order_id']}` was still undelivered at snapshot `{ev['as_of']}`, "
                f"past the promised time `{ev['promised_at']}`. {latest_note} "
                f"The data does not show why delivery has not completed."
            )
        action = (
            f"Send the customer update and review credit/claim of {_fmt_usd(exc['impact_cents'])} "
            f"by `{_due_date(as_of, 2)}`."
        )
        return cause, inv_line, action

    if etype == "stalled":
        cause = (
            f"Order `{exc['order_id']}` has latest event `{ev['latest_event_type']}` "
            f"(`{ev['latest_event_id']}`) at `{ev['latest_event_time']}`, which is "
            f"{ev['hours_stalled']} hours before snapshot `{ev['as_of']}` (more than 48 hours). "
            f"The data does not show why tracking scans stopped."
        )
        action = (
            f"Request a live carrier trace for `{exc['order_id']}` and update the customer "
            f"by `{_due_date(as_of, 2)}`."
        )
        return cause, inv_line, action

    if etype == "billing_overcharge":
        if subtype == "duplicate":
            cause = (
                f"Invoice `{ev['invoice_id']}` duplicates `{ev['original_invoice_id']}` "
                f"for order `{exc['order_id']}` with the same amount and currency "
                f"({_fmt_usd(ev['amount_usd_cents'])}). "
                f"The data does not show why the carrier issued a second invoice."
            )
            action = (
                f"Dispute duplicate invoice `{ev['invoice_id']}` for {_fmt_usd(exc['impact_cents'])} "
                f"with `{exc['carrier']}` by `{_due_date(as_of, 5)}`."
            )
        elif subtype == "cancelled_order_billed":
            cause = (
                f"Order `{exc['order_id']}` has status `cancelled` in the ERP, "
                f"but invoice `{ev['invoice_id']}` billed {_fmt_usd(ev['amount_usd_cents'])}. "
                f"The data does not show whether the cancellation notice reached the carrier."
            )
            action = (
                f"Dispute invoice `{ev['invoice_id']}` for {_fmt_usd(exc['impact_cents'])} "
                f"with `{exc['carrier']}` by `{_due_date(as_of, 5)}`."
            )
        else:
            cause = (
                f"Invoice `{ev['invoice_id']}` billed {_fmt_usd(ev['billed_usd_cents'])}, "
                f"which exceeds the contracted rate {_fmt_usd(ev['contracted_usd_cents'])} "
                f"by {_fmt_usd(ev['variance_cents'])} (above tolerance {_fmt_usd(ev['tolerance_cents'])}). "
                f"The data does not itemize the surcharge or reason for the variance."
            )
            action = (
                f"Dispute overcharge variance {_fmt_usd(exc['impact_cents'])} on `{ev['invoice_id']}` "
                f"with `{exc['carrier']}` by `{_due_date(as_of, 5)}`."
            )
        return cause, inv_line, action

    if etype == "orphan":
        if subtype == "billing_orphan":
            cause = (
                f"Invoice `{ev['invoice_id']}` for {_fmt_usd(ev['amount_usd_cents'])} references "
                f"`{exc['order_id']}`, which does not exist in the ERP orders table. "
                f"The data does not show why the order ID is missing."
            )
            action = (
                f"Hold payment of {_fmt_usd(exc['impact_cents'])} and verify `{ev['invoice_id']}` "
                f"with `{exc['carrier']}` by `{_due_date(as_of, 5)}`."
            )
        else:
            cause = (
                f"Tracking events for `{exc['order_id']}` have no matching ERP order record "
                f"(latest event `{ev['latest_event_type']}` at `{ev['latest_event_time']}`). "
                f"The data does not show why the order ID is missing."
            )
            action = (
                f"Confirm shipment ownership for `{exc['order_id']}` by `{_due_date(as_of, 5)}`."
            )
        return cause, inv_line, action

    # Fallback for conflict (0 impact, unlikely in top 3)
    order_status = order["status"] if order else "unknown"
    cause = (
        f"Order `{exc['order_id']}` (status `{order_status}`) has conflicting tracking timestamps. "
        f"The data does not explain the cause of the out-of-sequence scan."
    )
    action = f"Verify tracking feed sequence for `{exc['order_id']}` by `{_due_date(as_of, 7)}`."
    return cause, inv_line, action


def _render_diagnosis(conn: sqlite3.Connection, as_of: str) -> str:
    top3 = [
        dict(r)
        for r in conn.execute(
            """
            SELECT exception_id, type, subtype, order_id, carrier, tier, impact_cents, evidence
            FROM exceptions
            ORDER BY impact_cents DESC, type ASC, order_id ASC
            LIMIT 3
            """
        ).fetchall()
    ]

    lines = [
        "# Top 3 Exceptions Diagnosis",
        "",
        f"Generated from SQLite snapshot as of `{as_of}` (reporting currency: USD).",
        "Causes below reflect only what is present in the ERP, tracking, and billing tables.",
        "",
    ]

    for rank, exc in enumerate(top3, start=1):
        details = get_record_details(conn, exc["order_id"])
        cause, inv_line, action = _describe_exception(exc, details, as_of)
        lines.extend(
            [
                f"## {rank}. {exc['order_id']} — {exc['type']} ({exc['subtype']})",
                "",
                f"- **Carrier / Tier:** `{exc['carrier']}` / `{exc['tier']}`",
                f"- **Dollar Impact:** {_fmt_usd(exc['impact_cents'])}",
                f"- **Root Cause (from data only):** {cause}",
                f"- **Invoiced vs Contracted:** {inv_line}",
                f"- **Next Step & Deadline:** {action}",
                "",
            ]
        )

    return "\n".join(lines).rstrip() + "\n"


def _render_carrier_dispute(conn: sqlite3.Connection, as_of: str) -> str:
    top_billing = conn.execute(
        """
        SELECT exception_id, type, subtype, order_id, carrier, tier, impact_cents, evidence
        FROM exceptions
        WHERE type = 'billing_overcharge'
        ORDER BY impact_cents DESC, order_id ASC
        LIMIT 1
        """
    ).fetchone()

    if top_billing is None:
        return (
            "# Carrier Dispute Draft\n\n"
            f"As of `{as_of}`, no billing overcharge exceptions are present in the database.\n"
        )

    carrier = top_billing["carrier"]
    rows = [
        dict(r)
        for r in conn.execute(
            """
            SELECT exception_id, type, subtype, order_id, carrier, tier, impact_cents, evidence
            FROM exceptions
            WHERE type = 'billing_overcharge' AND carrier = ?
            ORDER BY impact_cents DESC, order_id ASC
            """,
            (carrier,),
        ).fetchall()
    ]
    total_disputed_cents = sum(r["impact_cents"] for r in rows)
    due = _due_date(as_of, 5)
    contracted = _contracted_cents(carrier)
    contracted_text = _fmt_usd(contracted) if contracted is not None else "N/A"

    lines = [
        f"# Carrier Dispute Notice — {carrier}",
        "",
        f"**Subject:** Billing Dispute for {carrier} Charges ({_fmt_usd(total_disputed_cents)} USD)",
        f"**Date:** `{as_of}`",
        "",
        f"Hello {carrier} Billing Team,",
        "",
        (
            f"Our reconciliation as of `{as_of}` identified {len(rows)} billing exceptions "
            f"totaling {_fmt_usd(total_disputed_cents)} USD for `{carrier}` "
            f"(contracted shipment rate: {contracted_text}). "
            "This notice reflects only invoice, order, and tracking records in our database; "
            "we do not have line-item carrier notes explaining why these charges occurred."
        ),
        "",
        "| Order ID | Invoice ID | Issue | Billed (USD) | Disputed (USD) |",
        "| --- | --- | --- | ---: | ---: |",
    ]

    for row in rows:
        ev = json.loads(row["evidence"])
        inv_id = ev["invoice_id"]
        billed_cents = ev.get("billed_usd_cents", ev.get("amount_usd_cents", row["impact_cents"]))
        lines.append(
            f"| `{row['order_id']}` | `{inv_id}` | `{row['subtype']}` | "
            f"{_fmt_usd(billed_cents)} | {_fmt_usd(row['impact_cents'])} |"
        )

    lines.extend(
        [
            "",
            "## Next Steps",
            "",
            (
                f"1. Please review the invoices listed above and confirm credit or supporting "
                f"documentation totaling {_fmt_usd(total_disputed_cents)} by `{due}`."
            ),
            (
                f"2. If no response is received by `{due}`, these items will remain held from "
                "payment pending escalation."
            ),
            "",
            "Regards,",
            "Logistics Finance & Reconciliation",
        ]
    )
    return "\n".join(lines).rstrip() + "\n"


def _render_customer_update(conn: sqlite3.Connection, as_of: str) -> str:
    top_sla = conn.execute(
        """
        SELECT exception_id, type, subtype, order_id, carrier, tier, impact_cents, evidence
        FROM exceptions
        WHERE type = 'sla_breach'
        ORDER BY impact_cents DESC, order_id ASC
        LIMIT 1
        """
    ).fetchone()

    if top_sla is None:
        return (
            "# Customer Delivery Update Draft\n\n"
            f"As of `{as_of}`, no SLA breach exceptions are present in the database.\n"
        )

    exc = dict(top_sla)
    ev = json.loads(exc["evidence"])
    details = get_record_details(conn, exc["order_id"])
    events = details["events"]
    charges = [inv for inv in details["invoices"] if inv["record_type"] == "carrier_charge"]

    if exc["subtype"] == "late_delivery":
        status_line = (
            f"Your shipment `{exc['order_id']}` was delivered at `{ev['delivered_at']}`, "
            f"after the promised delivery time of `{ev['promised_at']}`."
        )
    else:
        latest_line = (
            f"The most recent carrier scan is `{events[-1]['event_type']}` at `{events[-1]['event_time']}`."
            if events
            else "No carrier scans are currently recorded."
        )
        status_line = (
            f"Your shipment `{exc['order_id']}` has not been recorded as delivered as of `{as_of}`, "
            f"past the promised delivery time of `{ev['promised_at']}`. {latest_line}"
        )

    inv_note = ""
    if charges:
        inv = charges[0]
        inv_note = (
            f"Associated carrier invoice `{inv['invoice_id']}` is "
            f"{_fmt_usd(inv['amount_usd_cents'])}."
        )

    due_update = _due_date(as_of, 1)
    due_credit = _due_date(as_of, 5)

    lines = [
        f"# Customer Update — {exc['order_id']}",
        "",
        f"**Subject:** Delivery Status Update for Order {exc['order_id']}",
        f"**Date:** `{as_of}`",
        "",
        "Hello,",
        "",
        status_line,
        (
            "Our tracking feed does not currently list the underlying operational reason for this "
            "delay, and we do not want to speculate on the cause."
        ),
        "",
        f"- **Order ID:** `{exc['order_id']}`",
        f"- **Carrier:** `{exc['carrier']}`",
        f"- **Service Tier:** `{exc['tier']}`",
        f"- **Promised Delivery:** `{ev['promised_at']}`",
        f"- **Recorded SLA Exposure / Credit Basis:** {_fmt_usd(exc['impact_cents'])}",
    ]
    if inv_note:
        lines.append(f"- **Billing Reference:** {inv_note}")

    lines.extend(
        [
            "",
            "## What Happens Next",
            "",
            (
                f"1. Our operations team is confirming the carrier status for `{exc['order_id']}` "
                f"and will send you a follow-up by `{due_update}`."
            ),
            (
                f"2. Our billing team will finalize the SLA credit review "
                f"({_fmt_usd(exc['impact_cents'])}) and confirm next steps by `{due_credit}`."
            ),
            "",
            "Regards,",
            "Swiftship Customer Operations",
        ]
    )
    return "\n".join(lines).rstrip() + "\n"


def generate_reports(
    db_path: str | Path,
    out_dir: str | Path = "docs",
    as_of: str = DEFAULT_AS_OF,
) -> dict[str, Path]:
    out = Path(out_dir)
    emails_dir = out / "emails"
    emails_dir.mkdir(parents=True, exist_ok=True)

    conn = connect_db(db_path)
    try:
        # Ensure exceptions table is populated if empty
        count = conn.execute("SELECT COUNT(*) FROM exceptions").fetchone()[0]
        if count == 0:
            reconcile(conn, as_of=as_of)

        diagnosis_path = out / "DIAGNOSIS.md"
        dispute_path = emails_dir / "carrier_dispute.md"
        customer_path = emails_dir / "customer_update.md"

        diagnosis_path.write_text(_render_diagnosis(conn, as_of), encoding="utf-8")
        dispute_path.write_text(_render_carrier_dispute(conn, as_of), encoding="utf-8")
        customer_path.write_text(_render_customer_update(conn, as_of), encoding="utf-8")
    finally:
        conn.close()

    return {
        "diagnosis": diagnosis_path,
        "carrier_dispute": dispute_path,
        "customer_update": customer_path,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate diagnosis and email reports from SQLite.")
    parser.add_argument("--db", default="swiftship.db", help="Path to SQLite database")
    parser.add_argument("--out", default="docs", help="Output docs directory")
    parser.add_argument("--as-of", default=DEFAULT_AS_OF, help="Snapshot reference time (ISO UTC)")
    args = parser.parse_args(argv)

    db_path = Path(args.db)
    if not db_path.exists():
        seed_dir = Path("data/seed")
        if seed_dir.is_dir():
            ingest_folder(seed_dir, db_path)
            conn = connect_db(db_path)
            try:
                reconcile(conn, as_of=args.as_of)
            finally:
                conn.close()
        else:
            raise FileNotFoundError(f"Database not found: {db_path}")

    paths = generate_reports(db_path, out_dir=args.out, as_of=args.as_of)
    for name, path in paths.items():
        print(f"Wrote {name}: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
