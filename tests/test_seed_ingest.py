"""Tests verifying data/seed/ faults and ingestion idempotency."""

from __future__ import annotations

import csv
import json
import re
import sqlite3
from collections import Counter
from pathlib import Path

from scripts.make_seed import generate_seed
from swiftship.ingest import ingest_folder
from swiftship.parsing import parse_timestamp

SEED_DIR = Path(__file__).parent.parent / "data" / "seed"


def _ensure_seed() -> None:
    if not (SEED_DIR / "orders.csv").exists():
        generate_seed(SEED_DIR)


def _table_counts(db_path: Path) -> dict[str, int]:
    conn = sqlite3.connect(db_path)
    try:
        return {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("orders", "events", "invoices", "quarantine")
        }
    finally:
        conn.close()


def test_seed_contains_all_required_faults_and_volumes() -> None:
    _ensure_seed()

    with (SEED_DIR / "orders.csv").open("r", encoding="utf-8", newline="") as fh:
        orders = list(csv.DictReader(fh))
    events = json.loads((SEED_DIR / "tracking.json").read_text(encoding="utf-8"))
    invoices = json.loads((SEED_DIR / "billing.json").read_text(encoding="utf-8"))

    # Minimum volumes
    assert len(orders) >= 60
    assert len(events) >= 180
    assert len(invoices) >= 60

    order_ids = {o["order_id"] for o in orders}
    cancelled_ids = {o["order_id"] for o in orders if o["status"] == "cancelled"}

    # All three carriers and both tiers
    carriers = {o["carrier"] for o in orders if o["carrier"]}
    tiers = {o["tier"] for o in orders}
    assert {"FDX", "DHL", "UPS"}.issubset(carriers)
    assert {"Enterprise", "Standard"}.issubset(tiers)

    # Missing carrier codes
    assert any(o["carrier"] == "" for o in orders)

    # Duplicate ERP rows
    order_id_counts = Counter(o["order_id"] for o in orders)
    assert any(count > 1 for count in order_id_counts.values())

    # Duplicate webhooks with same event_id
    event_id_counts = Counter(e["event_id"] for e in events)
    assert any(count > 1 for count in event_id_counts.values())

    # Out-of-order events for at least one order
    has_out_of_order = False
    times_by_order: dict[str, list[str]] = {}
    for ev in events:
        try:
            ts = parse_timestamp(ev["event_time"])
        except ValueError:
            continue
        times_by_order.setdefault(ev["order_id"], []).append(ts)
    for ts_list in times_by_order.values():
        if ts_list != sorted(ts_list):
            has_out_of_order = True
            break
    assert has_out_of_order

    # Mixed date formats
    date_values = [o["promised_at"] for o in orders] + [e["event_time"] for e in events]
    assert any(re.match(r"^\d{4}-\d{2}-\d{2}T", d) for d in date_values)
    assert any(re.match(r"^\d{2}/\d{2}/\d{4} \d{2}:\d{2}$", d) for d in date_values)
    assert any(re.match(r"^\d{2}-[A-Za-z]{3}-\d{4} \d{2}:\d{2}$", d) for d in date_values)

    # Mixed currencies
    inv_currencies = {inv["currency"] for inv in invoices}
    assert {"USD", "EUR", "GBP", "INR"}.issubset(inv_currencies)

    # Orphan tracking and billing records
    assert any(ev["order_id"] and ev["order_id"] not in order_ids for ev in events)
    assert any(inv["order_id"] and inv["order_id"] not in order_ids for inv in invoices)

    # Duplicate invoices (different invoice_id, same order_id, amount, currency)
    seen_inv_sigs: dict[tuple[str, str, str], set[str]] = {}
    for inv in invoices:
        if inv.get("record_type") != "carrier_charge":
            continue
        sig = (inv["order_id"], str(inv["amount"]), inv["currency"])
        seen_inv_sigs.setdefault(sig, set()).add(inv["invoice_id"])
    assert any(len(ids) > 1 for ids in seen_inv_sigs.values())

    # Cancelled-but-billed shipments
    assert any(inv["order_id"] in cancelled_ids for inv in invoices)

    # Refund claims
    assert any(inv.get("record_type") == "refund_claim" for inv in invoices)


def test_seed_ingest_idempotent_and_quarantines_unreadable_records(tmp_path: Path) -> None:
    _ensure_seed()
    db_path = tmp_path / "seed.db"

    ingest_folder(SEED_DIR, db_path)
    first_counts = _table_counts(db_path)

    # At least 5 unreadable records quarantined
    assert first_counts["quarantine"] >= 5
    # Missing carrier codes loaded as UNKNOWN
    conn = sqlite3.connect(db_path)
    try:
        unknown_count = conn.execute(
            "SELECT COUNT(*) FROM orders WHERE carrier = 'UNKNOWN'"
        ).fetchone()[0]
        reasons = [r[0] for r in conn.execute("SELECT reason FROM quarantine").fetchall()]
    finally:
        conn.close()
    assert unknown_count >= 1
    assert len(set(reasons)) >= 5

    # Loading twice gives identical table counts
    ingest_folder(SEED_DIR, db_path)
    second_counts = _table_counts(db_path)
    assert second_counts == first_counts
