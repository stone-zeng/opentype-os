"""Replay user bytecode in the two compiled fonts."""

import pytest
import uharfbuzz as hb

from tests.support.terminal import debug_rows, shape

PROGRAM = '$write p "A.S+!H;'


def stepped(machine, step, hist=33):
    tt, tt_color, mono, color = machine
    fonts = hb.Font(mono.face), hb.Font(color.face)
    for font in fonts:
        font.set_variations({"HIST": hist, "STEP": step})
    return tt, tt_color, *fonts


@pytest.mark.parametrize(("command", "process", "row"), [("exec", "A", 1), ("run", "B", 7)])
def test_step_disassembles_before_and_after_fetch(machine, command, process, row):
    text = PROGRAM + f"{command} p;"
    start = debug_rows(stepped(machine, 0), text, "ss04")
    assert start[row] == f"PROCESS {process}   PAUSED"
    assert start[row + 2] == "PC    0000"
    assert start[row + 3].split() == ["OP", "22", "LOAD", "IMM", "41"]
    assert row + 4 not in start

    first = debug_rows(stepped(machine, 1), text, "ss04")
    assert first[row + 2] == "PC    0002"  # The immediate is part of the first instruction.
    assert first[row + 3] == "OP    2E RAM STORE"
    assert first[row + 4] == "LAST  22 LOAD IMM"

    halted = debug_rows(stepped(machine, 6), text, "ss04")
    assert halted[row] == f"PROCESS {process}   HALT"
    assert halted[row + 2] == "PC    0006"
    assert halted[row + 4] == "LAST  48 HALT"


def test_step_exposes_register_ram_and_ipc_writes(machine):
    text = PROGRAM + "run p;"
    assert debug_rows(stepped(machine, 1), text, "ss01")[1][30:38] == "00000041"
    assert debug_rows(stepped(machine, 1), text, "ss02")[8][4:6] == "00"
    assert debug_rows(stepped(machine, 2), text, "ss02")[8][4:6] == "41"
    assert debug_rows(stepped(machine, 2), text, "ss05")[5][12:] == "00000000"
    assert debug_rows(stepped(machine, 3), text, "ss05")[5][12:] == "00000041"
    assert debug_rows(stepped(machine, 4), text, "ss05")[6][22:] == "EMPTY"
    assert debug_rows(stepped(machine, 5), text, "ss05")[6][12:] == "00000042  FULL"


def test_step_counts_blocked_receive_and_retry_across_processes(machine):
    text = "$write p ++?H;run p;write q -!H;exec q;"
    blocked = debug_rows(stepped(machine, 3), text, "ss04")
    assert blocked[7] == "PROCESS B   WAIT RECV"
    assert blocked[9] == "PC    0002"
    assert blocked[11] == "LAST  3F RECV"
    sent = debug_rows(stepped(machine, 5), text, "ss05")
    assert sent[2] == "PROCESS A   PAUSED"
    assert sent[6][12:] == "FFFFFFFF  FULL"
    received = debug_rows(stepped(machine, 7), text, "ss05")
    assert received[2] == "PROCESS A   HALT"
    assert received[3] == "PROCESS B   PAUSED"
    assert received[6][22:] == "EMPTY"
    assert debug_rows(stepped(machine, 8), text, "ss05")[3] == "PROCESS B   HALT"


def test_step_freezes_the_shell_after_child_halt(machine):
    text = PROGRAM + "run p;write f hi;"
    assert debug_rows(stepped(machine, 6), text, "ss03")[2][:24].strip() == "02"
    assert debug_rows(stepped(machine, 7), text, "ss03")[2].startswith("02 f       00 F hi")
    assert shape(stepped(machine, 65), text) == shape(machine, text)


def test_history_limits_input_before_stepping(machine):
    text = PROGRAM + "run p;write f hi;"
    assert debug_rows(stepped(machine, 1, 1), text, "ss04") == debug_rows(machine, PROGRAM, "ss04")
    paused = debug_rows(stepped(machine, 1, 2), text, "ss04")
    assert paused[7] == "PROCESS B   PAUSED"
    assert paused[9] == "PC    0002"
    assert shape(stepped(machine, 1, 2), text) == shape(stepped(machine, 1), PROGRAM + "run p;")


def test_replay_preserves_literal_dollar_and_return_opcode(machine):
    text = '$write p &05EH"$~;run p;echo later;'
    paused = stepped(machine, 2, 2)
    assert debug_rows(paused, text, "ss01")[1][30:38] == "00000024"
    assert debug_rows(paused, text, "ss04")[10] == "OP    7E RETURN"
    assert debug_rows(stepped(machine, 3, 2), text, "ss04")[9] == "PC    0003"


def test_step_64_pauses_before_the_watchdog(machine):
    # HarfBuzz sets its work limit from the input length. HIST excludes the
    # padding so the child runs alone after the shell waits for input.
    text = "$write p +0;run p;".ljust(128)
    paused = stepped(machine, 64, 2)
    rows = debug_rows(paused, text, "ss01")
    assert rows[1][30:38] == "00000020"  # 32 increments and 32 jumps to offset zero.
    assert rows[8][30:32] == "40"
    assert debug_rows(paused, text, "ss04")[7] == "PROCESS B   PAUSED"
    assert debug_rows(stepped(machine, 65, 2), text, "ss04")[7] == "PROCESS B   TIMEOUT"


@pytest.mark.parametrize(("command", "row"), [("exec", 1), ("run", 7)])
def test_step_freezes_pending_video_request(machine, command, row):
    text = rf"$write p \GH;{command} p;"
    before = debug_rows(stepped(machine, 1), text, "ss04")
    assert before[row].endswith("WAIT VIDEO")
    assert before[row + 2] == "PC    0000"
    assert before[row + 4] == "LAST  5C VIDEO"
    after = debug_rows(stepped(machine, 2), text, "ss04")
    assert after[row].endswith("HALT")
    assert after[row + 2] == "PC    0002"


@pytest.mark.parametrize("text", ["text; $run p;", "$echo hello;add 3 4;"])
def test_step_ignores_plain_text_and_shell_instructions(machine, text):
    assert shape(stepped(machine, 0), text) == shape(machine, text)
