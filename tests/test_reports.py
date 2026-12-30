"""Verify every order ID, invoice ID, and dollar figure in generated reports matches SQLite."""

from __future__ import annotations

import json
import re
import sqlite3
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from scripts.make_reports import generate_reports
from swiftship.config import CONTRACTED_RATES_USD
from swiftship.db import connect_db
from swiftship.ingest import ingest_folder
from swiftship.reconcile import reconcile

SEED_DIR = Path(__file__).parent.parent / "data" / "seed"

ORDER_ID_RE = re.compile(r"\b(?:SEED-ORD-\d+|ORD-\d+|ORPHAN-(?:TRK|BIL)-\d+)\b")
INVOICE_ID_RE = re.compile(r"\b(?:SEED-INV-\d+|INV-\d+)\b")
DOLLAR_RE = re.compile(r"\$([0-9]{1,3}(?:,[0-9]{3})*\.[0-9]{2})")


def _dollars_to_cents(raw: str) -> int:
    dec = Decimal(raw.replace(",", ""))
    return int((dec * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _valid_db_entities(conn: sqlite3.Connection) -> tuple[set[str], set[str], set[int]]:
    order_ids = {r[0] for r in conn.execute("SELECT order_id FROM orders").fetchall()}
    order_ids.update(r[0] for r in conn.execute("SELECT order_id FROM events").fetchall())
    order_ids.update(r[0] for r in conn.execute("SELECT order_id FROM invoices").fetchall())
    order_ids.update(r[0] for r in conn.execute("SELECT order_id FROM exceptions").fetchall())

    invoice_ids = {r[0] for r in conn.execute("SELECT invoice_id FROM invoices").fetchall()}

    valid_cents: set[int] = set()
    for (v,) in conn.execute("SELECT value_usd_cents FROM orders").fetchall():
        valid_cents.add(int(v))
    for (v,) in conn.execute("SELECT amount_usd_cents FROM invoices").fetchall():
        valid_cents.add(int(v))
    for (impact, ev_json) in conn.execute("SELECT impact_cents, evidence FROM exceptions").fetchall():
        valid_cents.add(int(impact))
        ev = json.loads(ev_json)
        for key, val in ev.items():
            if key.endswith("_cents") and isinstance(val, int):
                valid_cents.add(val)

    # Contracted rates from spec
    for rate in CONTRACTED_RATES_USD.values():
        valid_cents.add(int(rate * Decimal("100")))

    # Per-carrier total billing overcharge sums (used in carrier dispute email)
    for (total,) in conn.execute(
        """
        SELECT COALESCE(SUM(impact_cents), 0)
        FROM exceptions
        WHERE type = 'billing_overcharge'
        GROUP BY carrier
        """
    ).fetchall():
        valid_cents.add(int(total))

    return order_ids, invoice_ids, valid_cents


def test_generated_reports_match_database_entities_and_dollars(tmp_path: Path) -> None:
    db_path = tmp_path / "seed_reports.db"
    out_dir = tmp_path / "docs"

    ingest_folder(SEED_DIR, db_path)
    conn = connect_db(db_path)
    try:
        reconcile(conn)
        paths = generate_reports(db_path, out_dir=out_dir)
        valid_orders, valid_invoices, valid_cents = _valid_db_entities(conn)
    finally:
        conn.close()

    for name, path in paths.items():
        text = path.read_text(encoding="utf-8")
        assert text.strip(), f"{name} report is empty"

        found_orders = ORDER_ID_RE.findall(text)
        found_invoices = INVOICE_ID_RE.findall(text)
        found_dollars = DOLLAR_RE.findall(text)

        assert found_orders or found_invoices, f"{name} has no cited IDs"
        if name == "customer_update":
            assert not found_dollars, f"{name} must not contain dollar figures: {found_dollars}"
            assert not found_invoices, f"{name} must not contain invoice IDs: {found_invoices}"
        else:
            assert found_dollars, f"{name} has no cited dollar figures"

        for oid in found_orders:
            assert oid in valid_orders, f"{name}: order ID {oid!r} not in DB"
        for iid in found_invoices:
            assert iid in valid_invoices, f"{name}: invoice ID {iid!r} not in DB"
        for amt in found_dollars:
            cents = _dollars_to_cents(amt)
            assert cents in valid_cents, f"{name}: dollar figure ${amt} ({cents}c) not in DB"
