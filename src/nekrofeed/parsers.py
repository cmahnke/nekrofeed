"""Wikitext parsers for German and English Nekrolog pages.

DE monthly page — one wikitable per day-section, roughly::

    == Dezember ==
    {| class="wikitable ..."
    ! Tag ! Name ! Beruf, bekannt als ! Alter ! Beleg
    |-
    | 1. Dezember || [[Michael Caine]] || britischer Schauspieler || 93 || [https://.../]
    |}

EN yearly page — month section + day subsections with bullet entries::

    ==December==
    ===1===
    *[[Michael Caine|Sir Michael Caine]], 93, English actor (...).<ref>...</ref>
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .config import DE_MONTHS, DE_MONTHS_UMLAUT, EN_MONTHS

# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def _clean(text: str) -> str:
    """Strip wikitext markup to plain text (best-effort)."""
    text = re.sub(r"\[\[([^|\]]+)\|([^\]]*)\]\]", r"\2", text)  # [[x|y]] -> y
    text = re.sub(r"\[\[([^\]]+)\]\]", r"\1", text)  # [[x]] -> x
    text = re.sub(r"\{\{[^}]*\}\}", " ", text)  # templates
    text = re.sub(r"<[^>]+>", " ", text)  # html
    text = re.sub(r"'{2,5}", "", text)  # bold/italic quotes
    text = re.sub(r"\[https?://\S+\s*([^\]]*)\]", r"\1", text)  # ext links
    return re.sub(r"\s+", " ", text).strip(" ,;")


def extract_ext_url(text: str) -> str | None:
    """First external http(s) URL in a cell/line (reference link)."""
    m = re.search(r"\[(https?://[^\]\s]+)", text)
    if m:
        return m.group(1)
    m = re.search(r"(https?://[^\]\s<]+)", text)
    return m.group(1) if m else None


def extract_wikilink(text: str) -> tuple[str | None, str | None]:
    """First [[article|display]] -> (article, display); else (None, None)."""
    m = re.search(r"\[\[([^|\]]+)(?:\|([^\]]*))?\]\]", text)
    if not m:
        return None, None
    article = m.group(1).strip()
    display = (m.group(2) or article).strip()
    return article, display


def month_number_from_name(name: str) -> int | None:
    """German or English month name -> 1..12."""
    n = name.strip()
    for num, de in DE_MONTHS.items():
        if n == de:
            return num
    for num, de in DE_MONTHS_UMLAUT.items():
        if n == de:
            return num
    for num, en in EN_MONTHS.items():
        if n.casefold() == en.casefold():
            return num
    return None


# ---------------------------------------------------------------------------
# Entry
# ---------------------------------------------------------------------------


@dataclass
class Entry:
    name: str
    article_title: str | None
    lang: str  # "de" or "en"
    death_date: str  # ISO YYYY-MM-DD
    occupation: str = ""
    age: str | None = None
    ref_url: str | None = None
    raw: str = field(default="", repr=False)


# ---------------------------------------------------------------------------
# German monthly parser
# ---------------------------------------------------------------------------

# A DE table row: | <day> || <name> || <occupation> || <age> || <ref>
# Rows are parsed by splitting on the "||" cell separator (safe against
# single pipes inside [[article|display]] wikilinks).
_DE_HEAD = re.compile(r"^(?P<day>\d{1,2})\.\s*(?P<month>.*?)\s*$")
_DE_AGE = re.compile(r"(?:≈|~)?\s*\d+")
_DE_AGE_PREFIX = re.compile(r"(?:≈|~)?\s*(?P<age>\d+)")


def _parse_de_row(line: str) -> tuple[int, str, str, str, str, str] | None:
    """Split a DE row into (day, month, name, occ, age, ref) or None."""
    # Drop the leading table-cell marker "|" then split on "||".
    body = line[1:]  # line starts with "|"
    cells = [c.strip() for c in body.split("||")]
    if len(cells) != 5:
        return None
    date_cell, name, occ, age, ref = cells
    head = _DE_HEAD.match(date_cell)
    if not head:
        return None
    if age and not _DE_AGE.fullmatch(age):
        return None
    return int(head.group("day")), head.group("month"), name, occ, age, ref


def parse_de_monthly(wikitext: str, year: int, month: int) -> list[Entry]:
    """Parse all dated rows from a German monthly Nekrolog wikitext.

    Only rows whose month name maps to ``month`` are returned (tables for
    "Datum unbekannt" have no date and are skipped).
    """
    entries: list[Entry] = []
    for line in wikitext.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        parsed = _parse_de_row(line)
        if not parsed:
            continue
        day, mname, name_cell, occ, age, ref = parsed
        if mname and month_number_from_name(mname) != month:
            continue
        article, display = extract_wikilink(name_cell)
        name = _clean(display or name_cell)
        if not name:
            continue
        occ_text = _clean(occ)
        age_norm = _clean(age) or None
        ref_url = extract_ext_url(ref)
        entries.append(
            Entry(
                name=name,
                article_title=article,
                lang="de",
                death_date=f"{year:04d}-{month:02d}-{day:02d}",
                occupation=occ_text,
                age=age_norm,
                ref_url=ref_url,
                raw=line,
            )
        )
    return entries


# ---------------------------------------------------------------------------
# English yearly parser (current-month section only)
# ---------------------------------------------------------------------------

_EN_MONTH_HEADING = re.compile(r"^==\s*([^=\n]+?)\s*==\s*$")
_EN_DAY_HEADING = re.compile(r"^===\s*(\d{1,2})\s*===\s*$")
_EN_OTHER_HEADING = re.compile(r"^(={2,6})\s*([^=\n]+?)\s*\1\s*$")


def parse_en_yearly_month(
    wikitext: str, year: int, month: int
) -> list[Entry]:
    """Parse entries under ``## {MonthEnglish}`` in the EN yearly page."""
    target = EN_MONTHS[month].casefold()
    entries: list[Entry] = []
    in_section = False
    current_day: int | None = None
    for line in wikitext.splitlines():
        stripped = line.strip()
        mh = _EN_MONTH_HEADING.match(stripped)
        if mh:
            in_section = mh.group(1).strip().casefold() == target
            current_day = None
            continue
        if not in_section:
            continue
        # Any other heading level ends the day subsection
        dh = _EN_DAY_HEADING.match(stripped)
        if dh:
            current_day = int(dh.group(1))
            continue
        oh = _EN_OTHER_HEADING.match(stripped)
        if oh and not _EN_DAY_HEADING.match(stripped):
            # e.g. ==References== or ===...=== with non-numeric title
            if stripped.startswith("=="):
                in_section = False
            current_day = None
            continue
        if current_day is None:
            continue
        if not stripped.startswith("*"):
            continue
        body = stripped.lstrip("*").strip()
        # The name must be the first wikilink (fixes {{ill}} entries being
        # parsed as the organisation they mention instead of the person).
        if not body.startswith("[["):
            continue
        # Drop the citation <ref>...</ref>
        body_noref = re.sub(r"<ref[^>]*>.*?</ref>", "", body)
        article, display = extract_wikilink(body_noref)
        name = _clean(display or body_noref.split(",")[0])
        if not name:
            continue
        # age = first standalone number right after the wikilink / name
        age_m = re.search(r"\]\]\s*,\s*(\d{1,3})\b", body_noref)
        if not age_m:
            age_m = re.search(rf"^{re.escape(str(display or ''))}\s*,\s*(\d{{1,3}})\b",
                              body_noref)
        age = age_m.group(1) if age_m else None
        # Strip the "[[Article|Display]], <age>," prefix to get the occupation.
        occ_src = re.sub(r"^\[\[[^\]]+\]\]\s*,\s*\d{1,3}\s*,?", "", body_noref)
        occ = _clean(occ_src)
        ref = extract_ext_url(body)
        entries.append(
            Entry(
                name=name,
                article_title=article,
                lang="en",
                death_date=f"{year:04d}-{month:02d}-{current_day:02d}",
                occupation=occ[:500],
                age=age,
                ref_url=ref,
                raw=stripped[:1000],
            )
        )
    return entries
