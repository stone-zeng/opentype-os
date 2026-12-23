"""Exercise generated OpenType rules with a real shaping engine."""

from io import BytesIO
from pathlib import Path

import uharfbuzz as hb
from fontTools.ttLib import TTFont

from ot import Assembler

FONT = Path(__file__).resolve().parent.parent / "build" / "opentype-os.ttf"


def shape(assembler, text):
    font = TTFont(FONT)
    assembler.install(font)
    data = BytesIO()
    font.save(data)
    hb_font = hb.Font(hb.Face(data.getvalue()))  # type: ignore
    buffer = hb.Buffer()  # type: ignore
    buffer.add_str(text)
    buffer.guess_segment_properties()
    hb.shape(hb_font, buffer)  # type: ignore
    glyphs = [font.getGlyphName(info.codepoint) for info in buffer.glyph_infos]
    font.close()
    return glyphs


def test_single_substitution():
    assembler = Assembler()
    assembler.single({"A": "B"}, tag="rlig")
    assert shape(assembler, "AB") == ["B", "B"]


def test_multiple_substitution():
    assembler = Assembler()
    assembler.multi({"A": ["B", "C"]})
    assert shape(assembler, "AD") == ["B", "C", "D"]


def test_context_and_mark_filter():
    assembler = Assembler()
    assembler.marks.add("C")
    action = assembler.single({"A": "Z"})
    rule = assembler.chain([["A"]], [(0, action)], ahead=[["B"]])
    assembler.add([rule], visible={"A", "B", "Z"})
    assert shape(assembler, "ACB ADB") == ["Z", "C", "B", "space", "A", "D", "B"]
