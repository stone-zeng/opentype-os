"""Keep the monochrome and color font variants behaviorally equivalent."""

from collections.abc import Iterator
from pathlib import Path

import pytest
import uharfbuzz as hb
from fontTools.ttLib import TTFont

BUILD = Path(__file__).resolve().parent.parent / "build"
MONO_FONT = BUILD / "opentype-os.ttf"
COLOR_FONT = BUILD / "opentype-os-colr.ttf"


@pytest.fixture(scope="module")
def fonts() -> Iterator[tuple[TTFont, TTFont]]:
    with TTFont(MONO_FONT) as mono, TTFont(COLOR_FONT) as color:
        yield mono, color


def test_font_tables_and_metrics(fonts: tuple[TTFont, TTFont]) -> None:
    mono, color = fonts
    assert "COLR" not in mono and "CPAL" not in mono
    assert "COLR" in color and "CPAL" in color
    assert mono.getGlyphOrder() == color.getGlyphOrder()
    assert mono.getBestCmap() == color.getBestCmap()
    assert mono["hmtx"].metrics == color["hmtx"].metrics


def shape(path: Path, font: TTFont, text: str) -> list[tuple[str, int, int, int, int, int]]:
    hb_font = hb.Font(hb.Face(path.read_bytes()))  # type: ignore
    buffer = hb.Buffer()  # type: ignore
    buffer.add_str(text)
    buffer.guess_segment_properties()
    hb.shape(hb_font, buffer)  # type: ignore
    return [
        (
            font.getGlyphName(info.codepoint),
            info.cluster,
            position.x_advance,
            position.y_advance,
            position.x_offset,
            position.y_offset,
        )
        for info, position in zip(buffer.glyph_infos, buffer.glyph_positions, strict=True)
    ]


@pytest.mark.parametrize(
    "text",
    [
        "ordinary text;",
        "~echo hello;",
        "~add 12 34;sub 3 8;mul 7 9;",
        "~write f hi;cat f;",
        "~echo hello",
        "~add 3 2;echo hello",
        "  ~  add 3 2 ;  sub 8 5 ;",
        "~ write f hi  there  ; cat f ;",
        '~write e [^YG"u$H;run e;mul 13 12;',
    ],
)
def test_font_variants_shape_identically(text: str, fonts: tuple[TTFont, TTFont]) -> None:
    mono, color = fonts
    mono_glyphs = shape(MONO_FONT, mono, text)
    color_glyphs = shape(COLOR_FONT, color, text)
    assert mono_glyphs == color_glyphs
    for name in {name for name, _, advance, _, _, _ in mono_glyphs if advance}:
        assert mono["glyf"][name].getCoordinates(mono["glyf"]) == color["glyf"][
            name
        ].getCoordinates(color["glyf"])
