"""RSS 2.0 generation from storage rows."""

from __future__ import annotations

import html
import json
from datetime import UTC, datetime
from email.utils import format_datetime
from pathlib import Path
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

from .config import FEED_DESCRIPTION, FEED_SELF_URL, FEED_TITLE

BERLIN = ZoneInfo("Europe/Berlin")


def _pub_date(row: dict) -> str:
    """pubDate = first_seen (discovery time), fall back to death date.

    ``first_seen`` is the run time at which this entry was first observed
    (stored frozen in the DB, never rewritten by upserts), so it is precise
    to the script's 2-hour polling granularity and never changes afterwards.
    Rows that predate the field (or lack it) fall back to the death date at
    12:00 Europe/Berlin, the previous behaviour.
    """
    raw = (row.get("first_seen") or "").strip()
    dt: datetime | None = None
    if raw:
        for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S%z"):
            try:
                dt = datetime.strptime(raw, fmt)
                break
            except ValueError:
                continue
        else:
            try:
                dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            except ValueError:
                dt = None
    if dt is not None:
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)  # first_seen is stored as UTC
        return format_datetime(dt.astimezone(UTC))
    death = row.get("death_date") or ""
    try:
        dt = datetime.strptime(death, "%Y-%m-%d").replace(hour=12, tzinfo=BERLIN)
        return format_datetime(dt.astimezone(UTC))
    except ValueError:
        return format_datetime(datetime.now(BERLIN))


def _display_name(row: dict) -> str:
    return row.get("name_en") or row.get("name_de") or "Unknown"


def _sources(row: dict) -> list[str]:
    raw = row.get("sources") or ""
    try:
        val = json.loads(raw) if raw else []
    except json.JSONDecodeError:
        return [s.strip().strip("\"'") for s in str(raw).strip("[]").split(",") if s.strip()]
    return [str(s) for s in val] if isinstance(val, list) else []


def _description(row: dict) -> str:
    parts: list[str] = []
    occ = row.get("occupation_en") or row.get("occupation_de") or ""
    if occ:
        parts.append(html.escape(occ))
    age = row.get("age_en") or row.get("age_de") or ""
    if age:
        parts.append(f"({html.escape(str(age))})")
    death = row.get("death_date") or ""
    if death:
        parts.append(f"— died {html.escape(death)}")
    links: list[str] = []
    if row.get("url_en"):
        links.append(f'<a href="{html.escape(row["url_en"])}">Wikipedia (EN)</a>')
    if row.get("url_de"):
        links.append(f'<a href="{html.escape(row["url_de"])}">Wikipedia (DE)</a>')
    ref = row.get("ref_en") or row.get("ref_de") or ""
    if ref:
        links.append(f'<a href="{html.escape(ref)}">Obituary source</a>')
    text = " ".join(parts)
    if links:
        text = (text + "<br/>" if text else "") + " · ".join(links)
    show = ", ".join(_sources(row))
    if show:
        text = (text + " " if text else "") + f"[sources: {html.escape(show)}]"
    return text


def _guid(row: dict) -> tuple[str, bool]:
    """(value, isPermaLink). Prefer Wikidata item URL."""
    qid = row.get("qid")
    if qid:
        return f"https://www.wikidata.org/wiki/{qid}", True
    key = row.get("key") or _display_name(row)
    return str(key), False


def _sort_key(row: dict) -> tuple[str, str, str, str]:
    """Sort key: most recently first-seen first, then death date.

    ``pubDate`` is ``first_seen``; sorting by it keeps XML order and
    ``pubDate`` order identical so feed readers surface new items first.
    Death date breaks ties (late-entries lists usually share a run time).
    """
    return (
        row.get("first_seen") or row.get("updated") or "",
        row.get("death_date") or "",
        row.get("updated") or "",
        _display_name(row),
    )


def build_rss(rows: list[dict], *, title: str = FEED_TITLE,
              description: str = FEED_DESCRIPTION,
              self_url: str = FEED_SELF_URL,
              now: datetime | None = None) -> str:
    """Serialize rows to an RSS 2.0 document, latest item at top.

    Rows are defensively sorted (first_seen DESC, death_date DESC) here so
    the feed is always newest-first regardless of the caller's order. The
    channel ``lastBuildDate`` is ``max(first_seen)`` rather than build time
    so the file content is stable between runs that add nothing new.
    """
    ordered = sorted(rows, key=_sort_key, reverse=True)
    build_now = now if now is not None else datetime.now(BERLIN)
    if build_now.tzinfo is None:
        build_now = build_now.replace(tzinfo=BERLIN)
    # lastBuildDate: newest first_seen across rows, else build time.
    last_build = build_now
    seen_dates = [r.get("first_seen") for r in ordered if r.get("first_seen")]
    if seen_dates:
        try:
            candidate = max(
                datetime.fromisoformat(s.replace("Z", "+00:00"))
                for s in seen_dates
            )
            if candidate.tzinfo is None:
                candidate = candidate.replace(tzinfo=UTC)  # first_seen is UTC
            last_build = candidate
        except ValueError:
            last_build = build_now
    rss_el = ET.Element("rss", {"version": "2.0",
                                "xmlns:atom": "http://www.w3.org/2005/Atom"})
    channel = ET.SubElement(rss_el, "channel")
    ET.SubElement(channel, "title").text = title
    ET.SubElement(channel, "link").text = self_url
    ET.SubElement(channel, "description").text = description
    ET.SubElement(channel, "language").text = "de,en"
    ET.SubElement(channel, "atom:link",
                  {"href": self_url, "rel": "self", "type": "application/rss+xml"})
    ET.SubElement(channel, "lastBuildDate").text = format_datetime(last_build)
    for row in ordered:
        # Skip rows without a sortable date.
        if not row.get("death_date"):
            continue
        item = ET.SubElement(channel, "item")
        ET.SubElement(item, "title").text = _display_name(row)
        ET.SubElement(item, "link").text = row.get("url_en") or row.get("url_de") or self_url
        guid, permalink = _guid(row)
        g = ET.SubElement(item, "guid", {"isPermaLink": "true" if permalink else "false"})
        g.text = guid
        ET.SubElement(item, "pubDate").text = _pub_date(row)
        ET.SubElement(item, "description").text = _description(row)
        for s in _sources(row):
            cat = ET.SubElement(item, "category")
            cat.text = f"source:{s}"
        cat = ET.SubElement(item, "category")
        cat.text = f"death_date:{row['death_date']}"
        if row.get("wiki_edit_at"):
            cat = ET.SubElement(item, "category")
            cat.text = f"wiki_edit:{row['wiki_edit_at']}"
        if row.get("first_seen"):
            cat = ET.SubElement(item, "category")
            cat.text = f"first_seen:{row['first_seen']}"
    tree = ET.ElementTree(rss_el)
    ET.indent(tree, space="  ")
    return ET.tostring(rss_el, encoding="unicode")


def write_feed(rows: list[dict], feed_path: Path, **kwargs) -> Path:
    feed_path.parent.mkdir(parents=True, exist_ok=True)
    feed_path.write_text(build_rss(rows, **kwargs), encoding="utf-8")
    return feed_path
