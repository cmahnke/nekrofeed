"""Unit tests for parsers, dedup/storage and RSS output."""

from __future__ import annotations

import json
import sys
import urllib.error
import xml.etree.ElementTree as ET
from pathlib import Path

from nekrofeed import storage
from nekrofeed.main import changed_since
from nekrofeed.parsers import parse_de_monthly, parse_en_yearly_month
from nekrofeed.rss import build_rss
from nekrofeed.wiki_client import WikiAPIError, _get_json

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.fixtures.sample_wikitext import DE_DEZEMBER, EN_2026  # noqa: E402


def test_parse_de_monthly() -> None:
    entries = parse_de_monthly(DE_DEZEMBER, year=2026, month=12)
    assert len(entries) == 3
    first = entries[0]
    assert first.name == "Michael Caine"
    assert first.article_title == "Michael Caine"
    assert first.death_date == "2026-12-01"
    assert first.age == "93"
    assert first.ref_url == "https://deadline.com/x"
    assert first.lang == "de"
    # Piped link: display name differs from article title.
    sangi = entries[1]
    assert sangi.name == "Wladimir Sangi"
    assert sangi.article_title == "Wladimir Michailowitsch Sangi"


def test_parse_de_monthly_wrong_month_excluded() -> None:
    assert parse_de_monthly(DE_DEZEMBER, year=2026, month=11) == [
        e for e in parse_de_monthly(DE_DEZEMBER, year=2026, month=12)
        if e.death_date.startswith("2026-11")
    ]


def test_parse_en_yearly_month_current_month_only() -> None:
    entries = parse_en_yearly_month(EN_2026, year=2026, month=12)
    names = [e.name for e in entries]
    # December section: 3 entries under ===1=== ; April landings + November excluded.
    assert "Sir Michael Caine" in names
    assert "Vladimir Sangi" in names
    assert "Only English Person" in names
    assert "November Person" not in names
    # Empty ===2=== subsection yields nothing.
    assert all(e.death_date == "2026-12-01" for e in entries)


def test_parse_en_age_and_occupation() -> None:
    entries = parse_en_yearly_month(EN_2026, year=2026, month=12)
    caine = next(e for e in entries if "Caine" in e.name)
    assert caine.age == "93"
    assert caine.article_title == "Michael Caine"
    assert "English actor" in caine.occupation


def test_ill_template_entries_are_skipped() -> None:
    text = (
        "==December==\n===1===\n"
        "*{{ill|Alfons Tomke|pl}}, 108, Polish activist.<ref>[https://x.y/z T]</ref>\n"
        "*[[Real Person]], 50, tester.<ref>[https://x.y/r R]</ref>\n"
    )
    entries = parse_en_yearly_month(text, year=2026, month=12)
    assert [e.name for e in entries] == ["Real Person"]


def test_dedup_qid_merge(tmp_path) -> None:  # noqa: ANN001
    conn = storage.connect(tmp_path / "t.db")
    now = "2026-12-01T00:00:00Z"
    de = {"lang": "de", "name": "Michael Caine", "qid": "Q123",
          "death_date": "2026-12-01", "occupation": "britischer Schauspieler",
          "age": "93", "url": "https://de.wikipedia.org/wiki/Michael_Caine",
          "ref_url": "https://deadline.com/x",
          "wiki_edit_at": "2026-11-30T23:00:00Z"}
    en = {"lang": "en", "name": "Sir Michael Caine", "qid": "Q123",
          "death_date": "2026-12-01", "occupation": "English actor",
          "age": "93", "url": "https://en.wikipedia.org/wiki/Michael_Caine",
          "ref_url": "https://deadline.com/x",
          "wiki_edit_at": "2026-12-01T01:00:00Z"}
    rows = storage.upsert(conn, [
        storage.merge_entries("qid:Q123", [de], now),
        storage.merge_entries("qid:Q123", [de, en], now),
    ])
    assert rows == 2
    all_rows = storage.fetch_all(conn)
    assert len(all_rows) == 1
    assert all_rows[0]["qid"] == "Q123"
    # Second upsert refreshed the row (sources now include en).
    assert "en" in all_rows[0]["sources"]
    # wiki_edit_at = source revision timestamp at first discovery, frozen
    # thereafter (second upsert must not rewrite it).
    assert all_rows[0]["wiki_edit_at"] == "2026-11-30T23:00:00Z"
    assert all_rows[0]["first_seen"] == now
    conn.close()


def test_upsert_freezes_first_seen_and_wiki_edit_at(tmp_path) -> None:  # noqa: ANN001
    conn = storage.connect(tmp_path / "t.db")
    e1 = {"lang": "de", "name": "X", "qid": "Q9", "death_date": "2026-12-01",
          "occupation": "", "age": "1", "url": "", "ref_url": "",
          "wiki_edit_at": "2026-11-30T00:00:00Z"}
    storage.upsert(conn, [storage.merge_entries("qid:Q9", [e1], "2026-12-01T01:00:00Z")])
    e2 = {**e1, "wiki_edit_at": "2026-12-02T00:00:00Z"}
    storage.upsert(conn, [storage.merge_entries("qid:Q9", [e2], "2026-12-02T01:00:00Z")])
    row = storage.fetch_all(conn)[0]
    assert row["first_seen"] == "2026-12-01T01:00:00Z"  # never rewritten
    assert row["wiki_edit_at"] == "2026-11-30T00:00:00Z"  # frozen likewise
    assert row["last_seen"] == "2026-12-02T01:00:00Z"
    conn.close()


def test_fallback_key_for_redlink() -> None:
    assert storage.fallback_key("Müller, Hans", "2026-12-02") == "slug:muller-hans|2026-12-02"


def test_build_rss_is_well_formed_and_sorted() -> None:
    rows = [
        {"qid": "Q2", "key": "qid:Q2", "death_date": "2026-12-02",
         "name_en": "B Person", "name_de": "B Person", "occupation_en": "x",
         "occupation_de": "", "age_en": "1", "age_de": "",
         "url_en": "https://en.wikipedia.org/wiki/B", "url_de": "",
         "ref_en": "", "ref_de": "", "sources": '["en"]',
         "first_seen": "2026-12-02T06:00:00Z", "updated": "2026-12-02T06:00:00Z",
         "wiki_edit_at": "2026-12-02T05:30:00Z"},
        {"qid": "Q1", "key": "qid:Q1", "death_date": "2026-12-01",
         "name_en": "A Person", "name_de": "A Person", "occupation_en": "y",
         "occupation_de": "", "age_en": "2", "age_de": "",
         "url_en": "", "url_de": "", "ref_en": "", "ref_de": "",
         "sources": '["de","en"]',
         "first_seen": "2026-12-01T06:00:00Z", "updated": "2026-12-01T06:00:00Z",
         "wiki_edit_at": "2026-12-01T05:30:00Z"},
    ]
    xml = build_rss(rows)
    root = ET.fromstring(xml)
    assert root.tag == "rss" and root.get("version") == "2.0"
    items = root.find("channel").findall("item")
    assert len(items) == 2
    guids = [i.find("guid").text for i in items]
    assert "https://www.wikidata.org/wiki/Q1" in guids
    # Descending by first_seen (= pubDate): later discovery first.
    assert items[0].find("pubDate").text is not None
    assert "02 Dec 2026" in items[0].find("pubDate").text
    assert items[0].find("pubDate").text.endswith("+0000")  # UTC first_seen
    # pubDate must equal first_seen exactly (stored as UTC, no offset shift).
    assert "06:00:00 +0000" in items[0].find("pubDate").text
    assert "01 Dec 2026" in items[1].find("pubDate").text
    assert "06:00:00 +0000" in items[1].find("pubDate").text
    # Sources category rendered without JSON brackets/quotes.
    assert items[1].find("description").text is not None
    assert "[sources: de, en]" in items[1].find("description").text
    # Wiki edit / first_seen / death date categories present.
    cats0 = [c.text for c in items[0].findall("category")]
    assert "death_date:2026-12-02" in cats0
    assert "wiki_edit:2026-12-02T05:30:00Z" in cats0
    assert "first_seen:2026-12-02T06:00:00Z" in cats0


def test_build_rss_pubdate_falls_back_to_death_date() -> None:
    """Rows without first_seen keep the old death-date-at-noon pubDate."""
    rows = [
        {"qid": "Q1", "key": "qid:Q1", "death_date": "2026-12-01",
         "name_en": "A Person", "name_de": "", "occupation_en": "",
         "occupation_de": "", "age_en": "", "age_de": "",
         "url_en": "", "url_de": "", "ref_en": "", "ref_de": "",
         "sources": '["de"]'},  # no first_seen / updated / wiki_edit_at
    ]
    xml = build_rss(rows)
    item = ET.fromstring(xml).find("channel").find("item")
    pub = item.find("pubDate").text or ""
    assert "01 Dec 2026" in pub
    # 12:00 Berlin (CET, UTC+1 in December) rendered in UTC.
    assert "11:00:00 +0000" in pub
    assert "wiki_edit:" not in pub  # missing fields never leak into pubDate


# ---------------------------------------------------------------------------
# Wikipedia API rate limiting (offline, mocked urlopen)
# ---------------------------------------------------------------------------


class _FakeResponse:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def __enter__(self):  # noqa: ANN204
        return self

    def __exit__(self, *exc) -> None:
        return None

    def read(self) -> bytes:
        return self._payload


def _http_error(code: int, headers: dict | None = None) -> urllib.error.HTTPError:
    err = urllib.error.HTTPError("https://x/", code, "err", hdrs=None, fp=None)
    if headers:
        err.headers = headers  # type: ignore[attr-defined]
    return err


def test_get_json_retries_then_succeeds(monkeypatch) -> None:  # noqa: ANN001
    sleeps: list[float] = []
    calls = {"n": 0}

    def flaky(req, timeout=None):  # noqa: ANN001, ANN202
        calls["n"] += 1
        if calls["n"] < 3:
            raise _http_error(429)
        return _FakeResponse(b'{"ok": true}')

    monkeypatch.setattr("urllib.request.urlopen", flaky)
    monkeypatch.setattr("time.sleep", sleeps.append)

    data = _get_json("https://de.wikipedia.org/w/api.php?x", attempts=4)
    assert data == {"ok": True}
    assert calls["n"] == 3
    assert len(sleeps) == 2  # backed off before each retry


def test_get_json_honors_retry_after(monkeypatch) -> None:  # noqa: ANN001
    sleeps: list[float] = []
    calls = {"n": 0}

    def flaky(req, timeout=None):  # noqa: ANN001, ANN202
        calls["n"] += 1
        if calls["n"] == 1:
            raise _http_error(503, {"Retry-After": "6"})
        return _FakeResponse(b'{"ok": true}')

    monkeypatch.setattr("urllib.request.urlopen", flaky)
    monkeypatch.setattr("time.sleep", sleeps.append)

    assert _get_json("https://x/api.php", attempts=2) == {"ok": True}
    assert sleeps == [6.0]


def test_get_json_fail_fast_on_client_error(monkeypatch) -> None:  # noqa: ANN001
    calls = {"n": 0}

    def hard_fail(req, timeout=None):  # noqa: ANN001, ANN202
        calls["n"] += 1
        raise _http_error(404)

    monkeypatch.setattr("urllib.request.urlopen", hard_fail)
    monkeypatch.setattr("time.sleep", lambda s: None)

    try:
        _get_json("https://x/api.php", attempts=4)
    except WikiAPIError as exc:
        assert exc.status == 404
        assert calls["n"] == 1  # no retries on 4xx
    else:
        raise AssertionError("expected WikiAPIError")


def test_get_json_raises_after_exhausting_retries(monkeypatch) -> None:  # noqa: ANN001
    calls = {"n": 0}

    def always_500(req, timeout=None):  # noqa: ANN001, ANN202
        calls["n"] += 1
        raise _http_error(500)

    monkeypatch.setattr("urllib.request.urlopen", always_500)
    monkeypatch.setattr("time.sleep", lambda s: None)

    try:
        _get_json("https://x/api.php", attempts=3)
    except WikiAPIError as exc:
        assert exc.status == 500
        assert calls["n"] == 3
    else:
        raise AssertionError("expected WikiAPIError")


def test_changed_since_true_when_same(tmp_path) -> None:  # noqa: ANN001
    state = tmp_path / "state.json"
    state.write_text(json.dumps({"de_revid": 10, "en_revid": 20}), encoding="utf-8")
    assert changed_since(state, 10, 20) is False  # same revids -> skip
    assert changed_since(state, 11, 20) is True
    assert changed_since(state, 10, 21) is True
    assert changed_since(tmp_path / "missing.json", 10, 20) is True  # no state -> run
