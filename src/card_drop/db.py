"""SQLite job table. One database per destination drive, at <dest>/.carddrop/card-drop.sqlite."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS offloads (
  id INTEGER PRIMARY KEY,
  card TEXT NOT NULL,           -- a retry adds a new row; the latest row per card is current
  source TEXT NOT NULL,
  dest TEXT NOT NULL,
  started_at REAL NOT NULL,
  finished_at REAL,
  status TEXT NOT NULL,          -- running | verified | mismatch | incomplete
  detail TEXT,
  bytes INTEGER DEFAULT 0,
  files INTEGER DEFAULT 0,
  footage_seconds REAL,
  review_ready_at REAL,
  mhl TEXT
);
CREATE TABLE IF NOT EXISTS clips (
  offload_id INTEGER NOT NULL REFERENCES offloads(id),
  path TEXT NOT NULL,
  size INTEGER,
  mtime REAL,
  source_xxh64 TEXT,
  dest_xxh64 TEXT,
  status TEXT NOT NULL,          -- verified | mismatch | missing
  is_media INTEGER DEFAULT 0,
  duration REAL,
  has_audio INTEGER,
  PRIMARY KEY (offload_id, path)
);
CREATE TABLE IF NOT EXISTS jobs (
  offload_id INTEGER NOT NULL REFERENCES offloads(id),
  clip TEXT NOT NULL,
  stage TEXT NOT NULL,           -- probe | transcribe
  status TEXT NOT NULL,          -- pending | done | flagged | failed
  attempts INTEGER DEFAULT 0,
  detail TEXT,
  started_at REAL,
  finished_at REAL,
  PRIMARY KEY (offload_id, clip, stage)
);
"""


def connect(dest: Path) -> sqlite3.Connection:
    d = Path(dest) / ".carddrop"
    d.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(d / "card-drop.sqlite", timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SCHEMA)
    return con


def now() -> float:
    return time.time()
