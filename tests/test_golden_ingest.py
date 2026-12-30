"""Tests for golden fixture ingestion and idempotency."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from swiftship.ingest import ingest_folder

GOLDEN_DIR = Path(__file__).parent / "golden"


def _table_counts(db_path: Path) -> dict[str, int]:
    conn = sqlite3.connect(db_path)
    try:
        return {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("orders", "events", "invoices", "quarantine")
        }
    finally:
        conn.close()


def test_golden_ingest_once_and_twice(tmp_path: Path) -> None:
    db_path = tmp_path / "golden.db"
    expected = {"orders": 5, "events": 7, "invoices": 7, "quarantine": 1}

    ingest_folder(GOLDEN_DIR, db_path)
    assert _table_counts(db_path) == expected

    # Second run must be completely idempotent (including quarantine)
    ingest_folder(GOLDEN_DIR, db_path)
    assert _table_counts(db_path) == expected


def test_golden_quarantine_reason_names_bad_field_and_value(tmp_path: Path) -> None:
    db_path = tmp_path / "golden.db"
    ingest_folder(GOLDEN_DIR, db_path)

    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute("SELECT source, raw_record, reason FROM quarantine").fetchall()
    finally:
        conn.close()

    assert len(rows) == 1
    source, raw_record, reason = rows[0]
    assert source == "orders.csv"
    assert "ORD-006" in raw_record
    assert "promised_at" in reason
    assert "not-a-date" in reason


def test_malformed_file_is_reported_not_crash(tmp_path: Path) -> None:
    data_dir = tmp_path / "bad_data"
    data_dir.mkdir()
    (data_dir / "orders.csv").write_text(
        "order_id,tier,carrier,value,currency,promised_at,status\n"
        "ORD-1,Standard,FDX,1000,USD,2026-12-20T18:00:00Z,active\n",
        encoding="utf-8",
    )
    (data_dir / "tracking.json").write_text("{not valid json", encoding="utf-8")
    (data_dir / "billing.json").write_text(
        json.dumps(
            [
                {
                    "invoice_id": "INV-1",
                    "order_id": "ORD-1",
                    "carrier": "FDX",
                    "amount": 500,
                    "currency": "USD",
                    "record_type": "carrier_charge",
                }
            ]
        ),
        encoding="utf-8",
    )

    db_path = tmp_path / "bad.db"
    summary = ingest_folder(data_dir, db_path)
    assert len(summary.file_errors) == 1
    assert "tracking.json" in summary.file_errors[0]
    assert _table_counts(db_path) == {"orders": 1, "events": 0, "invoices": 1, "quarantine": 1}
    conn = sqlite3.connect(db_path)
    try:
        reason = conn.execute("SELECT reason FROM quarantine").fetchone()[0]
    finally:
        conn.close()
    assert "tracking.json" in reason


def test_conflicting_duplicate_key_goes_to_quarantine(tmp_path: Path) -> None:
    data_dir = tmp_path / "dup_conflict"
    data_dir.mkdir()
    (data_dir / "orders.csv").write_text(
        "order_id,tier,carrier,value,currency,promised_at,status\n"
        "ORD-1,Enterprise,FDX,1000,USD,2026-12-20T18:00:00Z,active\n"
        "ORD-1,Standard,FDX,1000,USD,2026-12-20T18:00:00Z,active\n",
        encoding="utf-8",
    )

    db_path = tmp_path / "conflict.db"
    ingest_folder(data_dir, db_path)
    assert _table_counts(db_path) == {"orders": 1, "events": 0, "invoices": 0, "quarantine": 1}
