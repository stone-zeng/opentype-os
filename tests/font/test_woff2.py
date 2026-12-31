"""Check the web-font variants against the corresponding TrueType fonts."""

from collections.abc import Mapping
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import pytest
from fontTools.ttLib import TTFont, woff2

from src.build import compress_woff2
from tests.font.test_ot import make_test_font
from tests.support.fonts import (
    COLOR_FONT,
    MONO_FONT,
    GlyphRecord,
    HBFace,
    HBFont,
    font_data,
    glyph_run,
)


@pytest.mark.parametrize("quality", [0, 6, 11])
def test_woff2_quality(tmp_path: Path, quality: int):
    source = tmp_path / "font.ttf"
    with make_test_font() as font:
        font.save(source)
    original = source.read_bytes()

    with patch.object(woff2.brotli, "compress", wraps=woff2.brotli.compress) as encoder:
        compress_woff2(source, quality=quality)
        assert encoder.call_args.kwargs["quality"] == quality
        assert woff2.brotli.compress is encoder

    assert source.read_bytes() == original
    with TTFont(source.with_suffix(".woff2")) as compressed:
        assert compressed.flavor == "woff2"


def shape(font: HBFont, text: str, variations: Mapping[str, float]) -> list[GlyphRecord]:
    font.set_variations(variations)
    return glyph_run(font, text)


@pytest.mark.parametrize(
    "index,source", [(0, MONO_FONT), (1, COLOR_FONT)], ids=["monochrome", "color"]
)
def test_woff2_matches_ttf(index: int, source: Path, fonts: tuple[TTFont, TTFont]):
    web_font = source.with_suffix(".woff2")
    with web_font.open("rb") as file:
        assert file.read(4) == b"wOF2"

    original = fonts[index]
    with TTFont(web_font, lazy=True) as compressed:
        assert compressed.flavor == "woff2"
        assert set(original.keys()) == set(compressed.keys())
        assert original.getGlyphOrder() == compressed.getGlyphOrder()
        assert original.getBestCmap() == compressed.getBestCmap()
        assert original["hmtx"].metrics == compressed["hmtx"].metrics
        assert original["head"].unitsPerEm == compressed["head"].unitsPerEm  # type: ignore
        for name_id in (1, 2, 6):
            assert original["name"].getDebugName(name_id) == compressed["name"].getDebugName(
                name_id
            )
        assert original.reader is not None and compressed.reader is not None
        for tag in ("GDEF", "GSUB", "GPOS", "fvar", "STAT", "gvar", "cmap", "COLR", "CPAL"):
            if tag in original:
                assert original.reader[tag] == compressed.reader[tag], tag


def test_woff2_sfnt_roundtrip(fonts: tuple[TTFont, TTFont]):
    """Decompress WOFF2 back to SFNT and check HarfBuzz shaping and outline extents."""
    # Both WOFF2 variants carry byte-identical transformed glyf streams, so one
    # full SFNT decompression on the color superset covers both variants.
    with (
        TTFont(MONO_FONT.with_suffix(".woff2"), lazy=True) as mono_w2,
        TTFont(COLOR_FONT.with_suffix(".woff2"), lazy=True) as color_w2,
    ):
        assert mono_w2.reader is not None and color_w2.reader is not None
        ga, gb = mono_w2.reader.tables["glyf"], color_w2.reader.tables["glyf"]
        assert ga.length == gb.length
        mono_w2.reader.file.seek(ga.offset)
        color_w2.reader.file.seek(gb.offset)
        assert mono_w2.reader.file.read(ga.length) == color_w2.reader.file.read(gb.length)

    original = fonts[0]
    output = BytesIO()
    woff2.decompress(COLOR_FONT.with_suffix(".woff2"), output)
    expected_font = HBFont(HBFace(font_data(COLOR_FONT)))
    decoded_font = HBFont(HBFace(output.getvalue()))
    for text, variations in (
        ("$echo hello;echo world;", {}),
        ("$echo hello;echo world;", {"HIST": 1}),
        ("$llm hello;", {}),
        ("$llm Q;echo yo;llm x;", {"HIST": 1}),
        ("$game radar 42;", {"CURX": 0, "CURY": 255}),
        ("$game bow 53279;", {"CURX": 112, "CURY": 146}),
        ("$play pixel;", {"TIME": 250}),
        ("$play vector;", {"TIME": 1000}),
        ("$chrome google.com;chrome http://github.com;chrome nope.xyz;", {"HIST": 2}),
        ("$chrome nope.xyz;", {"CURY": 255, "TIME": 750}),
        ("$chrome <h1>Hello</h1><button>A&amp;B</button>;", {}),
        ("$write p <h1>Hi</h1>;chrome file://p;", {}),
    ):
        assert shape(decoded_font, text, variations) == shape(expected_font, text, variations)

    gid = original.getGlyphID("radar.cursor0")
    for variations in ({"CURX": 0, "CURY": 0}, {"CURX": 255, "CURY": 255}):
        expected_font.set_variations(variations)
        decoded_font.set_variations(variations)
        assert decoded_font.get_glyph_extents(gid) == expected_font.get_glyph_extents(gid)
