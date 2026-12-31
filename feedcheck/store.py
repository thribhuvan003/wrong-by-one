"""SQLite tables and connections. A published run is the snapshot; there is no separate pointer to keep in step."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS run (
  id INTEGER PRIMARY KEY, revision TEXT NOT NULL, exported_at TEXT NOT NULL, content TEXT,
  delivered_field TEXT NOT NULL, parent_id INTEGER REFERENCES run(id), at TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('reading', 'published', 'blocked')), reason TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS one_published_run ON run(revision) WHERE state = 'published';
CREATE TABLE IF NOT EXISTS listed (
  run_id INTEGER NOT NULL REFERENCES run(id), shipment_id TEXT NOT NULL, unusable INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (run_id, shipment_id)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS raw_page (
  run_id INTEGER NOT NULL REFERENCES run(id), page INTEGER NOT NULL, body TEXT NOT NULL, PRIMARY KEY (run_id, page));
CREATE TABLE IF NOT EXISTS raw_row (
  run_id INTEGER NOT NULL REFERENCES run(id), ref TEXT NOT NULL, original_json TEXT NOT NULL,
  disposition TEXT NOT NULL, shipment_id TEXT, issue TEXT, duplicate_of TEXT);
CREATE INDEX IF NOT EXISTS row_by_shipment ON raw_row(run_id, shipment_id);
CREATE TABLE IF NOT EXISTS shipment (
  run_id INTEGER NOT NULL REFERENCES run(id), shipment_id TEXT NOT NULL, hub TEXT NOT NULL, promised_at TEXT NOT NULL,
  delivered_at TEXT NOT NULL, ref TEXT NOT NULL, PRIMARY KEY (run_id, shipment_id)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS unresolved (
  run_id INTEGER NOT NULL REFERENCES run(id), shipment_id TEXT NOT NULL, code TEXT NOT NULL, why TEXT NOT NULL,
  promised_at TEXT, PRIMARY KEY (run_id, shipment_id)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS novelty (
  run_id INTEGER NOT NULL REFERENCES run(id), kind TEXT NOT NULL CHECK (kind IN ('field', 'hub')), name TEXT NOT NULL,
  ref TEXT NOT NULL, PRIMARY KEY (run_id, kind, name)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS proposal (
  id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES run(id), old TEXT NOT NULL, new TEXT NOT NULL,
  documents TEXT NOT NULL, digest TEXT NOT NULL, at TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'approved', 'rejected', 'expired')),
  reviewer TEXT, decided_at TEXT);
CREATE TABLE IF NOT EXISTS carrier_file (pages TEXT NOT NULL, notice INTEGER NOT NULL);
"""


def connect(path, read_only=False):
    path = Path(path).resolve()
    db = sqlite3.connect(f"{path.as_uri()}?mode={'ro' if read_only else 'rwc'}", uri=True, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.execute("PRAGMA temp_store = MEMORY")  # keeps SQLite scratch files off the C: temp folder
    db.execute("PRAGMA cache_size = -65536")  # 64 MB, whatever the size of the file
    if not read_only:
        db.executescript(SCHEMA)
    return db


@contextmanager
def transaction(db):
    """Everything inside is kept, or none of it."""
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        db.execute("ROLLBACK")
        raise
    db.execute("COMMIT")


def get_run(db, run_id):
    row = db.execute("SELECT * FROM run WHERE id = ?", (run_id,)).fetchone()
    return {**dict(row), "reason": json.loads(row["reason"]) if row["reason"] else None} if row else None


to_json = json.JSONEncoder(sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
