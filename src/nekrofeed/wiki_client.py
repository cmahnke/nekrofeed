"""MediaWiki API client (stdlib only).

Wikimedia API politeness: identifiable User-Agent (see config.USER_AGENT),
retries with exponential backoff + Retry-After handling on 429/5xx,
fail-fast on 4xx client errors.
"""

from __future__ import annotations

import json
import random
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from .config import USER_AGENT

# Transient server-side / rate-limit statuses worth retrying.
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
MAX_ATTEMPTS = 4
BASE_BACKOFF_SECONDS = 1.0
MAX_BACKOFF_SECONDS = 8.0
_TIMEOUT = 30


class WikiAPIError(RuntimeError):
    """Non-retryable API failure (or retries exhausted)."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class PageRevision:
    title: str
    pageid: int | None
    revid: int | None
    content: str  # wikitext (empty string if missing)
    timestamp: str | None = None  # ISO 8601 UTC, e.g. 2026-12-02T07:00:00Z


def _parse_retry_after(headers) -> float | None:
    """Seconds from Retry-After header (numeric only), capped."""
    if headers is None:
        return None
    raw = headers.get("Retry-After")
    if raw is None:
        return None
    try:
        return min(float(raw), MAX_BACKOFF_SECONDS)
    except (TypeError, ValueError):
        return None  # e.g. HTTP-date form: fall back to computed backoff


def _backoff_seconds(attempt: int) -> float:
    """Exponential backoff with small jitter: 1s, 2s, 4s, … (capped)."""
    delay = min(BASE_BACKOFF_SECONDS * (2 ** (attempt - 1)), MAX_BACKOFF_SECONDS)
    return delay * (0.75 + random.random() * 0.5)


def _get_json(url: str, *, attempts: int = MAX_ATTEMPTS) -> dict:
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(  # noqa: S310 (trusted Wikimedia hosts)
                req, timeout=_TIMEOUT
            ) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code not in RETRYABLE_STATUS_CODES:
                raise WikiAPIError(f"HTTP {exc.code} for {url}: {exc.reason}", exc.code) from exc
            delay = _parse_retry_after(exc.headers)
            if attempt == attempts:
                break
            time.sleep(delay if delay is not None else _backoff_seconds(attempt))
        except urllib.error.URLError as exc:
            last_error = exc
            if attempt == attempts:
                break
            time.sleep(_backoff_seconds(attempt))
    if isinstance(last_error, urllib.error.HTTPError):
        raise WikiAPIError(f"HTTP {last_error.code} for {url}: {last_error.reason}",
                           last_error.code) from last_error
    raise WikiAPIError(f"Failed to fetch {url}: {last_error}") from last_error


def _api_url(lang: str, params: dict) -> str:
    params.setdefault("format", "json")
    params.setdefault("formatversion", "2")
    return f"https://{lang}.wikipedia.org/w/api.php?" + urllib.parse.urlencode(params)


def fetch_wikitext(lang: str, title: str) -> PageRevision:
    """Fetch the current wikitext of a single page.

    Also returns the current revision's timestamp (one extra field on
    the existing request, no additional API call) so callers can record
    when the list page itself was last edited.
    """
    data = _get_json(
        _api_url(
            lang,
            {
                "action": "query",
                "prop": "revisions",
                "rvprop": "ids|timestamp|content",
                "rvslots": "main",
                "titles": title,
            },
        )
    )
    pages = data.get("query", {}).get("pages", [])
    if not pages:
        return PageRevision(title=title, pageid=None, revid=None, content="")
    page = pages[0]
    revs = page.get("revisions") or []
    if not revs:
        return PageRevision(title=page.get("title", title), pageid=page.get("pageid"),
                            revid=None, content="")
    rev = revs[0]
    content = rev.get("slots", {}).get("main", {}).get("content", "")
    return PageRevision(title=page.get("title", title), pageid=page.get("pageid"),
                        revid=rev.get("revid"), content=content,
                        timestamp=rev.get("timestamp"))


def batch_page_qids(lang: str, titles: list[str]) -> dict[str, str]:
    """Map article title -> Wikidata QID (batches of 50)."""
    result: dict[str, str] = {}
    unique = list(dict.fromkeys(t for t in titles if t))
    for i in range(0, len(unique), 50):
        batch = unique[i:i + 50]
        data = _get_json(
            _api_url(
                lang,
                {
                    "action": "query",
                    "prop": "pageprops",
                    "ppprop": "wikibase_item",
                    "titles": "|".join(batch),
                },
            )
        )
        for page in data.get("query", {}).get("pages", []):
            title = page.get("title")
            qid = (page.get("pageprops") or {}).get("wikibase_item")
            if title and qid:
                result[title] = qid
    return result
