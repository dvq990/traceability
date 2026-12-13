"""SQLite storage. One file, no server: enough for a cooperative or an exporter's sourcing area.

Every table that the phone writes to has a client_id chosen on the phone, so a request that is sent again
after a dropped connection does not create a second row.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS households (
    id TEXT PRIMARY KEY,
    client_id TEXT UNIQUE,
    name TEXT NOT NULL,
    phone TEXT,
    commune TEXT NOT NULL,
    province TEXT NOT NULL,
    created_by INTEGER,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    phone TEXT UNIQUE NOT NULL,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('farmer', 'agent', 'exporter')),
    household_id TEXT REFERENCES households(id),
    pin_salt BLOB NOT NULL,
    pin_hash BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS consents (
    id INTEGER PRIMARY KEY,
    household_id TEXT NOT NULL REFERENCES households(id),
    given INTEGER NOT NULL,
    text_version TEXT NOT NULL,
    recorded_by INTEGER REFERENCES users(id),
    at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS plots (
    id TEXT PRIMARY KEY,
    client_id TEXT UNIQUE,
    household_id TEXT NOT NULL REFERENCES households(id),
    name TEXT NOT NULL,
    declared_ha REAL NOT NULL,
    geom_type TEXT NOT NULL CHECK (geom_type IN ('Point', 'Polygon')),
    coordinates TEXT NOT NULL,
    gps_accuracy_m REAL,
    source TEXT NOT NULL,
    captured_by INTEGER REFERENCES users(id),
    land_doc_type TEXT,
    land_doc_no TEXT,
    area_ha REAL,
    issues TEXT NOT NULL,
    blocking INTEGER NOT NULL,
    forest_layer TEXT,
    checked_at TEXT NOT NULL DEFAULT (datetime('now')),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS harvests (
    id INTEGER PRIMARY KEY,
    client_id TEXT UNIQUE,
    plot_id TEXT NOT NULL REFERENCES plots(id),
    season TEXT NOT NULL,
    date_from TEXT NOT NULL,
    date_to TEXT NOT NULL,
    est_kg REAL NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS tickets (
    code TEXT PRIMARY KEY,
    client_id TEXT UNIQUE,
    household_id TEXT NOT NULL REFERENCES households(id),
    season TEXT NOT NULL,
    kg REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS ticket_plots (
    code TEXT NOT NULL REFERENCES tickets(code),
    plot_id TEXT NOT NULL REFERENCES plots(id),
    PRIMARY KEY (code, plot_id)
);
CREATE TABLE IF NOT EXISTS receipts (
    id TEXT PRIMARY KEY,
    client_id TEXT UNIQUE,
    ticket_code TEXT UNIQUE NOT NULL REFERENCES tickets(code),
    agent_user INTEGER NOT NULL REFERENCES users(id),
    kg REAL NOT NULL,
    moisture REAL,
    eu_eligible INTEGER NOT NULL,
    reasons TEXT NOT NULL,
    received_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS lots (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    hs_code TEXT NOT NULL DEFAULT '0901 11',
    description TEXT NOT NULL DEFAULT 'Cà phê Robusta nhân xanh',
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS lot_receipts (
    lot_id TEXT NOT NULL REFERENCES lots(id),
    receipt_id TEXT NOT NULL UNIQUE REFERENCES receipts(id),
    PRIMARY KEY (lot_id, receipt_id)
);
CREATE TABLE IF NOT EXISTS access_log (
    id INTEGER PRIMARY KEY,
    household_id TEXT NOT NULL REFERENCES households(id),
    user_id INTEGER REFERENCES users(id),
    action TEXT NOT NULL,
    at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""


def connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def init(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.commit()


@contextmanager
def tx(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
