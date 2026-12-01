<p align="center"><img src="assets/logo.jpeg" alt="nekrofeed logo" width="100%"></p>

# nekrofeed

Aggregator for notable deaths from Wikipedia's Nekrolog lists (German + English),
deduplicated via Wikidata QID, published as a single RSS 2.0 feed.

## Sources

- **German (monthly):** `https://de.wikipedia.org/wiki/Nekrolog_2026`
  (renders `Nekrolog_{Month}_{Year}`, e.g. `Nekrolog_Dezember_2026`)
- **English (yearly):** `https://en.wikipedia.org/wiki/Deaths_in_2026`
  (the current month's `## {Month}` section is used)

The "current month" is defined in `Europe/Berlin` (`src/nekrofeed/config.py`).
Fetches go through the MediaWiki API (`prop=revisions`, JSON), not HTML scraping.

## Layout

```
src/nekrofeed/
  config.py       month maps, page titles, paths, feed metadata
  wiki_client.py  MediaWiki API (wikitext + Wikidata QIDs), stdlib only
  parsers.py      DE wikitable parser + EN day-bullet parser
  wikidata.py     title -> QID resolution
  storage.py      SQLite (data/nekrofeed.db) + fallback keys
  rss.py          RSS 2.0 generation (docs/feed.xml)
  main.py         orchestration (python -m nekrofeed)
data/             nekrofeed.db, state.json, archive/YYYY-MM.json  (generated)
docs/             feed.xml + index.html                            (generated)
.github/workflows/update-feed.yml                                  (scheduled)
tests/            fixtures + unit tests (offline)
```

## Behaviour

- DE and EN entries for the same person merge into one row keyed by
  `qid:{QID}`; redlinks without an article fall back to
  `slug:{name}|{death_date}` and are retried on every run.
- RSS item GUID is the Wikidata item URL (stable); `pubDate` is the death
  date at 12:00 Europe/Berlin, so the feed is sorted by death date and
  does not reorder on every run.
- `state.json` stores page revision IDs; if neither page changed, the
  run is a no-op (no new DB rows, no feed churn).

## Usage (local test, no repo required)

Requires Python 3.11+; standard library only.

```bash
python -m pytest                      # offline unit tests
python -m nekrofeed --dry-run         # live fetch, temp DB — writes nothing
python -m nekrofeed                   # live fetch -> data/ and docs/feed.xml
python -c "import xml.etree.ElementTree as ET; ET.parse('docs/feed.xml')"
```

## Scheduling

`.github/workflows/update-feed.yml` runs `0 */2 * * *` (every 2 hours,
single line) plus manual `workflow_dispatch`. On each run it executes
`python -m nekrofeed`, then commits `data/` and `docs/` if changed.
Set `PYTHONPATH=src` via `pip install -e .` in the workflow.

## Attribution

Wikipedia content is used under
[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/deed.de).
This project links out to Wikipedia and Wikidata and does not republish
article text beyond short factual occupation/age fields compiled from the
Nekrolog lists. Code is MIT-licensed (see `LICENSE`).
