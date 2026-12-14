"""SQLite storage for connected banks, accounts and transactions."""

import sqlite3
from contextlib import contextmanager
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "spend-log.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id           TEXT PRIMARY KEY,          -- Plaid item_id (one per bank login)
    access_token TEXT NOT NULL,
    institution  TEXT,
    cursor       TEXT,                      -- /transactions/sync cursor
    last_synced  TEXT
);

CREATE TABLE IF NOT EXISTS accounts (
    id          TEXT PRIMARY KEY,
    item_id     TEXT REFERENCES items(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    mask        TEXT,
    type        TEXT,
    subtype     TEXT
);

-- amount > 0 means money going out (Plaid's convention); < 0 is money coming in.
CREATE TABLE IF NOT EXISTS transactions (
    id          TEXT PRIMARY KEY,
    account_id  TEXT,                       -- NULL for cash entered by hand
    date        TEXT NOT NULL,              -- YYYY-MM-DD
    name        TEXT NOT NULL,
    merchant    TEXT,
    amount      REAL NOT NULL,
    category    TEXT NOT NULL,              -- category from the bank feed
    user_category TEXT,                     -- the user's override, if any
    note        TEXT,
    pending     INTEGER NOT NULL DEFAULT 0,
    manual      INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_tx_date ON transactions(date);
"""


def init():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with connect() as conn:
        conn.executescript(SCHEMA)


@contextmanager
def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()
