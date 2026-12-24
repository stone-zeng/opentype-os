"""Exercise raw character inspection and codepoint output in the shell."""

import pytest

from tests.debugger.test_history import replay
from tests.support.terminal import A, screen, shape, terminal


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
