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
    created_by INTEGER,                 -- the agent who registered the household and may act for it
    restricted INTEGER NOT NULL DEFAULT 0,  -- processing restricted at the household's request: storage only
    delete_after TEXT,                  -- erase once this date has passed (records kept for EUDR until then)
    deidentified_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    phone TEXT UNIQUE NOT NULL,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('farmer', 'agent', 'exporter')),
    household_id TEXT REFERENCES households(id),
    pin_salt BLOB NOT NULL,
    pin_hash BLOB NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    failed_logins INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,        -- sha256 of the bearer token; the token itself is never stored
    user_id INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS consents (
    id INTEGER PRIMARY KEY,
    household_id TEXT NOT NULL REFERENCES households(id),
    given INTEGER NOT NULL,
    notice_version TEXT NOT NULL,
    notice_sha256 TEXT NOT NULL,        -- proves which text the household agreed to
    method TEXT NOT NULL CHECK (method IN ('app', 'paper', 'call')),
    evidence_ref TEXT,                  -- paper form number or call recording id when an agent records it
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
    description TEXT NOT NULL DEFAULT 'Cà phê Robusta nhân xô',
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS lot_receipts (
    lot_id TEXT NOT NULL REFERENCES lots(id),
    receipt_id TEXT NOT NULL UNIQUE REFERENCES receipts(id),
    PRIMARY KEY (lot_id, receipt_id)
);

-- processing and export (chế biến, xuất hàng)
CREATE TABLE IF NOT EXISTS batches (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    input_kg REAL NOT NULL,             -- weighed at the factory gate
    byproduct_kg REAL NOT NULL DEFAULT 0,  -- broken, black beans, husk sold outside the EU stream
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS batch_lots (
    batch_id TEXT NOT NULL REFERENCES batches(id),
    lot_id TEXT NOT NULL UNIQUE REFERENCES lots(id),  -- a purchase lot goes into one batch only
    PRIMARY KEY (batch_id, lot_id)
);
CREATE TABLE IF NOT EXISTS batch_outputs (
    id INTEGER PRIMARY KEY,
    batch_id TEXT NOT NULL REFERENCES batches(id),
    grade TEXT NOT NULL,
    kg REAL NOT NULL CHECK (kg > 0)
);
CREATE TABLE IF NOT EXISTS shipments (
    id TEXT PRIMARY KEY,
    contract_no TEXT NOT NULL,
    importer_name TEXT NOT NULL,
    importer_address TEXT NOT NULL,
    importer_email TEXT NOT NULL,
    importer_country TEXT NOT NULL,     -- ISO 3166 alpha-2
    hs_code TEXT NOT NULL DEFAULT '0901 11',
    description TEXT NOT NULL,
    container_no TEXT,
    seal_no TEXT,
    etd TEXT,
    dds_reference TEXT,                 -- returned by the EU Information System to the importer
    dds_verification TEXT,
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'shipped')),
    shipped_at TEXT,
    retain_until TEXT,                  -- shipped_at + retention years
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS shipment_items (
    shipment_id TEXT NOT NULL REFERENCES shipments(id),
    output_id INTEGER NOT NULL REFERENCES batch_outputs(id),
    kg REAL NOT NULL CHECK (kg > 0),
    PRIMARY KEY (shipment_id, output_id)
);

-- personal data protection records
CREATE TABLE IF NOT EXISTS access_log (
    id INTEGER PRIMARY KEY,
    household_id TEXT NOT NULL REFERENCES households(id),
    user_id INTEGER REFERENCES users(id),
    action TEXT NOT NULL,
    at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS data_requests (
    id TEXT PRIMARY KEY,
    client_id TEXT UNIQUE,
    household_id TEXT NOT NULL REFERENCES households(id),
    kind TEXT NOT NULL CHECK (kind IN ('access', 'correct', 'withdraw', 'restrict', 'object', 'delete')),
    detail TEXT,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'responded', 'done', 'refused')),
    respond_by TEXT NOT NULL,
    due_by TEXT NOT NULL,
    responded_at TEXT,
    completed_at TEXT,
    outcome TEXT,
    created_by INTEGER REFERENCES users(id),
    handled_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS transfers (
    id INTEGER PRIMARY KEY,
    shipment_id TEXT NOT NULL REFERENCES shipments(id),
    recipient_name TEXT NOT NULL,
    recipient_country TEXT NOT NULL,
    purpose TEXT NOT NULL,
    data_categories TEXT NOT NULL,
    legal_basis TEXT NOT NULL,
    households INTEGER NOT NULL,
    plots INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    user_id INTEGER REFERENCES users(id),
    at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""


def connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA secure_delete = ON")  # erased personal data is overwritten, not left in free pages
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
