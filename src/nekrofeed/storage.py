"""SQLite storage for deduplicated deaths."""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from datetime import UTC, datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS deaths (
    key TEXT PRIMARY KEY,
    qid TEXT,
    death_date TEXT NOT NULL,
    name_de TEXT,
    name_en TEXT,
    occupation_de TEXT,
    occupation_en TEXT,
    age_de TEXT,
    age_en TEXT,
    url_de TEXT,
    url_en TEXT,
    ref_de TEXT,
    ref_en TEXT,
    sources TEXT NOT NULL DEFAULT '[]',
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    updated TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_deaths_date ON deaths(death_date);
CREATE INDEX IF NOT EXISTS idx_deaths_qid ON deaths(qid);
"""


def slugify(name: str) -> str:
    """ASCII-folded, lowercased slug for fallback keys."""
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    ascii_name = re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")
    return ascii_name or "unknown"


def fallback_key(name: str, death_date: str) -> str:
    """Key for pages without a QID (redlinks)."""
    return f"slug:{slugify(name)}|{death_date}"


def _now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def merge_entries(key: str, entries: list[dict], now: str) -> dict:
    """Merge de/en partial dicts into one storage row dict."""
    de = next((e for e in entries if e.get("lang") == "de"), {})
    en = next((e for e in entries if e.get("lang") == "en"), {})
    sources = sorted({e["lang"] for e in entries if e.get("lang")})
    return {
        "key": key,
        "qid": de.get("qid") or en.get("qid"),
        "death_date": de.get("death_date") or en.get("death_date") or "",
        "name_de": de.get("name") or "",
        "name_en": en.get("name") or "",
        "occupation_de": de.get("occupation") or "",
        "occupation_en": en.get("occupation") or "",
        "age_de": de.get("age") or "",
        "age_en": en.get("age") or "",
        "url_de": de.get("url") or "",
        "url_en": en.get("url") or "",
        "ref_de": de.get("ref_url") or "",
        "ref_en": en.get("ref_url") or "",
        "sources": json.dumps(sources, ensure_ascii=False),
        "first_seen": now,
        "last_seen": now,
        "updated": now,
    }


def upsert(conn: sqlite3.Connection, rows: list[dict]) -> int:
    """Insert new deaths / update last_seen (+refresh text) for known ones."""
    cur = conn.cursor()
    for r in rows:
        existing = cur.execute(
            "SELECT first_seen FROM deaths WHERE key = ?", (r["key"],)
        ).fetchone()
        if existing is None:
            cur.execute(
                """INSERT INTO deaths (key, qid, death_date, name_de, name_en,
                   occupation_de, occupation_en, age_de, age_en, url_de, url_en,
                   ref_de, ref_en, sources, first_seen, last_seen, updated)
                   VALUES (:key, :qid, :death_date, :name_de, :name_en,
                   :occupation_de, :occupation_en, :age_de, :age_en,
                   :url_de, :url_en, :ref_de, :ref_en, :sources,
                   :first_seen, :last_seen, :updated)""",
                r,
            )
        else:
            # Refresh source texts/names, keep original first_seen.
            cur.execute(
                """UPDATE deaths SET qid = COALESCE(:qid, qid),
                   name_de = :name_de, name_en = :name_en,
                   occupation_de = :occupation_de, occupation_en = :occupation_en,
                   age_de = :age_de, age_en = :age_en,
                   url_de = :url_de, url_en = :url_en,
                   ref_de = :ref_de, ref_en = :ref_en,
                   sources = :sources, last_seen = :last_seen, updated = :updated
                   WHERE key = :key""",
                {**r, "first_seen": existing["first_seen"]},
            )
    conn.commit()
    return len(rows)


def fetch_all(conn: sqlite3.Connection) -> list[dict]:
    """All deaths, newest died first (pubDate sort key).

    Latest ``death_date`` at top; same-day ties broken by most recently
    added (``first_seen``) then most recently ``updated``, so the most
    recently discovered item is always first in the feed/theme.
    """
    return [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM deaths ORDER BY death_date DESC, "
            "first_seen DESC, updated DESC, "
            "COALESCE(name_en, name_de) ASC"
        ).fetchall()
    ]


def fetch_month(conn: sqlite3.Connection, year: int, month: int) -> list[dict]:
    prefix = f"{year:04d}-{month:02d}-"
    return [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM deaths WHERE death_date LIKE ? "
            "ORDER BY death_date DESC, first_seen DESC, updated DESC, "
            "COALESCE(name_en, name_de) ASC",
            (prefix + "%",),
        ).fetchall()
    ]
