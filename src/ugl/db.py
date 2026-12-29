"""SQLite schema for the unified game library (v1, small and explicit).

Model keeps platform (where the copy lives), acquisition_source (how it was
obtained) and status (owned/subscription_access/unredeemed_code/wishlist)
separate. A Prime Gaming claim redeemed on Epic/GOG is one Epic/GOG copy with
acquisition_source=prime_gaming, not an extra Amazon copy.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS canonical_games (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    normalized_title TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS copies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    canonical_game_id INTEGER NOT NULL REFERENCES canonical_games(id),
    platform TEXT NOT NULL,
    status TEXT NOT NULL,
    playtime_hours REAL NOT NULL DEFAULT 0,
    notes TEXT,
    UNIQUE(canonical_game_id, platform, status)
);

CREATE TABLE IF NOT EXISTS acquisitions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    copy_id INTEGER NOT NULL REFERENCES copies(id),
    acquisition_source TEXT NOT NULL,
    acquired_date TEXT,
    date_source TEXT,
    date_confidence TEXT,
    price_paid REAL,
    currency TEXT
);

CREATE TABLE IF NOT EXISTS wishlist (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    canonical_game_id INTEGER NOT NULL REFERENCES canonical_games(id),
    platform TEXT,
    added_date TEXT,
    date_source TEXT,
    date_confidence TEXT,
    notes TEXT
);

CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    snapshot_at TEXT NOT NULL,
    payload_summary TEXT
);
"""


def connect(db_path: str | Path) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path: str | Path) -> sqlite3.Connection:
    conn = connect(db_path)
    conn.executescript(SCHEMA_SQL)
    conn.commit()
    return conn
