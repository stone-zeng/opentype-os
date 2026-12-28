"""Exercise generated OpenType rules with a real shaping engine."""

from io import BytesIO
from pathlib import Path
from struct import pack, unpack_from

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
from tests.support.fonts import HBFace, HBFont, shape_buffer


def make_test_font() -> TTFont:
    """Build a small independent font for testing substitution rules."""
    chars = " ABCDZ"
    names = {c: "space" if c == " " else c for c in chars}
    glyphs = dict.fromkeys([".notdef", *names.values()], TTGlyphPen(None).glyph())
    font = FontBuilder(1000, isTTF=True)
    font.setupGlyphOrder(list(glyphs))
    font.setupCharacterMap({ord(c): names[c] for c in chars})
    font.setupGlyf(glyphs)
    font.setupHorizontalMetrics(dict.fromkeys(glyphs, (600, 0)))
    font.setupHorizontalHeader(ascent=800, descent=-200)
    font.setupNameTable({"familyName": "Test", "styleName": "Regular"})
    font.setupOS2()
    font.setupPost()
    font.setupMaxp()
    return font.font


def shape(assembler: Assembler, text: str) -> list[str]:
    with make_test_font() as font:
        assembler.install(font)
        data = BytesIO()
        font.save(data)
        buffer = shape_buffer(HBFont(HBFace(data.getvalue())), text)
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


def test_compact_keeps_mappings_local():
    assembler = Assembler()
    first = assembler.single({"A": "B", "C": "D"})
    second = assembler.single({"B": "Z", "D": "Z"})
    assembler.add([assembler.rule(["A", "B", "C"], first), assembler.rule("D", second)])
    assert shape(assembler, "ABCD") == ["B", "B", "D", "Z"]


def test_compact_partial_actions_preserve_misses():
    assembler = Assembler()
    first = assembler.single({"A": "Z"})
    second = assembler.single({"C": "A"})
    conflict = assembler.single({"D": "Z"})
    assembler.add(
        [
            assembler.rule(["A", "B"], first),
            assembler.rule(["C", "D"], second),
        ]
    )
    assembler.add([assembler.rule("D", conflict, ahead=["Z"])])
    assert shape(assembler, "ABCD DZ") == ["Z", "B", "A", "D", "space", "Z", "Z"]
    # The first two actions share a bin. Its second caller must still miss D.
    assert len(assembler.lookups) == 4


def test_compact_keeps_action_scope():
    assembler = Assembler()
    assembler.replay(assembler.single({"A": "B"}))
    conditional = assembler.single({"D": "Z"})
    assembler.add([assembler.rule("D", conditional, ahead=["B"])])
    assert shape(assembler, "ADD BDB") == ["B", "D", "D", "space", "B", "Z", "B"]


def test_class_packing_fallback_order():
    assembler = Assembler()
    first = assembler.single(dict.fromkeys("ABCD", "Z"))
    fallback = assembler.single(dict.fromkeys("ABCD", "A"))
    rules = [assembler.rule(c, first, ahead=["Z"]) for c in "ABCD"]
    rules.append(assembler.rule(list("ABCD"), fallback))
    rules.extend(assembler.rule(c, first) for c in "ABC")
    assembler.add(rules)
    assert shape(assembler, "AZ B") == ["Z", "Z", "space", "A"]
    assert [st.ExtSubTable.Format for st in assembler.lookups[-1].SubTable] == [2, 3, 3, 2]


def test_compact_merges_actions():
    assembler = Assembler()
    first = assembler.multi({"A": ["B", "C"]}, tag=None)
    second = assembler.multi({"D": ["Z", "Z"]}, tag=None)
    assembler.add([assembler.rule("A", first), assembler.rule("D", second)])
    assert shape(assembler, "AD") == ["B", "C", "Z", "Z"]
    assert len(assembler.lookups) == 2


def test_compact_multi_mapping_local():
    assembler = Assembler()
    first = assembler.multi({"A": ["C", "C"]}, tag=None)
    second = assembler.multi({"B": ["Z"], "D": ["Z"]}, tag=None)
    assembler.add([assembler.rule(["A", "B"], first), assembler.rule("D", second)])
    assert shape(assembler, "ABD") == ["C", "C", "B", "Z"]
    assert len(assembler.lookups) == 3


def test_prune_keeps_reach_actions():
    assembler = Assembler()
    assembler.multi({"Z": ["A"]}, tag=None)  # Unreachable.
    action = assembler.multi({"A": ["B"]}, tag=None)
    duplicate = assembler.multi({"A": ["B"]}, tag=None)
    lookup = assembler.add([assembler.rule("A", action), assembler.rule("D", duplicate)])
    assembler.replay(lookup)
    assert shape(assembler, "AD") == ["B", "D"]
    assert len(assembler.lookups) == 3
    assert assembler.features["rlig"] == [1, 2]


def test_prune_remaps_shared_replays():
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


def test_shared_extension_header_and_record_order():
    assembler = Assembler()
    action = assembler.single({"B": "Z"})
    rule = assembler.rule("B", action, ahead=["A"])
    assembler.add([rule], visible=["A", "B"])
    assembler.add([rule])
    with make_test_font() as font:
        assembler.install(font)
        data = font.getTableData("GSUB")
    base = unpack_from(">H", data, 8)[0]
    _, filtered, plain = unpack_from(">3H", data, base + 2)
    assert plain < filtered  # Extra MarkFilteringSet puts the larger record last.
    headers = [p + unpack_from(">H", data, base + p + 6)[0] for p in (filtered, plain)]
    assert headers[0] == headers[1] >= filtered + 10
    assert unpack_from(">HH", data, base + headers[0]) == (1, 6)


def test_cap_counts_records_name_array(tmp_path: Path):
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


def test_post_remaining_names():
    # One custom name is referenced twice and one is unreferenced.
    post = pack(">I", 0x20000) + bytes(28) + pack(">3H", 2, 258, 258) + b"\x01a\x01b"
    assert post_name_capacity(post) == 65536 - 258 - 2
    assert post_name_capacity(pack(">I", 0x30000)) is None


def test_compact_right_1to1_context():
    assembler = Assembler()
    multi_expand = assembler.multi({"B": ["C", "D"]}, tag=None)
    single_a = assembler.single({"A": "Z"}, tag=None)
    single_b = assembler.single({"D": "C"}, tag=None)
    local_a = assembler.single({"A": "A"}, tag=None)
    local_z = assembler.single({"Z": "Z"}, tag=None)
    local = assembler.add(
        [assembler.rule("A", local_a), assembler.rule("Z", local_z)],
        tag=None,
    )
    first = assembler.chain(["A", "B"], [(1, multi_expand), (0, single_a)])
    second = assembler.chain(["A", "D"], [(0, local), (1, single_b)])
    assembler.add([first, second])
    assert shape(assembler, "AB AD") == ["Z", "C", "D", "space", "A", "C"]
    # single_a ({"A": "Z"}) conflicts with local_a ({"A": "A"}), while single_b ({"D": "C"})
    # and local_z ({"Z": "Z"}) compact into those two SingleSubst bins.
    assert (
        sum(
            type(st.ExtSubTable).__name__ == "SingleSubst"
            for lookup in assembler.lookups
            for st in lookup.SubTable
        )
        == 2
    )


def test_compact_sequential_image():
    assembler = Assembler()
    a_to_b = assembler.single({"A": "B"}, tag=None)
    b_to_z = assembler.single({"B": "Z"}, tag=None)
    c_to_d = assembler.single({"C": "D"}, tag=None)
    assembler.add([assembler.chain(["A"], [(0, a_to_b), (0, b_to_z)])])
    assembler.add([assembler.rule("C", c_to_d)])
    assert shape(assembler, "AC") == ["Z", "D"]
    assert (
        sum(
            type(st.ExtSubTable).__name__ == "SingleSubst"
            for lookup in assembler.lookups
            for st in lookup.SubTable
        )
        == 1
    )


def test_compact_first_agreeing_keys():
    assembler = Assembler()
    first = assembler.single({"A": "B"}, tag=None)
    second = assembler.single({"A": "C", "D": "Z"}, tag=None)
    third = assembler.single({"D": "B"}, tag=None)
    agreeing = assembler.single({"A": "B", "C": "Z"}, tag=None)
    assembler.add([assembler.rule("A", second, ahead=["Z"]), assembler.rule("A", first)])
    assembler.add([assembler.rule("D", third), assembler.rule(["A", "C"], agreeing)])
    assert shape(assembler, "AZ AD C") == ["Z", "Z", "space", "B", "B", "space", "Z"]
    assert (
        sum(
            1
            for lookup in assembler.lookups
            if any(type(st.ExtSubTable).__name__ == "SingleSubst" for st in lookup.SubTable)
        )
        == 2
    )


def test_prune_deduplicates_fixed_point():
    assembler = Assembler()
    first = assembler.single({"A": "B", "C": "D"}, tag=None)
    duplicate = assembler.single({"C": "D", "A": "B"}, tag=None)
    inner_a = assembler.add([assembler.rule("A", first)], tag=None)
    inner_b = assembler.add([assembler.rule("A", duplicate)], tag=None)
    chain_a = assembler.add([assembler.rule("A", inner_a)], tag=None)
    chain_b = assembler.add([assembler.rule("A", inner_b)], tag=None)
    assembler.add([assembler.rule("A", chain_a), assembler.rule("A", chain_b)])
    assert shape(assembler, "A") == ["B"]
    assert (
        sum(
            type(st.ExtSubTable).__name__ == "SingleSubst"
            for lookup in assembler.lookups
            for st in lookup.SubTable
        )
        == 1
    )
    # Two pairs of duplicate nested chains collapse to one each, plus the outer lookup.
    assert (
        sum(
            1
            for lookup in assembler.lookups
            if any(type(st.ExtSubTable).__name__ == "ChainContextSubst" for st in lookup.SubTable)
        )
        == 3
    )
