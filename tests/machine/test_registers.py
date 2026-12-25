"""Exercise address and return registers through guest programs."""

import pytest

from src.machine.isa import BASE, HIABC, SIZE, addr
from src.machine.shell import VECTORS, assemble, image
from tests.machine.test_native import run_machine
from tests.support.terminal import debug_rows, terminal


def test_writable_call_and_return_in_child(machine):
    # Jump past the subroutine to a call whose return address is 30.
    program = "J0R+~" + "H" * 22 + "&03OH"
    assert len(program) == 32  # The last byte is supplied by implicit EOF.
    text = f"$write p {program[:-1]};run p;"
    assert run_machine(text, machine) == "OK | 00000001"
    rows = debug_rows(machine, text, "ss01")
    assert rows[12][30:34] == "001E"


@pytest.mark.parametrize(
    ("program", "expected"),
    [
        ("^7V>H", 256),
        ("^80<H", 255),
        (f"^{addr(SIZE - 1)}>H", 0),
        ("^00<H", SIZE - 1),
    ],
)
def test_child_x_wraps_and_crosses_page(machine, program, expected):
    rows = debug_rows(machine, f"$write p {program};run p;", "ss01")
    assert rows[3][30:34] == f"{expected:04X}"


def test_disk_access_across_x_page(machine):
    # Read the resident image at 256, then write and read it through X.
    expected = ord(image()[0][256])
    assert run_machine("$write p [^7V>@OH;run p;", machine) == f"OK | {expected:08X}"
    assert run_machine('$write p [^7V>"Q$<>@OH;run p;', machine) == "OK | 00000051"


@pytest.mark.parametrize("offset", [0, 63])
def test_rom_patch_in_short_final_row_does_not_alias_first_row(machine, offset):
    high = SIZE - 64 + offset
    low = ord(image()[0][offset])
    program = f'[^{addr(high)}"Q$@O^{addr(offset)}@OH'
    assert run_machine(f"$write p {program};run p;", machine) == f"OK | 00000051 | {low:08X}"


@pytest.mark.parametrize("op", ["]@", "]$", "]%", r"\R", r"\F", r"\L", r"\M"])
def test_nonzero_page_cannot_address_a_file_or_pixel(machine, op):
    assert run_machine(f"$write p ^80{op}H;run p;", machine) == "[RANGE] OK"


@pytest.mark.parametrize("start, flag", [(46, 1), (302, 0), (SIZE - 2, 1), (SIZE - 1, 0)])
def test_next_checks_the_full_address(machine, start, flag):
    rows = debug_rows(machine, f"$write p ^{addr(start)}>H;run p;", "ss01")
    assert rows[5][30:32] == f"{flag:02X}"


def test_coordinate_load_clears_previous_page(machine):
    assert run_machine(r"$write p ^80_\X\ROH;run p;", machine) == "OK | 00000000"


@pytest.mark.parametrize("routine", ["find_glyph", "require_end"])
def test_rom_call_saves_address_after_encoded_instruction(machine, routine):
    shell = assemble()
    if routine == "find_glyph":
        # The two-byte call in TYPE currently crosses a 32-byte RET row.
        opcode = "&" + HIABC[shell.compact_targets["&"].index(routine)]
        call = shell.code.index(opcode, shell.labels["type_next"])
        command, expected = "type A;", "A"
    else:
        opcode = VECTORS["&", routine]
        call = shell.code.index(opcode + "[", shell.labels["check_axis"])
        command, expected = "axis wght 0 100 50;", "OK"
    # Writing the original opcode exercises the patched ROM decoder too.
    patch = f'write p [^{addr(BASE + call)}"{opcode[0]}$H;run p;'
    for prefix, output in [("", ""), (patch, "OK | ")]:
        text = "$" + prefix + command
        assert terminal(machine, text) == output + expected
        assert debug_rows(machine, text, "ss01")[12][6:10] == f"{call + len(opcode):04X}"


def test_invalid_branch_address_faults(machine):
    assert run_machine("$write p J0zH;run p;", machine) == "[RANGE] OK"


def test_rom_call_and_child_registers_survive_scheduling(machine):
    # A child waits with its own X and return address while ROM runs commands.
    text = "$write p ^80&07H?~;run p;pwd;write q -!H;exec q;"
    result = run_machine(text, machine)
    assert result == "OK | / | OK"
    rows = debug_rows(machine, text, "ss01")
    assert rows[3][30:34] == "0100"
    assert rows[12][30:34] == "0006"


def test_child_memory_and_file_reads_at_80_characters(machine):
    text = '$write p "A._,OH;run p;write note hello big world;cat note;echo memory restored;'
    assert len(text) == 80
    assert terminal(machine, text) == "OK | 00000041 | OK | hello big world | memory restored"
