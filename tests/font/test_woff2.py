"""Check the web-font variants against the corresponding TrueType fonts."""

from collections.abc import Mapping
from io import BytesIO
from pathlib import Path

import pytest
from fontTools.ttLib import TTFont

from tests.support.fonts import (
    COLOR_FONT,
    MONO_FONT,
    GlyphRecord,
    HBFace,
    HBFont,
    font_data,
    glyph_run,
)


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
        assert original["head"].unitsPerEm == compressed["head"].unitsPerEm
        for name_id in (1, 2, 6):
            assert original["name"].getDebugName(name_id) == compressed["name"].getDebugName(
                name_id
            )
        for tag in ("GDEF", "GSUB", "GPOS", "fvar", "STAT", "COLR", "CPAL"):
            if tag in original:
                assert original.reader[tag] == compressed.reader[tag]

        # WOFF2 can transform outlines, so compare variation data rather than bytes.
        for name in (
            "radar.cursor0",
            "radar.signal0",
            "video.pixel.ui.mint",
            "video.vector.ui.mint",
        ):
            expected = original["gvar"].variations[name]
            actual = compressed["gvar"].variations[name]
            assert expected
            assert [(v.axes, v.coordinates) for v in actual] == [
                (v.axes, v.coordinates) for v in expected
            ]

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
        ):
            assert shape(decoded_font, text, variations) == shape(expected_font, text, variations)

        gid = original.getGlyphID("radar.cursor0")
        for variations in ({"CURX": 0, "CURY": 0}, {"CURX": 255, "CURY": 255}):
            expected_font.set_variations(variations)
            decoded_font.set_variations(variations)
            assert decoded_font.get_glyph_extents(gid) == expected_font.get_glyph_extents(gid)
