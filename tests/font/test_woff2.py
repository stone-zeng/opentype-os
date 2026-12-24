"""Check the web-font variants against the corresponding TrueType fonts."""

from io import BytesIO

import pytest
import uharfbuzz as hb
from fontTools.ttLib import TTFont

from tests.support.fonts import COLOR_FONT, MONO_FONT


def shape(data: bytes, text: str, variations: dict[str, float]) -> list[tuple]:
    font = hb.Font(hb.Face(data))
    font.set_variations(variations)
    buffer = hb.Buffer()
    buffer.add_str(text)
    buffer.guess_segment_properties()
    hb.shape(font, buffer)
    return [
        (info.codepoint, info.cluster, pos.x_advance, pos.y_advance, pos.x_offset, pos.y_offset)
        for info, pos in zip(buffer.glyph_infos, buffer.glyph_positions, strict=True)
    ]


@pytest.mark.parametrize("source", [MONO_FONT, COLOR_FONT], ids=["monochrome", "color"])
def test_woff2_matches_ttf(source) -> None:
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
            "video.pixel.ui.white",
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
        expected_data = source.read_bytes()
        for text, variations in (
            ("$echo hello;echo world;", {}),
            ("$echo hello;echo world;", {"HIST": 1}),
            ("$game;", {"CURX": 0, "CURY": 255}),
            ("$play pixel;", {"TIME": 250}),
            ("$play vector;", {"TIME": 1000}),
        ):
            assert shape(decoded, text, variations) == shape(expected_data, text, variations)

        gid = original.getGlyphID("radar.cursor0")
        for variations in ({"CURX": 0, "CURY": 0}, {"CURX": 255, "CURY": 255}):
            expected_font = hb.Font(hb.Face(expected_data))
            decoded_font = hb.Font(hb.Face(decoded))
            expected_font.set_variations(variations)
            decoded_font.set_variations(variations)
            assert decoded_font.get_glyph_extents(gid) == expected_font.get_glyph_extents(gid)
