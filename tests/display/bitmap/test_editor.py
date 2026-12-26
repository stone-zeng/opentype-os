"""Edit bitmap drafts and mix saved glyphs with Geist Mono in both fonts."""

import pytest

from tests.support import framebuffer as fb
from tests.support.fonts import Machine
from tests.support.terminal import A, terminal


def test_design_all_eight_rows(machine: Machine):
    rows = [
        "#......#",
        "##......",
        "..#..#..",
        "...##...",
        "#.#..#.#",
        ".....##.",
        ".#..####",
        ".......#",
    ]
    edits = "".join(f"row {i} {row};" for i, row in enumerate(rows, 1))
    program = f"$new X;{edits}save;type X;"
    assert terminal(machine, program) == "OK | " * 10 + f"[{fb.BITMAP.hex().upper()}]"


def test_pixel_coordinates_and_clear(machine: Machine):
    program = "$new X;set 1 1;set 8 8;set 5 2;clear 1 1;dump;"
    assert terminal(machine, program) == "OK | " * 5 + "0008000000000001"


def test_type_reads_version_until_save(machine: Machine):
    program = f"$glyph A {A};edit A;row 5 ........;type A;save;type A;"
    assert terminal(machine, program) == f"OK | OK | OK | [{A}] | OK | [183C666600666600]"


def test_save_copy_preserves_original(machine: Machine):
    program = f"$glyph A {A};edit A;set 8 8;save B;dump A;dump B;"
    assert terminal(machine, program) == f"OK | OK | OK | OK | {A} | 183C66667E666601"


def test_save_multiple_copies(machine: Machine):
    program = "$new A;set 1 1;save;save B;save C;type ABC;"
    assert terminal(machine, program) == "OK | " * 5 + "[8000000000000000]" * 3
    program = "$new A;save;save B;save C;save D;type ABCD;"
    assert terminal(machine, program) == "OK | " * 5 + "[0000000000000000]" * 4


def test_child_has_its_own_draft(machine: Machine):
    program = r'$new A;set 1 1;write p "X\nH;run p;dump;'
    assert terminal(machine, program) == "OK | OK | OK | 8000000000000000"


def test_escape_use_original_char(machine: Machine):
    program = r"$new A;row 1 ########;save;type A\A A!;"
    bitmap = "[FF00000000000000]"
    assert terminal(machine, program) == f"OK | OK | OK | {bitmap}A {bitmap}!"


@pytest.mark.parametrize(
    ("edit", "expected"),
    [
        ("flip x", "81032418A560F280"),
        ("flip y", "014F06A51824C081"),
        ("shift 1 -1", "60120C5203270000"),
        ("shift -1 1", "00028048304A0C9E"),
    ],
)
def test_transform_clips_to_the_cell(machine: Machine, edit: str, expected: str):
    program = f"$glyph X {fb.BITMAP.hex()};edit X;{edit};dump;"
    assert terminal(machine, program) == f"OK | OK | OK | {expected}"


@pytest.mark.parametrize(
    "bad",
    [
        "row 0 ........",
        "row 9 ........",
        "row 1 #######",
        "row 1 #########",
        "row 1 .......x",
        "set 9 1",
        "clear 1 0",
        "flip z",
        "shift 1 -8",
        "set 257 4",
    ],
)
def test_failed_edit_preserves_draft(machine: Machine, bad: str):
    program = f"$new A;set 1 1;{bad};dump;"
    assert terminal(machine, program) == "OK | OK | ERR | 8000000000000000"


@pytest.mark.parametrize("suffix", ["", "show;"])
def test_show_unsaved_draft(machine: Machine, suffix: str):
    def preview(x: int, y: int) -> int:
        return 255 if x >= 224 and y < 32 else 0

    text, *_ = fb.run(machine, "$new X;set 8 1;" + suffix, expected_frame=preview)
    assert text == ("OK | OK | OK" if suffix else "OK | OK")
