"""Exercise the disk snapshot against both compiled fonts."""

from string import ascii_letters

import test_terminal as tty
from test_debugger import debug_rows

machine = tty.machine


def entry(rows, bank):
    side, row = divmod(bank, 16)
    return rows[row][side * 24 : side * 24 + 23]


def test_all_banks_and_empty_disk(machine):
    rows = debug_rows(machine, "~", "ss03")
    assert rows[0].startswith("ID NAME")
    for bank in range(1, 32):
        assert entry(rows, bank).strip() == f"{bank:02X}"


def test_files_directories_and_parent(machine):
    rows = debug_rows(machine, "~mkdir dir;cd dir;write hello payload;", "ss03")
    assert entry(rows, 1).startswith("01 dir     00 D")
    assert entry(rows, 2).startswith("02 hello   01 F payload")


def test_deletion_and_short_name_reuse_hide_stale_header(machine):
    rows = debug_rows(machine, "~write abcdefgh 12345678;rm abcdefgh;", "ss03")
    assert entry(rows, 1).strip() == "01"
    rows = debug_rows(machine, "~write abcdefgh 12345678;rm abcdefgh;write x hi;", "ss03")
    assert entry(rows, 1).startswith("01 x       00 F hi")
    assert "bcdefgh" not in entry(rows, 1)


def test_fragmented_body_uses_logical_bank_order(machine):
    rows = debug_rows(machine, "~write a 12;write b 34;rm a;write c abcdefg;", "ss03")
    assert entry(rows, 1).startswith("01 c       00 F abcdefg")
    assert entry(rows, 2).startswith("02 b       00 F 34")


def test_all_directory_banks(machine):
    rows = debug_rows(
        machine, "~" + "".join(f"mkdir {n};" for n in ascii_letters[:31]) + "ls;", "ss03"
    )
    for bank in range(1, 32):
        assert entry(rows, bank).startswith(f"{bank:02X} {ascii_letters[bank - 1]}")
        assert entry(rows, bank)[14] == "D"


def test_sixteen_glyph_files_fill_the_pool(machine):
    program = (
        "~" + "".join(f"glyph {name} 183C66667E666600;" for name in ascii_letters[:16]) + "ls;"
    )
    rows = debug_rows(machine, program, "ss03")
    for bank in range(1, 17):
        assert entry(rows, bank).startswith(
            f"{bank:02X} {ascii_letters[bank - 1]}       00 F 183C666"
        )
