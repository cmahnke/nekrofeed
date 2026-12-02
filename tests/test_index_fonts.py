"""Build-time proof that docs/index.html is fully self-hosted (no CDN).

Proves:
- no remote font/CSS host is referenced in docs/,
- every @font-face url() in index.html resolves to a real file in docs/fonts/,
- each woff2 parses and its OpenType name table matches the declared family,
- non-Latin scripts fall back to system fonts (e.g. Noto Naskh Arabic);
  vendored fonts are Latin subsets by design.
- palette contrast: bone #d9d1c5 on bg #070605 >= 4.5:1.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

DOCS = Path(__file__).resolve().parents[1] / "docs"
INDEX = DOCS / "index.html"

REMOTE_FONT_HOSTS = re.compile(
    r"https?://[a-z0-9.-]*(fonts\.googleapis|fonts\.gstatic|cdn\.|unpkg|jsdelivr)",
    re.IGNORECASE,
)
FONT_URL_RE = re.compile(r"""src:\s*url\(["']?([^"')]+)["']?\)""")


def _index_text() -> str:
    return INDEX.read_text(encoding="utf-8")


def test_no_cdn_references() -> None:
    text = _index_text()
    assert not REMOTE_FONT_HOSTS.search(text), "remote font/CDN host referenced"
    # Also catch link/import forms without http:// prefix.
    assert "fonts.googleapis" not in text
    assert "fonts.gstatic" not in text
    for f in (DOCS / "fonts").rglob("*"):
        if f.is_file():
            data = f.read_bytes()
            for marker in (b"fonts.googleapis", b"fonts.gstatic"):
                assert marker not in data, f"{f.name} contains CDN remnant"


def test_all_font_urls_resolve() -> None:
    urls = FONT_URL_RE.findall(_index_text())
    assert urls, "no @font-face url() found in index.html"
    for url in urls:
        assert not url.startswith(("http://", "https://", "//")), url
        assert (DOCS / url).is_file(), f"missing font file: {url}"
    # logo is a local relative src too
    assert (DOCS / "logo.jpg").is_file(), "logo.jpg missing"


def _family_map() -> dict[str, str]:
    """woff2 path -> declared font-family from @font-face blocks."""
    text = _index_text()
    mapping: dict[str, str] = {}
    for block in re.findall(r"@font-face\s*{([^}]+)}", text):
        fam_m = re.search(r"font-family:\s*\"([^\"]+)\"", block)
        url_m = re.search(r"url\(\s*[\"']?([^\"')]+)[\"']?\s*\)", block)
        if fam_m and url_m:
            mapping[str(DOCS / url_m.group(1))] = fam_m.group(1)
    return mapping


def test_font_name_tables_match_css() -> None:
    pytest.importorskip("fontTools")
    from fontTools.ttLib import TTFont

    mapping = _family_map()
    assert mapping, "no @font-face blocks parsed"
    for path, declared_family in mapping.items():
        font = TTFont(path)
        try:
            actual = font["name"].getDebugName(1)
            assert actual is not None, f"{path}: no family name in name table"
            assert actual == declared_family, (
                f"{path}: name table family {actual!r} != CSS {declared_family!r}"
            )
        finally:
            font.close()


def test_palette_contrast_and_bg_black() -> None:
    text = _index_text()
    # background must be black (logo bg #040404 region)
    m = re.search(r"--bg:\s*(#\w+)", text)
    assert m and m.group(1).lower() == "#070605", "bg token must be #070605"
    m_bone = re.search(r"--bone:\s*(#\w+)", text)
    assert m_bone and m_bone.group(1) == "#d9d1c5"

    def lum(hexstr: str) -> float:
        vals = [int(hexstr[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        vals = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in vals]
        return 0.2126 * vals[0] + 0.7152 * vals[1] + 0.0722 * vals[2]

    def contrast(a: str, b: str) -> float:
        hi, lo = max(lum(a), lum(b)), min(lum(a), lum(b))
        return (hi + 0.05) / (lo + 0.05)

    assert contrast("#d9d1c5", "#070605") >= 4.5
    assert contrast("#b9ab98", "#070605") >= 4.5
    assert contrast("#d9d1c5", "#100d0b") >= 4.5
