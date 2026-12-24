"""Exercise generated OpenType rules with a real shaping engine."""

from io import BytesIO

import uharfbuzz as hb
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont

from src.font.ot import Assembler


def make_test_font() -> TTFont:
    """Build a small independent font for testing substitution rules."""
    chars = " ABCDZ"
    names = {c: "space" if c == " " else c for c in chars}
    glyphs = {name: TTGlyphPen(None).glyph() for name in [".notdef", *names.values()]}
    font = FontBuilder(1000, isTTF=True)
    font.setupGlyphOrder(list(glyphs))
    font.setupCharacterMap({ord(c): names[c] for c in chars})
    font.setupGlyf(glyphs)
    font.setupHorizontalMetrics({name: (600, 0) for name in glyphs})
    font.setupHorizontalHeader(ascent=800, descent=-200)
    font.setupNameTable({"familyName": "Test", "styleName": "Regular"})
    font.setupOS2()
    font.setupPost()
    font.setupMaxp()
    return font.font


def shape(assembler, text):
    font = make_test_font()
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


def test_compact_keeps_partial_mappings_local():
    assembler = Assembler()
    first = assembler.single({"A": "B", "C": "D"})
    second = assembler.single({"B": "Z", "D": "Z"})
    assembler.add([assembler.rule(["A", "B", "C"], first), assembler.rule("D", second)])
    assert shape(assembler, "ABCD") == ["B", "B", "D", "Z"]


def test_compact_preserves_replayed_action_scope():
    assembler = Assembler()
    assembler.replay(assembler.single({"A": "B"}))
    conditional = assembler.single({"D": "Z"})
    assembler.add([assembler.rule("D", conditional, ahead=["B"])])
    assert shape(assembler, "ADD BDB") == ["B", "D", "D", "space", "B", "Z", "B"]


def test_class_packing_preserves_fallback_order():
    assembler = Assembler()
    first = assembler.single(dict.fromkeys("ABCD", "Z"))
    fallback = assembler.single(dict.fromkeys("ABCD", "A"))
    rules = [assembler.rule(c, first, ahead=["Z"]) for c in "ABCD"]
    rules.append(assembler.rule(list("ABCD"), fallback))
    rules.extend(assembler.rule(c, first) for c in "ABC")
    assembler.add(rules)
    assert shape(assembler, "AZ B") == ["Z", "Z", "space", "A"]
    assert [st.ExtSubTable.Format for st in assembler.lookups[-1].SubTable] == [2, 3, 3, 3, 3]
