"""Orchestration: fetch -> parse -> dedup -> store -> RSS."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

from . import config, storage, wiki_client
from .parsers import Entry, parse_de_monthly, parse_en_yearly_month
from .rss import build_rss
from .wikidata import resolve_qids


def _wiki_url(lang: str, title: str | None) -> str | None:
    if not title:
        return None
    import urllib.parse

    return f"https://{lang}.wikipedia.org/wiki/" + urllib.parse.quote(
        title.replace(" ", "_"), safe="/:@%")


def _entry_dict(e: Entry, qid: str | None, wiki_edit_at: str | None = None) -> dict:
    return {
        "lang": e.lang,
        "name": e.name,
        "article_title": e.article_title,
        "qid": qid,
        "death_date": e.death_date,
        "occupation": e.occupation,
        "age": e.age,
        "url": _wiki_url(e.lang, e.article_title),
        "ref_url": e.ref_url,
        "wiki_edit_at": wiki_edit_at,
    }


def collect(
    year: int, month: int, *, dry_run: bool = False
) -> tuple[list[dict], dict]:
    """Fetch, parse, resolve QIDs and merge. Returns (rows, meta)."""
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    de_title = config.de_page_title(year, month)
    en_title = config.en_page_title(year)
    de_rev = wiki_client.fetch_wikitext("de", de_title)
    en_rev = wiki_client.fetch_wikitext("en", en_title)

    entries: list[Entry] = []
    if de_rev.content:
        entries.extend(parse_de_monthly(de_rev.content, year, month))
    if en_rev.content:
        entries.extend(parse_en_yearly_month(en_rev.content, year, month))

    de_qids = resolve_qids("de", [e.article_title for e in entries if e.lang == "de"])
    en_qids = resolve_qids("en", [e.article_title for e in entries if e.lang == "en"])

    # Group by QID (or fallback key) so de+en variants collapse to one row.
    groups: dict[str, list[dict]] = defaultdict(list)
    for e in entries:
        qids = de_qids if e.lang == "de" else en_qids
        qid = qids.get(e.article_title or "")
        partial = _entry_dict(
            e, qid, de_rev.timestamp if e.lang == "de" else en_rev.timestamp
        )
        if qid:
            key = f"qid:{qid}"
        else:
            key = storage.fallback_key(e.name, e.death_date)
        groups[key].append(partial)

    rows: list[dict] = []
    for key, partials in groups.items():
        rows.append(storage.merge_entries(key, partials, now))

    meta = {
        "year": year, "month": month,
        "de_title": de_title, "de_revid": de_rev.revid,
        "de_rev_timestamp": de_rev.timestamp,
        "en_title": en_title, "en_revid": en_rev.revid,
        "en_rev_timestamp": en_rev.timestamp,
        "entries": len(entries),
        "deaths": len(rows),
        "new_in_run": 0,  # filled in by caller after DB diff
        "run_at": now,
    }
    return rows, meta


def changed_since(state_path: Path, de_revid: int | None, en_revid: int | None) -> bool:
    """True if revids differ from last run (or no state yet -> run)."""
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return True
    return state.get("de_revid") != de_revid or state.get("en_revid") != en_revid


def run(dry_run: bool = False, force: bool = False) -> dict:
    year, month = config.current_year_month()
    rows, meta = collect(year, month, dry_run=dry_run)

    # No-op early-exit: neither source page changed since the last run.
    # The DB is still re-read and the RSS regenerated so a stale or
    # mis-ordered docs/feed.xml gets resynced and committed — otherwise the
    # update job produces no push and Pages never redeploys.
    if not dry_run and not force and not changed_since(
        config.STATE_PATH, meta["de_revid"], meta["en_revid"]
    ):
        conn = storage.connect(config.DB_PATH)
        meta["new_in_run"] = 0
        meta["count_total"] = len(storage.fetch_all(conn))
        if config.DB_PATH.exists():
            all_rows = storage.fetch_all(conn)
            config.DOCS_DIR.mkdir(parents=True, exist_ok=True)
            config.FEED_PATH.write_text(build_rss(all_rows), encoding="utf-8")
        conn.close()
        meta["skipped"] = True
        return meta

    db_path = (
        Path(tempfile.mkdtemp(prefix="nekrofeed-")) / "db.sqlite"
        if dry_run else config.DB_PATH
    )
    conn = storage.connect(db_path)
    known = {r["key"] for r in storage.fetch_all(conn)}
    new_keys = [r["key"] for r in rows if r["key"] not in known]
    storage.upsert(conn, rows)
    if not dry_run:
        # JSON archive for the current month (human-readable history).
        archive = config.ARCHIVE_DIR / f"{year:04d}-{month:02d}.json"
        archive.parent.mkdir(parents=True, exist_ok=True)
        month_rows = storage.fetch_month(conn, year, month)
        archive.write_text(
            json.dumps(month_rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        meta["new_in_run"] = len(new_keys)
        meta["count_total"] = len(storage.fetch_all(conn))
        # RSS regeneration.
        all_rows = storage.fetch_all(conn)
        config.DOCS_DIR.mkdir(parents=True, exist_ok=True)
        config.FEED_PATH.write_text(build_rss(all_rows), encoding="utf-8")
        config.STATE_PATH.write_text(
            json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    else:
        meta["new_in_run"] = len(new_keys)
        meta["count_total"] = len(storage.fetch_all(conn))
    conn.close()
    return meta


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="nekrofeed")
    ap.add_argument("--dry-run", action="store_true",
                    help="Run against a temp DB, write nothing to data/ or docs/")
    ap.add_argument("--force", action="store_true",
                    help="Run even if page revids are unchanged (default: early-exit)")
    args = ap.parse_args(argv)
    meta = run(dry_run=args.dry_run, force=args.force)
    print(json.dumps(meta, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
