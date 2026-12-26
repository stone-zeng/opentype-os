"""Exercise the disk snapshot against both compiled fonts."""

from string import ascii_letters

from tests.support.fonts import Machine
from tests.support.terminal import debug_rows


def entry(rows: dict[int, str], bank: int) -> str:
    side, row = divmod(bank, 16)
    return rows[row][side * 24 : side * 24 + 23]


def test_all_banks_and_empty_disk(machine: Machine):
    rows = debug_rows(machine, "$", "ss03")
    assert rows[0].startswith("ID NAME")
    for bank in range(1, 32):
        assert entry(rows, bank).strip() == f"{bank:02X}"


def test_files_directories_and_parent(machine: Machine):
    rows = debug_rows(machine, "$mkdir dir;cd dir;write hello payload;", "ss03")
    assert entry(rows, 1).startswith("01 dir     00 D")
    assert entry(rows, 2).startswith("02 hello   01 F payload")


def test_deletion_short_stale_header(machine: Machine):
    rows = debug_rows(machine, "$write abcdefgh 12345678;rm abcdefgh;", "ss03")
    assert entry(rows, 1).strip() == "01"
    rows = debug_rows(machine, "$write abcdefgh 12345678;rm abcdefgh;write x hi;", "ss03")
    assert entry(rows, 1).startswith("01 x       00 F hi")
    assert "bcdefgh" not in entry(rows, 1)


def test_fragmented_body_bank_order(machine: Machine):
    rows = debug_rows(machine, "$write a 12;write b 34;rm a;write c abcdefg;", "ss03")
    assert entry(rows, 1).startswith("01 c       00 F abcdefg")
    assert entry(rows, 2).startswith("02 b       00 F 34")


def test_all_directory_banks(machine: Machine):
    rows = debug_rows(
        machine, "$" + "".join(f"mkdir {n};" for n in ascii_letters[:31]) + "ls;", "ss03"
    )
    for bank in range(1, 32):
        assert entry(rows, bank).startswith(f"{bank:02X} {ascii_letters[bank - 1]}")
        assert entry(rows, bank)[14] == "D"


def test_sixteen_glyph_files_fill_pool(machine: Machine):
    program = (
        "$" + "".join(f"glyph {name} 183C66667E666600;" for name in ascii_letters[:16]) + "ls;"
    )
    rows = debug_rows(machine, program, "ss03")
    for bank in range(1, 17):
        assert entry(rows, bank).startswith(
            f"{bank:02X} {ascii_letters[bank - 1]}       00 F 183C666"
        )
