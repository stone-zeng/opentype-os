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


@pytest.mark.parametrize("source", [MONO_FONT, COLOR_FONT], ids=["monochrome", "color"])
def test_woff2_matches_ttf(source: Path):
    web_font = source.with_suffix(".woff2")
    with web_font.open("rb") as file:
        assert file.read(4) == b"wOF2"

    with TTFont(source) as original, TTFont(web_font) as compressed:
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
        for tag in ("GDEF", "GSUB", "GPOS", "fvar", "STAT", "COLR", "CPAL"):
            if tag in original:
                assert original.reader[tag] == compressed.reader[tag]

        # WOFF2 can transform outlines, so compare variation data rather than bytes.
        for name in (
            "radar.cursor0",
            "radar.signal0",
            "bow.trail90_220.1",
            "bow.trail240_10.2",
            "video.pixel.ui.mint",
            "video.vector.ui.mint",
            "web.dino",
            "web.cactus",
            "web.cloud",
            "web.ground",
        ):
            expected = original["gvar"].variations[name]
            assert expected
            assert all(
                -1 <= start <= peak <= end <= 1
                for variation in expected
                for start, peak, end in variation.axes.values()
            )
            assert compressed["gvar"].variations[name] == expected

        # HarfBuzz in this environment does not decode WOFF2 itself. Convert it
        # back to SFNT before comparing the shaped glyphs and variable outlines.
        compressed.flavor = None
        output = BytesIO()
        compressed.save(output)
        decoded = output.getvalue()
        expected_data = font_data(source)
        expected_font = HBFont(HBFace(expected_data))
        decoded_font = HBFont(HBFace(decoded))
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
