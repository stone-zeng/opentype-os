"""Exercise raw character inspection and codepoint output in the shell."""

import pytest

from tests.debugger.test_history import replay
from tests.display.test_masters import first_row, pixel_ids, variable
from tests.display.test_paint import encoded, rows
from tests.support.terminal import A, B, screen, shape, terminal


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("ord A", "U+0041"),
        ("ord ABC", "U+0041 U+0042 U+0043"),
        ("ord  A a", "U+0020 U+0041 U+0020 U+0061"),
        ("ord $~", "U+0024 U+007E"),
        ("ord", "ERR"),
        ("ord ", "ERR"),
        ("chr", "ERR"),
        ("chr 41 U+0042 000043", "ABC"),
        ("chr   41   42  ", "AB"),
        ("chr u+0061 U+0062 6C", "abl"),
        ("chr 3B", ";"),
        ("chr 0378", "□"),
        ("chr 0 1F 7F 80 D7FF E000 1D800 10FFFF", "□" * 8),
        ("chr 41 4E2D 42 1F600 43", "A□B□C"),
    ],
)
def test_codepoint_commands(machine, command, expected):
    assert terminal(machine, f"${command};") == expected


def test_missing_glyph_occupies_one_cell_with_notdef_outline(machine):
    assert screen(machine, "$chr 41 4E2D 42;")[0] == ["$ chr 41 4E2D 42", "> A□B", "$"]
    for font in machine[:2]:
        glyf = font["glyf"]
        assert glyf["tty.ink.missingGlyph"].getCoordinates(glyf) == glyf[".notdef"].getCoordinates(
            glyf
        )


def test_ord_and_chr_ignore_custom_glyphs_and_substitutions(machine):
    program = f"$glyph A {A};salt A B;liga AB C;ord AB;chr 41 42;"
    assert terminal(machine, program) == "OK | OK | OK | U+0041 U+0042 | AB"


@pytest.mark.parametrize(
    "operand",
    [
        "",
        " ",
        "110000",
        "D800",
        "DFFF",
        "00D800",
        "0000000",
        "u+",
        "U41",
        "U+XYZ",
        "41 110000",
        "41 4G",
    ],
)
def test_chr_rejects_invalid_batches_without_partial_output(machine, operand):
    assert terminal(machine, f"$chr {operand};echo done;") == "ERR | done"


def test_clear_and_history_replay_codepoint_output(machine):
    text = "$ord AB;chr 41 3B;cls;chr 42;"
    assert screen(machine, text)[0] == ["$ chr 42", "> B", "$"]
    ends = [1] + [i + 1 for i, char in enumerate(text) if char == ";"]
    for position, end in enumerate(ends):
        assert replay(machine, text, position) == shape(machine, text[:end])


def test_mapping_is_a_canonical_filesystem_entry(machine):
    program = "$map U+002665 H;cat U+2665;ls;rm U+2665;cat U+2665;"
    assert terminal(machine, program) == "OK | H | sh bf U+2665  | OK | NOT FOUND"


def test_map_normalizes_case_and_plane_width(machine):
    program = (
        f"$glyph H {A};map   u+00e000   H  ;map 01f600 H;map 10ffff H;"
        "cat U+E000;cat U+1F600;cat U+10FFFF;chr E000 1F600 10FFFF 0FFFF;"
    )
    assert terminal(machine, program) == "OK | " * 4 + "H | H | H | " + f"[{A}]" * 3 + "□"


@pytest.mark.parametrize("entry", ["mkdir U+0041", "write U+0041", "write U+0041 xy"])
def test_chr_ignores_nonmapping_entries(machine, entry):
    assert terminal(machine, f"${entry};chr 41;") == "OK | A"


def test_map_resolves_current_glyph_and_replacement(machine):
    program = f"$map 2665 H;chr 2665;glyph H {A};chr 2665;glyph H {B};chr 2665;rm H;chr 2665;"
    assert terminal(machine, program) == f"OK | □ | OK | [{A}] | OK | [{B}] | OK | □"


def test_map_can_override_ascii_and_chr_batch_fallback(machine):
    program = f"$glyph H {A};map 0041 H;map 2665 H;chr 41 2665 42 0378;ord AB;"
    assert terminal(machine, program) == f"OK | OK | OK | [{A}][{A}]B□ | U+0041 U+0042"


def test_mapped_glyph_takes_one_cell_and_rm_restores_fallback(machine):
    program = "$glyph H 0066FFFF7E3C1800;map 2665 H;chr 41 2665 42;rm U+2665;chr 41 2665 42;"
    rows, bitmaps = screen(machine, program)
    assert rows[5] == "> A▣B"
    assert rows[9] == "> A□B"
    assert list(bitmaps) == [(5, 3)]


def test_similar_mapping_names_fit_shaping_budget(machine):
    mappings = "".join(f"map {0x2600 + i:X} H;" for i in range(10))
    program = f"$glyph H {A};{mappings}chr 2609 260A 2608;"
    assert terminal(machine, program) == "OK | " * 11 + f"[{A}]□[{A}]"


def test_map_overwrite_missing_and_invalid_target(machine):
    program = f"$glyph H {A};map 2665 H;chr 2665;map 2665 J;chr 2665;write J invalid;chr 2665;"
    assert terminal(machine, program) == f"OK | OK | [{A}] | OK | □ | OK | □"


def test_map_obeys_current_directory(machine):
    program = (
        f"$glyph H {A};map 2665 H;mkdir d;cd d;chr 2665;"
        f"glyph H {B};map 2665 H;chr 2665;cd /;chr 2665;"
    )
    assert terminal(machine, program) == f"OK | OK | OK | OK | □ | OK | OK | [{B}] | OK | [{A}]"


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (encoded((0, 224, 28), rows("123.....")), [0, 224, 28] + [256] * 61),
        (variable("132....."), [272, 272, 256] + [256] * 61),
    ],
)
def test_map_can_render_color_or_variable_glyph(machine, payload, expected):
    program = f"$write H {payload};map 2665 H;cls;chr 2665;"
    dots = [name for name, *_ in shape(machine, program) if name.startswith("tty.ink.paint.dot")]
    assert dots == [f"tty.ink.paint.dot{value}" for value in expected]


def test_mapping_captures_axis_and_bypasses_substitutions(machine):
    payload = variable("132.....")
    program = (
        f"$write H {payload};axis wght 100 900 100;map E000 H;salt H B;liga HH C;cls;"
        "chr E000;axis wght 500;chr E000 E000;axis wght 900;chr E000;"
    )
    assert pixel_ids(machine, program) == (
        first_row(272, 256) + first_row(264, 264) * 2 + first_row(256, 272)
    )


@pytest.mark.parametrize(
    "bad",
    [
        "map",
        "map 41",
        "map 41 AB",
        "map 41 /",
        "map 41 H extra",
        "map D800 H",
        "map 110000 H",
        "map 0000000 H",
        "map 4G H",
    ],
)
def test_invalid_map_preserves_existing_entry(machine, bad):
    assert terminal(machine, f"$map 41 H;{bad};cat U+0041;") == "OK | ERR | H"


def test_maximum_length_chr_command_and_supplementary_mapping(machine):
    command = "chr  U+0041 U+0041 U+0041 U+0041 U+0041"
    assert len(command) == 39
    program = f"$glyph H {A};map U+10FFFF H;{command};chr 10FFFF;"
    assert terminal(machine, program) == f"OK | OK | AAAAA | [{A}]"


def test_map_history_replays_filesystem_and_output(machine):
    text = f"$glyph H {A};map 2665 H;chr 2665;rm U+2665;chr 2665;"
    ends = [1] + [i + 1 for i, char in enumerate(text) if char == ";"]
    for position, end in enumerate(ends):
        assert replay(machine, text, position) == shape(machine, text[:end])
