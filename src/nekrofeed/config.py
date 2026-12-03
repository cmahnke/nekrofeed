"""Configuration for nekrofeed."""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

# --- Identity used in HTTP User-Agent and RSS --------------------------------
# Wikimedia API policy: identifiable User-Agent; override via env if needed.
USER_AGENT = os.environ.get(
    "NEKFROFEED_USER_AGENT",
    "NekloFeed/1.0 (https://nekrofeed-2b0e74.pages.gwdg.de/; User:CMahnke)",
)
FEED_TITLE = "Nekrofeed – latest notable deaths (Wikipedia)"
FEED_DESCRIPTION = (
    "Notable deaths aggregated from German and English Wikipedia Nekrolog pages, "
    "deduplicated via Wikidata QID."
)
# Committed feed self-URL (GitLab Pages unique domain serves docs/ at the root).
FEED_SELF_URL = "https://nekrofeed-2b0e74.pages.gwdg.de/feed.xml"

# --- Timezone: "current month" is defined in Berlin --------------------------
TZ = ZoneInfo("Europe/Berlin")

# --- Month names --------------------------------------------------------------
DE_MONTHS = {
    1: "Januar", 2: "Februar", 3: "Maerz", 4: "April", 5: "Mai", 6: "Juni",
    7: "Juli", 8: "August", 9: "September", 10: "Oktober",
    11: "November", 12: "Dezember",
}
DE_MONTHS_UMLAUT = {  # correct spelling for Wikipedia titles
    3: "März",
}
EN_MONTHS = {
    1: "January", 2: "February", 3: "March", 4: "April", 5: "May", 6: "June",
    7: "July", 8: "August", 9: "September", 10: "October",
    11: "November", 12: "December",
}


def de_month_title(month: int) -> str:
    """Month name for German Wikipedia page titles (handles March umlaut)."""
    if month in DE_MONTHS_UMLAUT:
        return DE_MONTHS_UMLAUT[month]
    return DE_MONTHS[month]


def current_year_month(now: datetime | None = None) -> tuple[int, int]:
    """Return (year, month) in Europe/Berlin."""
    if now is None:
        now = datetime.now(TZ)
    elif now.tzinfo is None:
        now = now.replace(tzinfo=TZ)
    local = now.astimezone(TZ)
    return local.year, local.month


# --- Page titles ---------------------------------------------------------------
def de_page_title(year: int, month: int) -> str:
    """German monthly Nekrolog, e.g. Nekrolog_Dezember_2026."""
    return f"Nekrolog_{de_month_title(month)}_{year}"


def en_page_title(year: int) -> str:
    """English yearly deaths page, e.g. Deaths_in_2026."""
    return f"Deaths_in_{year}"


# --- Filesystem ----------------------------------------------------------------
REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = REPO_ROOT / "data"
DB_PATH = DATA_DIR / "nekrofeed.db"
STATE_PATH = DATA_DIR / "state.json"
ARCHIVE_DIR = DATA_DIR / "archive"
DOCS_DIR = REPO_ROOT / "docs"
FEED_PATH = DOCS_DIR / "feed.xml"
INDEX_PATH = DOCS_DIR / "index.html"
