import json

from swiftship.actions import list_quarantine, log_action, read_log, replay_record
from swiftship.db import connect_db
from swiftship.ingest import ingest_folder
from swiftship.reconcile import get_total_at_risk, reconcile


def _seed_db(tmp_path):
    db = tmp_path / "s.db"
    ingest_folder("data/seed", db)
    conn = connect_db(db)
    reconcile(conn)
    return conn


def _find(conn, text):
    return next(r for r in list_quarantine(conn) if text in r["raw_record"])


def test_replay_fixed_record(tmp_path):
    conn = _seed_db(tmp_path)
    row = _find(conn, "SEED-BAD-ORD-1")
    fixed = row["raw_record"].replace("not-a-valid-date", "2026-12-20T00:00:00Z")
    ok, _ = replay_record(conn, row["record_hash"], fixed)
    assert ok
    assert len(list_quarantine(conn)) == 5
    assert get_total_at_risk(conn) == 2345636 + 6000  # 5% of $1,200
    assert replay_record(conn, row["record_hash"], fixed)[0] is False  # cannot add twice


def test_replay_still_bad_record_stays(tmp_path):
    conn = _seed_db(tmp_path)
    row = _find(conn, "SEED-BAD-ORD-1")
    ok, message = replay_record(conn, row["record_hash"], row["raw_record"])
    assert not ok and "promised_at" in message
    assert len(list_quarantine(conn)) == 6


def test_replay_conflicting_id_changes_nothing(tmp_path):
    conn = _seed_db(tmp_path)
    row = _find(conn, "SEED-BAD-ORD-1")
    record = json.loads(row["raw_record"])
    record.update(order_id="SEED-ORD-001", promised_at="2026-12-20T00:00:00Z")
    ok, _ = replay_record(conn, row["record_hash"], json.dumps(record))
    assert not ok
    assert len(list_quarantine(conn)) == 6
    assert get_total_at_risk(conn) == 2345636


def test_audit_log(tmp_path):
    path = tmp_path / "audit.db"
    log_action(path, "SEED-ORD-012", "Late", "Past Due", "Escalate")
    assert read_log(path)[0]["action"] == "Escalate"