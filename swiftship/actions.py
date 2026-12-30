"""Dashboard actions: audit log for decisions, and replay of quarantined records."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from swiftship.ingest import (
    IngestSummary,
    _classify_file,
    _upsert_event,
    _upsert_invoice,
    _upsert_order,
    _normalize_event,
    _normalize_invoice,
    _normalize_order,
)
from swiftship.reconcile import reconcile

ACTIONS = ("Approve Dispute", "Mark Resolved", "Escalate")

_HANDLERS = {
    "orders": (_normalize_order, _upsert_order),
    "events": (_normalize_event, _upsert_event),
    "invoices": (_normalize_invoice, _upsert_invoice),
}


# ---- Audit log (kept in its own file, so rebuilding the main database keeps it) ----

def _audit_connection(audit_path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(audit_path)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS audit_log (
            log_id INTEGER PRIMARY KEY AUTOINCREMENT,
            logged_at TEXT NOT NULL,
            order_id TEXT NOT NULL,
            exception_type TEXT NOT NULL,
            reason TEXT NOT NULL,
            action TEXT NOT NULL
        )
        """
    )
    return conn


def log_action(audit_path: str | Path, order_id: str, exception_type: str, reason: str, action: str) -> None:
    if action not in ACTIONS:
        raise ValueError(f"Unknown action: {action!r}")
    logged_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn = _audit_connection(audit_path)
    try:
        conn.execute(
            "INSERT INTO audit_log (logged_at, order_id, exception_type, reason, action) VALUES (?, ?, ?, ?, ?)",
            (logged_at, order_id, exception_type, reason, action),
        )
        conn.commit()
    finally:
        conn.close()


def read_log(audit_path: str | Path) -> list[dict[str, Any]]:
    conn = _audit_connection(audit_path)
    try:
        rows = conn.execute(
            "SELECT logged_at, order_id, exception_type, reason, action FROM audit_log ORDER BY log_id DESC"
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


# ---- Edit and replay a quarantined record ----

def list_quarantine(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT record_hash, source, raw_record, reason FROM quarantine ORDER BY source, reason"
    ).fetchall()
    return [dict(row) for row in rows]


def replay_record(conn: sqlite3.Connection, record_hash: str, edited_text: str) -> tuple[bool, str]:
    """Send an edited record through normal ingestion. Returns (success, message)."""
    row = conn.execute("SELECT source FROM quarantine WHERE record_hash = ?", (record_hash,)).fetchone()
    if row is None:
        return False, "This record is no longer in quarantine."

    source = row["source"]
    kind = _classify_file(Path(source))
    if kind is None:
        return False, f"Unknown source file: {source}"

    try:
        record = json.loads(edited_text)
    except json.JSONDecodeError as exc:
        return False, f"Not valid JSON: {exc}"
    if isinstance(record, dict) and "__extra__" in record:
        return False, "Remove the __extra__ field (it holds the extra CSV columns)."

    normalize, upsert = _HANDLERS[kind]
    try:
        normalize(record)
    except Exception as exc:  # same rules as ingestion; report the reason
        return False, str(exc)

    summary = IngestSummary()
    upsert(conn, source, record, summary)
    if summary.quarantined or not (
        summary.orders_inserted
        or summary.events_inserted
        or summary.invoices_inserted
        or summary.duplicates_ignored
    ):
        conn.rollback()
        return False, "This ID already exists with different values. Nothing was changed."

    conn.execute("DELETE FROM quarantine WHERE record_hash = ?", (record_hash,))
    reconcile(conn)  # commits, and recalculates every exception
    if summary.duplicates_ignored:
        return True, "This record was already loaded. Removed from quarantine."
    return True, "Record loaded. Numbers have been recalculated."