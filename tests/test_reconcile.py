"""Tests for swiftship.reconcile using golden data and edge cases."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from swiftship.db import connect_db
from swiftship.ingest import ingest_folder
from swiftship.reconcile import (
    get_by_carrier,
    get_by_type,
    get_exceptions,
    get_top_fixes,
    get_total_at_risk,
    reconcile,
)

GOLDEN_DIR = Path(__file__).parent / "golden"


def _load_golden(tmp_path: Path):
    db_path = tmp_path / "golden.db"
    ingest_folder(GOLDEN_DIR, db_path)
    return connect_db(db_path)


def test_golden_reconciliation_exact_assertions(tmp_path: Path) -> None:
    conn = _load_golden(tmp_path)
    try:
        reconcile(conn)
        exceptions = get_exceptions(conn)

        # Exactly 7 exceptions: 1 SLA breach, 3 billing overcharge, 1 stalled, 2 orphan
        assert len(exceptions) == 7
        type_counts = Counter(e["type"] for e in exceptions)
        assert type_counts == {
            "sla_breach": 1,
            "billing_overcharge": 3,
            "stalled": 1,
            "orphan": 2,
        }

        # Verify each individual exception exactly
        by_key = {}
        for exc in exceptions:
            ev = json.loads(exc["evidence"])
            if exc["type"] == "billing_overcharge" and exc["subtype"] == "duplicate":
                by_key[ev["invoice_id"]] = exc
            elif exc["type"] == "orphan" and exc["subtype"] == "billing_orphan":
                by_key[ev["invoice_id"]] = exc
            else:
                by_key[(exc["order_id"], exc["type"])] = exc

        assert by_key[("ORD-001", "sla_breach")]["impact_cents"] == 100000
        assert by_key[("ORD-001", "sla_breach")]["tier"] == "Enterprise"
        assert by_key[("ORD-001", "billing_overcharge")]["impact_cents"] == 4000
        assert by_key[("ORD-004", "billing_overcharge")]["impact_cents"] == 50000
        assert by_key["INV-6"]["impact_cents"] == 45000
        assert by_key[("ORD-003", "stalled")]["impact_cents"] == 15000
        assert by_key["INV-7"]["impact_cents"] == 11000
        assert by_key[("ORD-998", "orphan")]["impact_cents"] == 0

        # ORD-002 has no exception
        assert all(exc["order_id"] != "ORD-002" for exc in exceptions)

        # Total at risk: 2250.00
        assert get_total_at_risk(conn) == 225000

        # By carrier: FDX 1540.00, DHL 450.00, UPS 260.00
        assert get_by_carrier(conn) == {
            "FDX": 154000,
            "DHL": 45000,
            "UPS": 26000,
        }

        # Top 3 fixes: SLA breach 1000.00, billing overcharge 990.00, stalled 150.00
        top3 = get_top_fixes(conn, limit=3)
        assert [(item["type"], item["impact_cents"]) for item in top3] == [
            ("sla_breach", 100000),
            ("billing_overcharge", 99000),
            ("stalled", 15000),
        ]

        # Re-running replaces results, never duplicates
        reconcile(conn)
        assert len(get_exceptions(conn)) == 7
        assert get_total_at_risk(conn) == 225000
    finally:
        conn.close()


def test_refund_claim_overrides_sla_penalty_percentage(tmp_path: Path) -> None:
    data_dir = tmp_path / "refund_case"
    data_dir.mkdir()
    (data_dir / "orders.csv").write_text(
        "order_id,tier,carrier,value,currency,promised_at,status\n"
        "ORD-R1,Enterprise,FDX,10000,USD,2026-12-20T18:00:00Z,active\n",
        encoding="utf-8",
    )
    (data_dir / "tracking.json").write_text(
        json.dumps(
            [
                {
                    "event_id": "EV-R1",
                    "order_id": "ORD-R1",
                    "event_type": "Delivered",
                    "event_time": "2026-12-22T10:00:00Z",
                }
            ]
        ),
        encoding="utf-8",
    )
    (data_dir / "billing.json").write_text(
        json.dumps(
            [
                {
                    "invoice_id": "INV-R1",
                    "order_id": "ORD-R1",
                    "carrier": "FDX",
                    "amount": 200,
                    "currency": "EUR",
                    "record_type": "refund_claim",
                }
            ]
        ),
        encoding="utf-8",
    )

    db_path = tmp_path / "refund.db"
    ingest_folder(data_dir, db_path)
    conn = connect_db(db_path)
    try:
        reconcile(conn)
        exceptions = get_exceptions(conn)
        assert len(exceptions) == 1
        exc = exceptions[0]
        assert exc["type"] == "sla_breach"
        # 200 EUR * 1.10 = 220.00 USD (overrides Enterprise 10% = 1000.00 USD)
        assert exc["impact_cents"] == 22000
        assert get_by_type(conn) == {"sla_breach": 22000}
    finally:
        conn.close()


def test_delivered_then_intransit_conflict(tmp_path: Path) -> None:
    data_dir = tmp_path / "conflict_case"
    data_dir.mkdir()
    (data_dir / "orders.csv").write_text(
        "order_id,tier,carrier,value,currency,promised_at,status\n"
        "ORD-C1,Standard,UPS,1500,USD,2026-12-25T18:00:00Z,active\n",
        encoding="utf-8",
    )
    (data_dir / "tracking.json").write_text(
        json.dumps(
            [
                {
                    "event_id": "EV-C2",
                    "order_id": "ORD-C1",
                    "event_type": "InTransit",
                    "event_time": "2026-12-23T12:00:00Z",
                },
                {
                    "event_id": "EV-C1",
                    "order_id": "ORD-C1",
                    "event_type": "Delivered",
                    "event_time": "2026-12-22T10:00:00Z",
                },
            ]
        ),
        encoding="utf-8",
    )

    db_path = tmp_path / "conflict.db"
    ingest_folder(data_dir, db_path)
    conn = connect_db(db_path)
    try:
        reconcile(conn)
        exceptions = get_exceptions(conn)
        conflicts = [e for e in exceptions if e["type"] == "conflict"]
        assert len(conflicts) == 1
        assert conflicts[0]["subtype"] == "event_after_delivered"
        assert conflicts[0]["impact_cents"] == 0
        evidence = json.loads(conflicts[0]["evidence"])
        assert evidence["delivered_event_id"] == "EV-C1"
        assert evidence["conflicting_event_id"] == "EV-C2"
    finally:
        conn.close()
