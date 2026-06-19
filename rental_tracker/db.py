"""SQLite persistence layer for tracked markets and scraped listings."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime
from typing import Iterable, Iterator, Optional

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS markets (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL UNIQUE,   -- as entered by the user (city or zip)
    site            TEXT NOT NULL,          -- craigslist subdomain, e.g. "sfbay"
    query           TEXT,                   -- optional search keywords
    postal          TEXT,                   -- zip code for distance search
    search_distance INTEGER,               -- miles, used with postal
    currency        TEXT NOT NULL DEFAULT '$',  -- display symbol (e.g. ₹)
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS listings (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    market_id    INTEGER NOT NULL,
    cl_id        TEXT NOT NULL,            -- craigslist posting id (dedup key)
    title        TEXT,
    price        INTEGER,
    bedrooms     INTEGER,                  -- 0 == studio
    bathrooms    REAL,
    sqft         INTEGER,
    neighborhood TEXT,
    url          TEXT,
    date_scraped TEXT NOT NULL,            -- ISO date first seen
    FOREIGN KEY (market_id) REFERENCES markets(id),
    UNIQUE (market_id, cl_id)
);

CREATE INDEX IF NOT EXISTS idx_listings_market ON listings(market_id);
CREATE INDEX IF NOT EXISTS idx_listings_date ON listings(date_scraped);
"""


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """Yield a SQLite connection with row access by name."""
    config.ensure_data_dir()
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    """Create tables and indexes if they do not exist, and run migrations."""
    with connect() as conn:
        conn.executescript(SCHEMA)
        # Migration: add currency column to pre-existing databases.
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(markets)")}
        if "currency" not in cols:
            conn.execute("ALTER TABLE markets ADD COLUMN currency TEXT NOT NULL DEFAULT '$'")


# --- Markets ---------------------------------------------------------------

def add_market(
    name: str,
    site: str,
    query: Optional[str] = None,
    postal: Optional[str] = None,
    search_distance: Optional[int] = None,
    currency: str = "$",
) -> int:
    """Insert a tracked market. Returns its id. Raises on duplicate name."""
    with connect() as conn:
        cur = conn.execute(
            """INSERT INTO markets (name, site, query, postal, search_distance, currency, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (name, site, query, postal, search_distance, currency,
             datetime.utcnow().isoformat()),
        )
        return cur.lastrowid


def get_market(name: str) -> Optional[sqlite3.Row]:
    """Look up a market by the name it was added under (case-insensitive)."""
    with connect() as conn:
        return conn.execute(
            "SELECT * FROM markets WHERE lower(name) = lower(?)", (name,)
        ).fetchone()


def list_markets() -> list[sqlite3.Row]:
    with connect() as conn:
        return conn.execute("SELECT * FROM markets ORDER BY name").fetchall()


def remove_market(name: str) -> bool:
    """Delete a market and all its listings. Returns True if it existed."""
    market = get_market(name)
    if not market:
        return False
    with connect() as conn:
        conn.execute("DELETE FROM listings WHERE market_id = ?", (market["id"],))
        conn.execute("DELETE FROM markets WHERE id = ?", (market["id"],))
    return True


# --- Listings --------------------------------------------------------------

def upsert_listings(market_id: int, rows: Iterable[dict]) -> int:
    """Insert listings, ignoring any whose (market, cl_id) already exists.

    Returns the count of newly inserted (non-duplicate) listings.
    """
    today = datetime.utcnow().date().isoformat()
    inserted = 0
    with connect() as conn:
        for r in rows:
            cur = conn.execute(
                """INSERT OR IGNORE INTO listings
                   (market_id, cl_id, title, price, bedrooms, bathrooms,
                    sqft, neighborhood, url, date_scraped)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    market_id,
                    r.get("cl_id"),
                    r.get("title"),
                    r.get("price"),
                    r.get("bedrooms"),
                    r.get("bathrooms"),
                    r.get("sqft"),
                    r.get("neighborhood"),
                    r.get("url"),
                    r.get("date_scraped", today),
                ),
            )
            inserted += cur.rowcount
    return inserted


def existing_cl_ids(market_id: int) -> set[str]:
    """Return the set of cl_ids already stored for a market (for dedup)."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT cl_id FROM listings WHERE market_id = ?", (market_id,)
        ).fetchall()
    return {row["cl_id"] for row in rows}


def get_listings(
    market_id: int,
    beds: Optional[int] = None,
    max_price: Optional[int] = None,
    min_sqft: Optional[int] = None,
    limit: Optional[int] = None,
) -> list[sqlite3.Row]:
    """Fetch listings for a market with optional filters, newest first."""
    sql = "SELECT * FROM listings WHERE market_id = ?"
    params: list = [market_id]
    if beds is not None:
        sql += " AND bedrooms = ?"
        params.append(beds)
    if max_price is not None:
        sql += " AND price IS NOT NULL AND price <= ?"
        params.append(max_price)
    if min_sqft is not None:
        sql += " AND sqft IS NOT NULL AND sqft >= ?"
        params.append(min_sqft)
    sql += " ORDER BY date_scraped DESC, id DESC"
    if limit is not None:
        sql += " LIMIT ?"
        params.append(limit)
    with connect() as conn:
        return conn.execute(sql, params).fetchall()
