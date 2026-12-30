"""Tests for hardened ingestion and parsing validation."""

from __future__ import annotations

import json
from pathlib import Path

from swiftship.db import connect_db
from swiftship.ingest import ingest_folder
from swiftship.reconcile import get_total_at_risk, reconcile

SEED_DIR = Path(__file__).parent.parent / "data" / "seed"


def _quarantine_rows(db_path: Path) -> list[tuple[str, str, str]]:
    conn = connect_db(db_path)
    try:
        return [
            (r["source"], r["raw_record"], r["reason"])
            for r in conn.execute("SELECT source, raw_record, reason FROM quarantine").fetchall()
        ]
    finally:
        conn.close()


def test_amount_over_one_billion_is_quarantined(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "billing.json").write_text(
        json.dumps(
            [
                {
                    "invoice_id": "INV-HUGE",
                    "order_id": "ORD-1",
                    "carrier": "FDX",
                    "amount": 1_000_000_001,
                    "currency": "USD",
                    "record_type": "carrier_charge",
                }
            ]
        ),
        encoding="utf-8",
    )
    db_path = tmp_path / "test.db"
    summary = ingest_folder(data_dir, db_path)
    assert summary.invoices_inserted == 0
    rows = _quarantine_rows(db_path)
    assert len(rows) == 1
    assert "amount" in rows[0][2].lower()
    assert "1,000,000,000" in rows[0][2]


def test_out_of_range_date_is_quarantined(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "orders.csv").write_text(
        "order_id,tier,carrier,value,currency,promised_at,status\n"
        "ORD-RANGE,Standard,FDX,1000,USD,9999-12-31T23:59:59-05:00,active\n",
        encoding="utf-8",
    )
    db_path = tmp_path / "test.db"
    summary = ingest_folder(data_dir, db_path)
    assert summary.orders_inserted == 0
    rows = _quarantine_rows(db_path)
    assert len(rows) == 1
    assert "promised_at" in rows[0][2]


def test_csv_row_with_extra_columns_is_quarantined(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "orders.csv").write_text(
        "order_id,tier,carrier,value,currency,promised_at,status\n"
        "ORD-EXTRA,Standard,FDX,1000,USD,2026-12-20T18:00:00Z,active,unexpected_extra\n",
        encoding="utf-8",
    )
    db_path = tmp_path / "test.db"
    summary = ingest_folder(data_dir, db_path)
    assert summary.orders_inserted == 0
    rows = _quarantine_rows(db_path)
    assert len(rows) == 1
    assert "extra columns" in rows[0][2].lower()


def test_event_type_case_insensitive_and_unknown_quarantined(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "tracking.json").write_text(
        json.dumps(
            [
                {
                    "event_id": "EV-CASE",
                    "order_id": "ORD-1",
                    "event_type": "intransit",
                    "event_time": "2026-12-20T12:00:00Z",
                },
                {
                    "event_id": "EV-BAD",
                    "order_id": "ORD-1",
                    "event_type": "Teleported",
                    "event_time": "2026-12-21T12:00:00Z",
                },
            ]
        ),
        encoding="utf-8",
    )
    db_path = tmp_path / "test.db"
    summary = ingest_folder(data_dir, db_path)
    assert summary.events_inserted == 1

    conn = connect_db(db_path)
    try:
        ev_type = conn.execute("SELECT event_type FROM events WHERE event_id = 'EV-CASE'").fetchone()[0]
    finally:
        conn.close()
    assert ev_type == "InTransit"

    rows = _quarantine_rows(db_path)
    assert len(rows) == 1
    assert "event_type" in rows[0][2]
    assert "Teleported" in rows[0][2]


def test_invoice_with_unsupported_carrier_is_quarantined(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "billing.json").write_text(
        json.dumps(
            [
                {
                    "invoice_id": "INV-BAD-CARRIER",
                    "order_id": "ORD-1",
                    "carrier": "UNKNOWN",
                    "amount": 500,
                    "currency": "USD",
                    "record_type": "carrier_charge",
                }
            ]
        ),
        encoding="utf-8",
    )
    db_path = tmp_path / "test.db"
    summary = ingest_folder(data_dir, db_path)
    assert summary.invoices_inserted == 0
    rows = _quarantine_rows(db_path)
    assert len(rows) == 1
    assert "carrier" in rows[0][2].lower()
    assert "UNKNOWN" in rows[0][2]


def test_unreadable_file_adds_quarantine_row(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "tracking.json").write_text("{corrupt json", encoding="utf-8")
    db_path = tmp_path / "test.db"
    summary = ingest_folder(data_dir, db_path)
    assert len(summary.file_errors) == 1
    rows = _quarantine_rows(db_path)
    assert len(rows) == 1
    assert rows[0][0] == "tracking.json"
    assert "tracking.json" in rows[0][2]


def test_seed_total_remains_unchanged(tmp_path: Path) -> None:
    db_path = tmp_path / "seed.db"
    ingest_folder(SEED_DIR, db_path)
    conn = connect_db(db_path)
    try:
        reconcile(conn)
        assert get_total_at_risk(conn) == 2345636
    finally:
        conn.close()
