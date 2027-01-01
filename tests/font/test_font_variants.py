"""Keep the monochrome and color font variants behaviorally equivalent."""

import pytest
from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

from tests.support.fonts import BUILD, Machine, color_layers, glyph_run

SOURCE_FONT = BUILD.parent / "assets" / "fonts" / "GeistMono-Regular.ttf"
BOLD_FONT = BUILD.parent / "assets" / "fonts" / "GeistMono-Bold.ttf"


def outline(font: TTFont, name: str) -> tuple[object, ...]:
    glyphs = font.getGlyphSet()
    pen = DecomposingRecordingPen(glyphs)
    glyphs[name].draw(pen)
    return tuple(pen.value)


def test_font_tables_and_metrics(fonts: tuple[TTFont, TTFont]):
    mono, color = fonts
    assert "COLR" not in mono and "CPAL" not in mono
    assert "COLR" in color and "CPAL" in color
    assert mono.getGlyphOrder() == color.getGlyphOrder()
    assert mono.getBestCmap() == color.getBestCmap()
    # Byte-identical shaping, metric, outline, and variation tables guarantee
    # monochrome and color runs match without double-shaping in every test.
    assert mono.reader is not None and color.reader is not None
    for tag in (
        "cmap",
        "hmtx",
        "GDEF",
        "GSUB",
        "GPOS",
        "fvar",
        "STAT",
        "glyf",
        "loca",
        "gvar",
        "post",
    ):
        assert mono.reader[tag] == color.reader[tag], tag


def test_variation_axes(fonts: tuple[TTFont, TTFont]):
    expected = [
        ("HIST", 33, 33),
        ("STEP", 65, 65),
        ("CURX", 128, 255),
        ("CURY", 128, 255),
        ("TIME", 0, 1000),
    ]
    for font in fonts:
        axes = font["fvar"].axes
        records = font["STAT"].table.DesignAxisRecord.Axis
        for axis, record, (tag, default, limit) in zip(axes, records, expected, strict=True):
            assert axis.axisTag == record.AxisTag == tag
            assert (axis.minValue, axis.defaultValue, axis.maxValue) == (0, default, limit)
            assert font["name"].getDebugName(axis.axisNameID)
            assert font["name"].getDebugName(record.AxisNameID)


def test_visible_ascii_mono_outlines(fonts: tuple[TTFont, TTFont]):
    """Check every printable ASCII outline, including composite source glyphs."""
    with TTFont(SOURCE_FONT) as source:
        assert source["head"].unitsPerEm == 1000  # type: ignore
        cmap = source.getBestCmap()
        assert cmap is not None

        for codepoint in range(32, 127):
            source_name = cmap[codepoint]
            expected = outline(source, source_name)
            assert source["hmtx"][source_name][0] == 600
            names = [f"literal{codepoint}"]
            if codepoint == ord("$"):
                names.append("prompt")
            if codepoint == ord(";"):
                names.extend(["literal0", "input_separator"])
            for font in fonts:
                for name in names:
                    assert font["hmtx"][name][0] == 600
                    assert outline(font, name) == expected, chr(codepoint)


def test_cmd_glyphs_use_geist_mono_bold(fonts: tuple[TTFont, TTFont]):
    mono, color = fonts
    command_names = [name for name in mono.getGlyphOrder() if name.startswith("command_")]
    assert command_names
    with TTFont(BOLD_FONT) as bold, TTFont(SOURCE_FONT) as regular:
        bold_cmap, regular_cmap = bold.getBestCmap(), regular.getBestCmap()
        assert bold_cmap is not None and regular_cmap is not None
        assert bold["head"].unitsPerEm == 1000  # type: ignore
        for name in command_names:
            codepoint = int(name.removeprefix("command_"))
            bold_name = bold_cmap[codepoint]
            expected = outline(bold, bold_name)
            assert bold["hmtx"][bold_name][0] == 600
            assert expected != outline(regular, regular_cmap[codepoint])
            for font in fonts:
                assert font["hmtx"][name][0] == 600
                assert outline(font, name) == expected, chr(codepoint)
            layers = color_layers(color)[name]
            assert len(layers) == 1 and layers[0].name == name and layers[0].colorID == 1


@pytest.mark.parametrize(
    "prefix", ["text_", "filename_", "write_filename_", "number_", "calc_number_"]
)
def test_noncommand_glyphs_remain_regular(prefix: str, fonts: tuple[TTFont, TTFont]):
    names = [name for name in fonts[0].getGlyphOrder() if name.startswith(prefix)]
    assert names
    with TTFont(SOURCE_FONT) as source:
        cmap = source.getBestCmap()
        assert cmap is not None
        for name in names:
            codepoint = int(name.removeprefix(prefix))
            expected = outline(source, cmap[codepoint])
            for font in fonts:
                assert font["hmtx"][name][0] == 600
                assert outline(font, name) == expected, chr(codepoint)


@pytest.mark.parametrize(
    ("name", "text"),
    [("separator", " | "), ("value0", "00"), ("full", "[OUTPUT LIMIT] ")],
)
def test_multicharacter_glyph_composition(name: str, text: str, fonts: tuple[TTFont, TTFont]):
    with TTFont(SOURCE_FONT) as source:
        cmap = source.getBestCmap()
        assert cmap is not None
        glyphs = source.getGlyphSet()
        pen = DecomposingRecordingPen(glyphs)
        for index, char in enumerate(text):
            offset = TransformPen(pen, (1, 0, 0, 1, 600 * index, 0))
            glyphs[cmap[ord(char)]].draw(offset)
        for font in fonts:
            assert font["hmtx"][name][0] == 600 * len(text)
            assert outline(font, name) == tuple(pen.value)


@pytest.mark.parametrize(
    "text",
    [
        "ordinary text;",
        "$echo hello;",
        "$calc 12 + 34;calc 3 - 8;calc 7 * 9;",
        "$write f hi;cat f;",
        "$echo hello",
        "$calc 3 + 2;echo hello",
        "  $  calc 3 + 2 ;  calc 8 - 5 ;",
        "$ write f hi  there  ; cat f ;",
        '$write e [^YG"u$H;run e;calc 13 * 12;',
    ],
)
def test_font_variants_shape_identically(text: str, machine: Machine):
    mono, color, mono_font, color_font = machine
    run = glyph_run(mono_font, text)
    assert run == glyph_run(color_font, text)
    for gid in {gid for gid, _, advance, *_ in run if advance}:
        name = mono.getGlyphName(gid)
        assert name == color.getGlyphName(gid)
        mono_glyf, color_glyf = mono["glyf"], color["glyf"]
        assert mono_glyf[name].getCoordinates(mono_glyf) == color_glyf[name].getCoordinates(
            color_glyf
        )
