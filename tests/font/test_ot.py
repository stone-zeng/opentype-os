"""Exercise generated OpenType rules with a real shaping engine."""

from io import BytesIO
from struct import pack, unpack_from

import uharfbuzz as hb
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont

from src.font.ot import Assembler
from src.font.packing import (
    LOOKUP_HEAD_LIMIT,
    ExtensionBodies,
    inspect,
    lookup_head_bytes,
    post_name_capacity,
)
from tests.support.fonts import shape_buffer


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
    with make_test_font() as font:
        assembler.install(font)
        data = BytesIO()
        font.save(data)
        buffer = shape_buffer(hb.Font(hb.Face(data.getvalue())), text)
        return [font.getGlyphName(info.codepoint) for info in buffer.glyph_infos]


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
    assert [st.ExtSubTable.Format for st in assembler.lookups[-1].SubTable] == [2, 3, 3, 2]


def test_compact_merges_scoped_multiple_actions():
    assembler = Assembler()
    first = assembler.multi({"A": ["B", "C"]}, tag=None)
    second = assembler.multi({"D": ["Z", "Z"]}, tag=None)
    assembler.add([assembler.rule("A", first), assembler.rule("D", second)])
    assert shape(assembler, "AD") == ["B", "C", "Z", "Z"]
    assert len(assembler.lookups) == 2


def test_compact_keeps_partial_multiple_mappings_local():
    assembler = Assembler()
    first = assembler.multi({"A": ["C", "C"]}, tag=None)
    second = assembler.multi({"B": ["Z"], "D": ["Z"]}, tag=None)
    assembler.add([assembler.rule(["A", "B"], first), assembler.rule("D", second)])
    assert shape(assembler, "ABD") == ["C", "C", "B", "Z"]
    assert len(assembler.lookups) == 3


def test_prune_keeps_direct_replays_and_reachable_actions():
    assembler = Assembler()
    assembler.multi({"Z": ["A"]}, tag=None)  # Unreachable.
    action = assembler.multi({"A": ["B"]}, tag=None)
    duplicate = assembler.multi({"A": ["B"]}, tag=None)
    lookup = assembler.add([assembler.rule("A", action), assembler.rule("D", duplicate)])
    assembler.replay(lookup)
    assert shape(assembler, "AD") == ["B", "D"]
    assert len(assembler.lookups) == 3
    assert assembler.features["rlig"] == [1, 2]


def test_prune_remaps_nested_chains_and_shared_replays():
    assembler = Assembler()
    assembler.single({"Z": "D"})  # Unreachable before the nested references.
    action = assembler.multi({"A": ["B", "C"]}, tag=None)
    inner = assembler.add([assembler.rule("A", action)], tag=None)
    outer = assembler.add([assembler.rule("A", inner)])
    assembler.replay(outer)
    assert shape(assembler, "A") == ["B", "C"]
    assert len(assembler.lookups) == 4
    assert assembler.features["rlig"] == [2, 3]
    assert assembler.lookups[2] is assembler.lookups[3]
    assert assembler.lookups[1].SubTable[0].ExtSubTable.SubstLookupRecord[0].LookupListIndex == 0
    assert assembler.lookups[2].SubTable[0].ExtSubTable.SubstLookupRecord[0].LookupListIndex == 1


def test_extension_bodies_share_coverage():
    assembler = Assembler()
    assembler.single({"A": "B", "D": "Z"})
    assembler.single({"A": "D", "D": "C"})
    with make_test_font() as font:
        bodies = ExtensionBodies(font)
        first, second = (lookup.SubTable[0] for lookup in assembler.lookups)
        assert bodies.add(first) == (1, 0)
        assert bodies.add(second) == (1, 1)
        bodies.flush()
        assert bodies.add(first) == (1, 0)  # Whole bodies also share across batches.

    # SingleSubst bodies have distinct outputs but the same coverage offset target.
    left, right = bodies.offsets
    assert left != right
    assert left + unpack_from(">H", bodies.data, left + 2)[0] == (
        right + unpack_from(">H", bodies.data, right + 2)[0]
    )


def test_lookup_head_omits_last_record():
    # The physically last record is not necessarily the shortest one.
    assert lookup_head_bytes(3, [8, 20, 10]) == 36
    assert lookup_head_bytes(3, [8, 20, 50]) == 36
    assert lookup_head_bytes(0, []) == 2


def test_capacity_counts_shared_records_and_name_array(tmp_path):
    font = make_test_font()
    assembler = Assembler()
    nested = assembler.single({"A": "B"})
    lookup = assembler.add([assembler.rule("A", nested)])
    assembler.replay(lookup)
    assembler.install(font)
    path = tmp_path / "font.ttf"
    font.save(path)
    font.close()

    result = inspect(path)
    assert result.glyphs == 7
    assert result.lookup_indices == 3
    assert result.lookup_records == 2
    assert result.referenced_subtables == 3
    assert result.lookup_head_bytes == 2 + 2 * 3 + 8
    assert result.reorder_space == LOOKUP_HEAD_LIMIT - result.lookup_head_bytes
    assert result.max_extension_offset > 0
    assert result.post_custom_remaining is not None
    assert result.post_custom_remaining > 0


def test_post_remaining_counts_unreferenced_names():
    # One custom name is referenced twice and one is unreferenced.
    post = pack(">I", 0x20000) + bytes(28) + pack(">3H", 2, 258, 258) + b"\x01a\x01b"
    assert post_name_capacity(post) == 65536 - 258 - 2
    assert post_name_capacity(pack(">I", 0x30000)) is None
