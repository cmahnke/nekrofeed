<p align="center"><img src="assets/logo.jpeg" alt="nekrofeed logo" width="100%"></p>

# nekrofeed

Aggregator for notable deaths from Wikipedia's Nekrolog lists (German + English),
deduplicated via Wikidata QID, published as a single RSS 2.0 feed.

- Live site: [https://nekrofeed-2b0e74.pages.gwdg.de/](https://nekrofeed-2b0e74.pages.gwdg.de/)
- RSS feed: [https://nekrofeed-2b0e74.pages.gwdg.de/feed.xml](https://nekrofeed-2b0e74.pages.gwdg.de/feed.xml)

## Sources

- **German (monthly):** [Nekrolog 2026](https://de.wikipedia.org/wiki/Nekrolog_2026)
  (renders `Nekrolog_{Month}_{Year}`, e.g. `Nekrolog_Dezember_2026`; the March
  title uses the umlaut: `Nekrolog_März_{Year}`)
- **English (yearly):** [Deaths in 2026](https://en.wikipedia.org/wiki/Deaths_in_2026)
  (the current month's `## {Month}` section is used)

The year and "current month" are computed dynamically in `Europe/Berlin`
(`src/nekrofeed/config.py`), so the 2026 links above are examples that go stale
every January.
Fetches go through the MediaWiki API (`prop=revisions` for wikitext,
`prop=pageprops` for Wikidata QIDs, JSON), not HTML scraping.

## Layout

```
src/nekrofeed/
  __init__.py     version
  __main__.py     `python -m nekrofeed` entry point
  config.py       month maps, page titles, paths, feed metadata, User-Agent
  wiki_client.py  MediaWiki API (wikitext + Wikidata QIDs), stdlib only
  parsers.py      DE wikitable parser + EN day-bullet parser
  wikidata.py     title -> QID resolution
  storage.py      SQLite (data/nekrofeed.db) + fallback keys
  rss.py          RSS 2.0 generation (docs/feed.xml)
  main.py         orchestration (python -m nekrofeed)
data/             nekrofeed.db, state.json, archive/YYYY-MM.json  (generated,
                  intentionally tracked)
docs/             feed.xml (generated) + index.html, logo.jpg, fonts/ (static)
assets/           logo.jpeg (README header; not deployed to Pages)
pyproject.toml    ruff + pytest config (runtime is stdlib-only)
tests/            fixtures + unit tests (offline)
.gitlab-ci.yml    lint+test, scheduled feed update, GitLab Pages deploy
.github/          original GitHub Actions workflows + dependabot.yml
                  (kept for reference / a possible return to GitHub)
```

## Behaviour

- DE and EN entries for the same person merge into one row keyed by
  `qid:{QID}`. Whenever Wikidata QID resolution returns nothing (a redlink, or an
  article without a Wikidata item), the entry falls back to
  `slug:{name}|{death_date}` and is retried on every run. English entries
  without a `[[wikilink]]` are dropped. If a slug row later gains a QID, a new
  `qid:…` row is inserted and the old slug row is never deleted.
- RSS item GUID is the Wikidata item URL (stable, `isPermaLink="true"`); for
  fallback rows it is the raw `slug:…` key (`isPermaLink="false"`).
  `pubDate` is the discovery time (`first_seen`, the run at which the entry was
  first observed, stored frozen in the DB and never rewritten), so the feed is
  sorted newest-discovered-first and does not reorder on every run. Rows without
  `first_seen` fall back to the death date at 12:00 Europe/Berlin. The source
  page's last-edit time is kept as `wiki_edit:{timestamp}` (and
  `first_seen:{…}`) categories, never as `pubDate` (it is page-level, not
  per-entry); `lastBuildDate` is the newest `first_seen` so the file is stable
  between runs that add nothing. Each item also carries `source:de|en` and
  `death_date:{YYYY-MM-DD}` categories, and its description is
  `occupation (age) — died {date}` plus outbound Wikipedia/obituary links.
- `state.json` stores the full run metadata (page titles, revision IDs and
  timestamps, entry/death/new counts, run time). If neither source page changed
  since the last run, the DB/archived/state writes are skipped, but
  `docs/feed.xml` is still regenerated from the DB so a stale or mis-ordered
  feed gets resynced (and committed by CI). Use `--force` to skip that check.
- API calls retry with backoff (1s → 2s → 4s, honours `Retry-After`, retries on
  429/5xx, fails fast on other 4xx, 30s timeout).

## Usage

Requires Python 3.11+; the runtime uses the standard library only. Install once
from a checkout (or prefix commands with `PYTHONPATH=src`):

```bash
pip install -e .
python -m pytest                      # offline unit tests
python -m nekrofeed --dry-run         # live fetch, temp DB — writes nothing
python -m nekrofeed                   # live fetch -> data/ and docs/feed.xml
python -m nekrofeed --force           # run even if page revids are unchanged
python -c "import xml.etree.ElementTree as ET; ET.parse('docs/feed.xml')"
```

`--dry-run` still performs live Wikipedia API calls; only the offline test suite
is network-free. Tests additionally need `pytest`, `fonttools` and `brotli`
(`tests/test_index_fonts.py` checks the vendored fonts in `docs/`).

Configuration: set `NEKFROFEED_USER_AGENT` to override the Wikimedia
User-Agent header (`config.py`, default `NekloFeed/1.0 …`).

## Scheduling

[.gitlab-ci.yml](.gitlab-ci.yml) defines three jobs:

- `lint-test` runs `ruff check .` + `pytest -q` (plus a check that `docs/`
  fonts are vendored, no CDN references) on every pipeline.
- `update-feed` runs only on the **pipeline schedule** (every 2 hours at :07
  UTC), via *Run pipeline* (web), and via **pipeline trigger token** (webhook).
  It executes `python -m nekrofeed --force`,
  then commits `data/` (DB, state, archive) and `docs/` if changed — the commit
  message carries `[ci skip]` so the bot push does not re-trigger pipelines —
  and pushes using the job token. The `resource_group` serializes runs so two
  updates never race.
- `pages` rebuilds the feed (`python -m nekrofeed --force`) and publishes
  `docs/` via GitLab Pages on every `main` pipeline.

The schedule lives in CI/CD → **Schedules** (project setting, not in the
repository), created with cron `7 */2 * * *` on `main`. The Pages feed is
rebuilt on each deploy but never committed back, so the deployed `feed.xml`
can differ from the committed one.

### On-demand update (webhook)

A pipeline trigger token (`feed-update-webhook`, project setting CI/CD →
Pipeline trigger tokens) allows kicking off an update run from anywhere:

```bash
curl -s -X POST -F token="$(cat .gitlab-trigger-token)" -F ref=main \
  https://gitlab.gwdg.de/api/v4/projects/61972/trigger/pipeline
```

The token is kept in the gitignored `.gitlab-trigger-token` file locally and
can be revoked any time in the project settings.

## Attribution

Wikipedia content is used under
[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/deed.de).
This project links out to Wikipedia and Wikidata and does not republish
article text beyond short factual occupation/age fields compiled from the
Nekrolog lists. Fonts under `docs/fonts/` are used under the
[SIL Open Font License](https://openfontlicense.org/) (see `docs/fonts/NOTICE.md`).
Code is [MIT-licensed](LICENSE).
