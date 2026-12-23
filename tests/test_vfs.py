"""Shape complete shell sessions against the two compiled fonts."""

from string import ascii_letters

import pytest
import test_framebuffer as fb
from test_type import A, B, terminal

from src.isa import BANKS, POOL

machine = fb.machine
NAMES = ascii_letters[: BANKS - 1]
GLYPHS = ascii_letters[: POOL // 16]
FULL_POOL = "~" + "".join(f"glyph {name} {A};" for name in GLYPHS)


@pytest.mark.parametrize("command", ["write {}", "write {} x", "mkdir {}"])
def test_list_full_directory(machine, command):
    program = "~" + "".join(command.format(n) + ";" for n in NAMES)
    suffix = "/ " if command.startswith("mkdir") else " "
    listing = "sh " + "".join(n + suffix for n in NAMES)
    assert terminal(machine, program + "ls;") == "OK | " * len(NAMES) + listing
    assert terminal(machine, program + "write Z;") == "OK | " * len(NAMES) + "FULL"


def test_reuse_directory_entry(machine):
    program = "~" + "".join(f"write {n} x;" for n in NAMES)
    program += f"rm a;write Z y;cat {NAMES[-1]};cat Z;"
    assert terminal(machine, program) == "OK | " * (len(NAMES) + 2) + "x | y"


def test_execute_last_bank(machine):
    program = "~" + "".join(f"write {n} x;" for n in NAMES[:-1])
    # Implicit EOF after a two-byte immediate and a one-byte output instruction.
    program += 'write Z "XE;run Z;'
    assert terminal(machine, program) == "OK | " * len(NAMES) + "X"


def test_full_pool_inline_bitmaps(machine):
    assert terminal(machine, FULL_POOL + f"type {GLYPHS};") == (
        "OK | " * len(GLYPHS) + f"[{A}]" * len(GLYPHS)
    )


def test_fill_pool_with_saved_copies(machine):
    program = "~new a;save;" + "".join(f"save {n};" for n in GLYPHS[1:])
    assert terminal(machine, program) == "OK | " * len(GLYPHS) + "OK"


def test_failed_create_and_overwrite_are_atomic(machine):
    program = FULL_POOL + "write Z x;cat Z;write a 12345678901234567;type a;"
    assert terminal(machine, program) == (
        "OK | " * len(GLYPHS) + f"FULL | NOT FOUND | FULL | [{A}]"
    )


def test_growth_reuses_disjoint_extents(machine):
    # The pool is full. Replace a with a 31-byte file using the old 16
    # bytes plus 15 of d's 16 released bytes, without disturbing b and c.
    text = "0123456789012345678901234567890"
    program = FULL_POOL + f"rm d;write a {text};write Z X;cat a;type bc;cat Z;"
    assert terminal(machine, program) == ("OK | " * (len(GLYPHS) + 3) + f"{text} | [{A}][{A}] | X")


def test_truncate_releases_bytes(machine):
    program = FULL_POOL + f"write a;glyph Z {B};cat a;type Z;"
    assert terminal(machine, program) == "OK | " * (len(GLYPHS) + 2) + f" | [{B}]"


def test_name_collisions_and_holes(machine):
    program = "~write a 1;write abc 3;write ab 2;rm a;cat ab;cat abc;ls;"
    assert terminal(machine, program) == "OK | " * 4 + "2 | 3 | sh abc ab "


def test_payload_length_boundary(machine):
    text = "z" * 31
    assert terminal(machine, f"~write a {text};cat a;") == f"OK | {text}"
    assert terminal(machine, f"~write a 1;write a {text}z;cat a;") == "OK | ERR | 1"
