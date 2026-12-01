"""Wikidata QID resolution for deduplication."""

from __future__ import annotations

from .wiki_client import batch_page_qids


def resolve_qids(
    lang: str, titles: list[str | None]
) -> dict[str, str]:
    """Resolve article titles to Wikidata QIDs (non-empty titles only)."""
    wanted = [t for t in titles if t]
    if not wanted:
        return {}
    return batch_page_qids(lang, wanted)
