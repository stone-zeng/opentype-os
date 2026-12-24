"""Exercise live PCs, saved stop addresses and the instruction window."""

import pytest
import test_terminal as tty
from test_debugger import debug_rows

from src.guest import assemble
from src.isa import BASE, addr

machine = tty.machine


def test_disassembly_waiting_receiver(machine):
    rows = debug_rows(machine, "~write p ++?H;run p;", "ss04")
    assert rows[7] == "PROCESS B   WAIT RECV"
    assert rows[8] == "BANK  01"
    assert rows[9] == "PC    0002"
    assert rows[10] == "OP    3F RECV"
    assert rows[11] == "LAST  3F RECV"


def test_shell_waits_at_its_actual_input_instruction(machine):
    rows = debug_rows(machine, "~", "ss04")
    assert rows[1] == "PROCESS A   WAIT INPUT"
    assert rows[3] == f"PC    {assemble().labels['read']:04X}"
    assert rows[4] == "OP    49 INPUT"
    assert 5 not in rows  # ROM dispatch does not load IR.
    assert "NOT CREATED" in rows[7]
    assert all(n not in rows for n in range(8, 12))


def test_child_shell_after_terminal_handover(machine):
    rows = debug_rows(machine, "~run sh;exit;pwd;", "ss04")
    assert "HALT" in rows[1] and rows[4] == "OP    48 HALT"
    assert "WAIT INPUT" in rows[7] and rows[10] == "OP    49 INPUT"
    assert rows[9] == f"PC    {assemble().labels['read']:04X}"


def test_halted_processes_keep_separate_stop_addresses(machine):
    rows = debug_rows(machine, "~write p ++?H;run p;write q -!H;exec q;", "ss04")
    assert rows[2] == "BANK  02" and rows[8] == "BANK  01"
    assert rows[3] == "PC    0002" and rows[9] == "PC    0003"
    assert rows[4] == rows[10] == "OP    48 HALT"


def test_child_reuse_clears_old_pc_and_falls_off_end(machine):
    rows = debug_rows(machine, "~write p H;run p;write p ++;run p;", "ss04")
    assert "HALT" in rows[7]
    assert rows[9] == "PC    0002"
    assert rows[10] == "OP    00 END"
    assert rows[11] == "LAST  00 END"


@pytest.mark.parametrize(
    ("code", "instruction"),
    [
        ("JAB", "4A JUMP 41 42"),
        ("JA", "4A JUMP 41 00"),
        ('"A', "22 LOAD IMM 41"),
        ("+++", "2B INC"),
        ("a", "61 JUMP 0A"),
    ],
)
def test_current_disk_bytes_differ_from_last_fetched_opcode(machine, code, instruction):
    # The rewritten program spans the old one-byte hole and the free space
    # after an unrelated bank. Decoding must not pick up bytes from file q.
    program = f"~write p H;run p;write q xyz;write p {code};"
    rows = debug_rows(machine, program, "ss04")
    assert rows[9] == "PC    0000"
    assert " ".join(rows[10].split()) == f"OP {instruction}"
    assert rows[11] == "LAST  48 HALT"


@pytest.mark.parametrize("delta", [0, 1])
def test_patch_can_halt_the_shell_at_a_new_address(machine, delta):
    offset = assemble().labels["read"] + delta
    program = f'~write p [^{addr(BASE + offset)}"H$H;run p;echo hi;'
    rows = debug_rows(machine, program, "ss04")
    assert rows[1] == "PROCESS A   HALT"
    assert rows[3] == f"PC    {offset:04X}"
    assert rows[4] == "OP    48 HALT"


def test_second_rom_patch_replaces_the_first(machine):
    offset = assemble().labels["read"]
    program = f'~write p [^{addr(BASE + offset)}"H$"I$H;run p;echo hi;'
    rows = debug_rows(machine, program, "ss04")
    assert rows[1] == "PROCESS A   WAIT INPUT"
    assert rows[4] == "OP    49 INPUT"
