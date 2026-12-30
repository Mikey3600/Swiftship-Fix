"""CLI and library for ingesting ERP orders, tracking webhooks, and billing ledgers.

Usage:
    python -m swiftship.ingest <folder> --db <file>
"""

from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from swiftship.config import (
    CONTRACTED_RATES_USD,
    VALID_EVENT_TYPES,
    VALID_ORDER_STATUSES,
    VALID_RECORD_TYPES,
    VALID_TIERS,
)

_EVENT_TYPE_LOOKUP = {et.lower(): et for et in VALID_EVENT_TYPES}
_VALID_INVOICE_CARRIERS = set(CONTRACTED_RATES_USD.keys())
from swiftship.db import connect_db
from swiftship.parsing import (
    normalize_currency,
    parse_timestamp,
    quarantine_hash,
    require_non_empty_str,
    serialize_raw_record,
    to_cents,
    to_usd_cents,
)


@dataclass
class IngestSummary:
    orders_inserted: int = 0
    events_inserted: int = 0
    invoices_inserted: int = 0
    duplicates_ignored: int = 0
    quarantined: int = 0
    file_errors: list[str] = field(default_factory=list)


def _insert_quarantine(
    conn: sqlite3.Connection,
    source: str,
    raw_record: Any,
    reason: str,
    summary: IngestSummary,
) -> None:
    raw_text = serialize_raw_record(raw_record)
    rec_hash = quarantine_hash(source, raw_text)
    cur = conn.execute(
        """
        INSERT OR IGNORE INTO quarantine (record_hash, source, raw_record, reason)
        VALUES (?, ?, ?, ?)
        """,
        (rec_hash, source, raw_text, reason),
    )
    if cur.rowcount == 1:
        summary.quarantined += 1


def _normalize_order(record: dict[str, Any]) -> tuple[Any, ...]:
    if not isinstance(record, dict):
        raise ValueError(f"Expected object record, got {type(record).__name__}")
    if None in record:
        raise ValueError(f"CSV row has extra columns: {record[None]!r}")

    order_id = require_non_empty_str(record.get("order_id"), "order_id")

    raw_tier = require_non_empty_str(record.get("tier"), "tier")
    tier_lookup = {t.lower(): t for t in VALID_TIERS}
    if raw_tier.lower() not in tier_lookup:
        raise ValueError(f"Invalid tier: {record.get('tier')!r}")
    tier = tier_lookup[raw_tier.lower()]

    raw_carrier = record.get("carrier")
    if raw_carrier is None or str(raw_carrier).strip() == "":
        carrier = "UNKNOWN"
    else:
        carrier = str(raw_carrier).strip().upper()

    raw_value = record.get("value")
    if raw_value is None and "value_usd" in record:
        raw_value = record.get("value_usd")
    value_field = "value" if "value" in record else "value_usd"
    value_cents = to_cents(raw_value, value_field)

    raw_currency = record.get("currency")
    if raw_currency is None or str(raw_currency).strip() == "":
        currency = "USD"
    else:
        currency = normalize_currency(raw_currency, "currency")
    value_usd_cents = to_usd_cents(value_cents, currency, "currency")

    promised_at = parse_timestamp(record.get("promised_at"), "promised_at")

    raw_status = require_non_empty_str(record.get("status"), "status").lower()
    if raw_status not in VALID_ORDER_STATUSES:
        raise ValueError(f"Invalid status: {record.get('status')!r}")
    status = raw_status

    return (order_id, tier, carrier, value_cents, currency, value_usd_cents, promised_at, status)


def _normalize_event(record: dict[str, Any]) -> tuple[Any, ...]:
    if not isinstance(record, dict):
        raise ValueError(f"Expected object record, got {type(record).__name__}")
    if None in record:
        raise ValueError(f"CSV row has extra columns: {record[None]!r}")

    event_id = require_non_empty_str(record.get("event_id"), "event_id")
    order_id = require_non_empty_str(record.get("order_id"), "order_id")
    raw_event_type = require_non_empty_str(record.get("event_type"), "event_type")
    canonical_event_type = _EVENT_TYPE_LOOKUP.get(raw_event_type.lower())
    if canonical_event_type is None:
        raise ValueError(f"Unknown event_type: {record.get('event_type')!r}")
    event_time = parse_timestamp(record.get("event_time"), "event_time")

    return (event_id, order_id, canonical_event_type, event_time)


def _normalize_invoice(record: dict[str, Any]) -> tuple[Any, ...]:
    if not isinstance(record, dict):
        raise ValueError(f"Expected object record, got {type(record).__name__}")
    if None in record:
        raise ValueError(f"CSV row has extra columns: {record[None]!r}")

    invoice_id = require_non_empty_str(record.get("invoice_id"), "invoice_id")
    order_id = require_non_empty_str(record.get("order_id"), "order_id")
    carrier = require_non_empty_str(record.get("carrier"), "carrier").upper()
    if carrier not in _VALID_INVOICE_CARRIERS:
        raise ValueError(f"Unsupported invoice carrier: {record.get('carrier')!r}")
    amount_cents = to_cents(record.get("amount"), "amount")
    currency = normalize_currency(record.get("currency"), "currency")
    amount_usd_cents = to_usd_cents(amount_cents, currency, "currency")

    record_type = require_non_empty_str(record.get("record_type"), "record_type").lower()
    if record_type not in VALID_RECORD_TYPES:
        raise ValueError(f"Invalid record_type: {record.get('record_type')!r}")

    return (invoice_id, order_id, carrier, amount_cents, currency, amount_usd_cents, record_type)


def _upsert_order(
    conn: sqlite3.Connection,
    source: str,
    raw_record: Any,
    summary: IngestSummary,
) -> None:
    try:
        row = _normalize_order(raw_record)
    except Exception as exc:
        _insert_quarantine(conn, source, raw_record, str(exc), summary)
        return

    order_id = row[0]
    existing = conn.execute(
        """
        SELECT order_id, tier, carrier, value_cents, currency, value_usd_cents, promised_at, status
        FROM orders WHERE order_id = ?
        """,
        (order_id,),
    ).fetchone()

    if existing is None:
        conn.execute(
            """
            INSERT INTO orders (
                order_id, tier, carrier, value_cents, currency, value_usd_cents, promised_at, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            row,
        )
        summary.orders_inserted += 1
    elif tuple(existing) == row:
        summary.duplicates_ignored += 1
    else:
        _insert_quarantine(
            conn,
            source,
            raw_record,
            f"Conflicting duplicate order_id: {order_id!r}",
            summary,
        )


def _upsert_event(
    conn: sqlite3.Connection,
    source: str,
    raw_record: Any,
    summary: IngestSummary,
) -> None:
    try:
        row = _normalize_event(raw_record)
    except Exception as exc:
        _insert_quarantine(conn, source, raw_record, str(exc), summary)
        return

    event_id = row[0]
    existing = conn.execute(
        "SELECT event_id, order_id, event_type, event_time FROM events WHERE event_id = ?",
        (event_id,),
    ).fetchone()

    if existing is None:
        conn.execute(
            "INSERT INTO events (event_id, order_id, event_type, event_time) VALUES (?, ?, ?, ?)",
            row,
        )
        summary.events_inserted += 1
    elif tuple(existing) == row:
        summary.duplicates_ignored += 1
    else:
        _insert_quarantine(
            conn,
            source,
            raw_record,
            f"Conflicting duplicate event_id: {event_id!r}",
            summary,
        )


def _upsert_invoice(
    conn: sqlite3.Connection,
    source: str,
    raw_record: Any,
    summary: IngestSummary,
) -> None:
    try:
        row = _normalize_invoice(raw_record)
    except Exception as exc:
        _insert_quarantine(conn, source, raw_record, str(exc), summary)
        return

    invoice_id = row[0]
    existing = conn.execute(
        """
        SELECT invoice_id, order_id, carrier, amount_cents, currency, amount_usd_cents, record_type
        FROM invoices WHERE invoice_id = ?
        """,
        (invoice_id,),
    ).fetchone()

    if existing is None:
        conn.execute(
            """
            INSERT INTO invoices (
                invoice_id, order_id, carrier, amount_cents, currency, amount_usd_cents, record_type
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            row,
        )
        summary.invoices_inserted += 1
    elif tuple(existing) == row:
        summary.duplicates_ignored += 1
    else:
        _insert_quarantine(
            conn,
            source,
            raw_record,
            f"Conflicting duplicate invoice_id: {invoice_id!r}",
            summary,
        )


def _load_json_records(path: Path) -> list[Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"Expected JSON array in {path.name}, got {type(data).__name__}")
    return data


def _load_csv_records(path: Path) -> list[dict[str, Any]]:
    with path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames:
            raise ValueError(f"Missing CSV header in {path.name}")
        return list(reader)


def _classify_file(path: Path) -> str | None:
    stem = path.stem.lower()
    suffix = path.suffix.lower()
    if suffix not in {".csv", ".json"}:
        return None
    if stem == "orders" or stem.startswith("orders_"):
        return "orders"
    if (stem == "tracking" or stem.startswith("tracking_")) and suffix == ".json":
        return "events"
    if stem == "billing" or stem.startswith("billing_"):
        return "invoices"
    return None


def ingest_folder(folder: str | Path, db_path: str | Path) -> IngestSummary:
    folder_path = Path(folder)
    if not folder_path.is_dir():
        raise FileNotFoundError(f"Input folder does not exist: {folder_path}")

    summary = IngestSummary()
    conn = connect_db(db_path)

    # Process orders first, then events, then invoices (still deterministic within each group).
    kind_order = {"orders": 0, "events": 1, "invoices": 2}
    files: list[tuple[int, str, Path]] = []
    for entry in sorted(folder_path.iterdir()):
        if not entry.is_file():
            continue
        kind = _classify_file(entry)
        if kind is not None:
            files.append((kind_order[kind], kind, entry))
    files.sort(key=lambda item: (item[0], item[2].name))

    try:
        for _, kind, path in files:
            source = path.name
            try:
                if path.suffix.lower() == ".json":
                    records = _load_json_records(path)
                else:
                    records = _load_csv_records(path)
            except (OSError, UnicodeDecodeError, json.JSONDecodeError, csv.Error, ValueError) as exc:
                msg = f"Malformed file {source}: {exc}"
                summary.file_errors.append(msg)
                print(msg, file=sys.stderr)
                _insert_quarantine(conn, source, source, msg, summary)
                continue

            for record in records:
                if kind == "orders":
                    _upsert_order(conn, source, record, summary)
                elif kind == "events":
                    _upsert_event(conn, source, record, summary)
                else:
                    _upsert_invoice(conn, source, record, summary)

        conn.commit()
    finally:
        conn.close()

    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ingest logistics data into SQLite.")
    parser.add_argument("folder", help="Folder containing orders/tracking/billing files")
    parser.add_argument("--db", required=True, help="Path to SQLite database file")
    args = parser.parse_args(argv)

    summary = ingest_folder(args.folder, args.db)
    print(
        f"Ingested: orders={summary.orders_inserted}, events={summary.events_inserted}, "
        f"invoices={summary.invoices_inserted}, duplicates_ignored={summary.duplicates_ignored}, "
        f"quarantined={summary.quarantined}, file_errors={len(summary.file_errors)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
