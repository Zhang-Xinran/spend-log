"""SQLite storage for connected banks, accounts and transactions."""

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

# DATA_DIR is set on the cloud server to its persistent disk.
DATA_DIR = Path(os.getenv("DATA_DIR") or Path(__file__).resolve().parent.parent / "data")
DB_PATH = DATA_DIR / "spend-log.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id           TEXT PRIMARY KEY,          -- Plaid item_id (one per bank login)
    access_token TEXT NOT NULL,
    institution  TEXT,
    cursor       TEXT,                      -- /transactions/sync cursor
    last_synced  TEXT,
    webhook      TEXT                       -- webhook address Plaid has for this item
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

-- Things the user wants to buy.
CREATE TABLE IF NOT EXISTS wishlist (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    url     TEXT,
    name    TEXT NOT NULL,
    price   REAL,
    image   TEXT,
    note    TEXT,
    added   TEXT NOT NULL,                  -- YYYY-MM-DD
    bought  TEXT                            -- YYYY-MM-DD once bought, else NULL
);
"""


def init():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with connect() as conn:
        conn.executescript(SCHEMA)
        # Columns added after the first release.
        cols = {r[1] for r in conn.execute("PRAGMA table_info(items)")}
        if "webhook" not in cols:
            conn.execute("ALTER TABLE items ADD COLUMN webhook TEXT")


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
