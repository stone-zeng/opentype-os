"""Exercise debugger views through both compiled fonts and a real shaper."""

from itertools import combinations

import pytest
import test_terminal as tty

from src.isa import addr

machine = tty.machine
shape = tty.shape

VIEWS = ("ss01", "ss02", "ss03", "ss04", "ss05")


def layout(machine, text, view):
    """Shape both faces and return the visible, positioned debugger cells."""
    return shape(machine, text, {view: True})


@pytest.mark.parametrize("view", VIEWS)
def test_plain_text_never_starts_a_debugger(machine, view):
    text = "ordinary text;"
    assert layout(machine, text, view) == shape(machine, text)


def test_debugger_features_are_opt_in(machine):
    text = "~write f hello;cat f;"
    assert shape(machine, text) == shape(machine, text, dict.fromkeys(VIEWS, False))
    assert tty.screen(machine, text)[0] == ["$ write f hello", "> OK", "$ cat f", "> hello", "$"]


@pytest.mark.parametrize("view", VIEWS)
def test_shutdown_removes_the_debugger(machine, view):
    for text in ("~vga;echo hi;bye;ls;", "~run sh;exit;bye;echo ignored;"):
        assert layout(machine, text, view) == shape(machine, text)


def debug_rows(machine, text, view):
    """Decode positioned character ink, rejecting overlapping debugger cells."""
    rows = {}
    for name, x, y, advance, y_advance in layout(machine, text, view):
        if not name.startswith("tty.ink.debug."):
            continue
        assert advance == y_advance == 0
        assert x % tty.PITCH == y % tty.LEADING == 0
        col, row = x // tty.PITCH, -y // tty.LEADING
        assert 0 <= col < 48 and 0 <= row < 16
        cells = rows.setdefault(row, {})
        assert col not in cells, (row, col, name)
        cells[col] = chr(int(name.rsplit(".", 1)[1]))
    return {
        row: "".join(cells.get(col, " ") for col in range(max(cells) + 1))
        for row, cells in rows.items()
    }


def test_ram_snapshot_shows_two_processes_and_all_forty_bytes(machine):
    rows = debug_rows(machine, '~write p "Z.H;run p;', "ss02")
    assert rows[0] == "PROCESS A RAM"
    assert rows[7] == "PROCESS B RAM"
    for base in (1, 8):
        for line in range(5):
            row = rows[base + line]
            assert row[:2] == f"{8 * line:02X}"
            assert len(row) == 38
            assert all(
                set(row[4 + 3 * n : 6 + 3 * n]) <= set("0123456789ABCDEF")
                and len(row[4 + 3 * n : 6 + 3 * n]) == 2
                for n in range(8)
            )
            assert row[28:30] == "  "
    assert rows[8][4:6] == "5A"
    assert rows[8][30] == "Z"


def test_ram_snapshot_hex_and_ascii_reflect_shell_input(machine):
    rows = debug_rows(machine, "~write f hello;", "ss02")
    assert rows[1][4:27] == "77 72 69 74 65 20 66 00"
    assert rows[1][30:38] == "write f."
    assert rows[2][4:18] == "68 65 6C 6C 6F"
    assert rows[2][30:35] == "hello"


def test_ram_snapshot_after_long_output_or_a_full_storage_pool(machine):
    full_pool = "~new a;save;" + "".join(f"save {name};" for name in "bcdefghijklmnop")
    for program in ("~pwd;help;pwd;", full_pool):
        rows = debug_rows(machine, program, "ss02")
        assert rows[0] == "PROCESS A RAM"
        assert rows[12] == "20  00 00 00 00 00 00 00 00   ........"


@pytest.mark.parametrize("view", VIEWS)
def test_debugger_replaces_terminal_and_framebuffer(machine, view):
    result = layout(machine, "~vga;vga 5 5 255;", view)
    assert any(name.startswith("tty.ink.debug.") for name, *_ in result)
    assert sum(advance for _, _, _, advance, _ in result) == 48 * tty.PITCH
    assert not any(name.startswith(("chart", "pixel_", "vspan_")) for name, *_ in result)
    assert not any(
        name.startswith("tty.ink.") and not name.startswith("tty.ink.debug.") for name, *_ in result
    )


def test_simultaneously_enabled_views_do_not_overlap(machine):
    text = "~write p ++?H;run p;"
    combined = shape(machine, text, dict.fromkeys(VIEWS, True))
    combined_ink = [(name, x, y) for name, x, y, *_ in combined if name.startswith("tty.ink.")]
    single_inks = [
        [
            (name, x, y)
            for name, x, y, *_ in layout(machine, text, view)
            if name.startswith("tty.ink.")
        ]
        for view in VIEWS
    ]
    assert combined_ink == single_inks[0] and combined_ink
    for higher, lower in combinations(VIEWS, 2):
        pair = shape(machine, text, {higher: True, lower: True})
        pair_ink = [(name, x, y) for name, x, y, *_ in pair if name.startswith("tty.ink.")]
        assert pair_ink == single_inks[VIEWS.index(higher)]


def test_child_ram_with_shared_memory_and_mailbox_activity(machine):
    rows = debug_rows(machine, '~write p "A.S+!H;run p;', "ss02")
    assert rows[8][4:6] == "41"
    assert rows[8][30] == "A"


def test_cpu_registers_show_blocked_child_and_signed_result(machine):
    rows = debug_rows(machine, "~write p ++?H;run p;", "ss01")
    assert rows[0][0:9] == "PROCESS A"
    assert rows[0][24:33] == "PROCESS B"
    assert rows[1][24:27] == "ACC"
    assert rows[1][30:38] == "00000002"
    assert rows[7][24:26] == "IR"
    assert rows[7][30:32] == "3F"
    rows = debug_rows(machine, "~write p -OH;run p;", "ss01")
    assert rows[1][30:38] == "FFFFFFFF"


def test_cpu_does_not_invent_registers_before_spawn(machine):
    rows = debug_rows(machine, "~", "ss01")
    assert rows[0][24:] == "PROCESS B NOT CREATED"
    assert all(len(rows[n]) <= 14 for n in range(1, 13))


def test_ipc_snapshot_tracks_processes_shared_word_and_full_mailbox(machine):
    rows = debug_rows(machine, '~write p "A.S+!H;run p;', "ss05")
    assert rows[2].startswith("PROCESS A")
    assert rows[3].startswith("PROCESS B")
    assert rows[5][0:6] == "SHARED"
    assert rows[5][12:20] == "00000041"
    assert rows[6][0:7] == "MAILBOX"
    assert rows[6][12:20] == "00000042"
    assert rows[6][22:26] == "FULL"
    waiting = debug_rows(machine, "~write p ++?H;run p;", "ss05")
    assert "WAIT RECV" in waiting[3]


def test_idle_scheduler_and_empty_ipc(machine):
    rows = debug_rows(machine, "~", "ss05")
    assert rows[2] == "PROCESS A   WAIT INPUT"
    assert rows[3] == "PROCESS B   NOT CREATED"
    assert rows[5][12:20] == "00000000"
    assert rows[6][12:20] == "00000000"
    assert rows[6][22:27] == "EMPTY"


def test_clear_preserves_a_blocked_process_until_mail_arrives(machine):
    waiting = "~write p ++?H;run p;cls;"
    assert "WAIT RECV" in debug_rows(machine, waiting, "ss05")[3]
    resumed = debug_rows(machine, waiting + "write q -!H;exec q;", "ss05")
    assert "HALT" in resumed[2] and "HALT" in resumed[3]
    assert "EMPTY" in resumed[6]


def test_zero_message_fills_mailbox_and_blocks_second_send(machine):
    rows = debug_rows(machine, "~write p !!H;run p;", "ss05")
    assert "WAIT SEND" in rows[3]
    assert "00000000  FULL" in rows[6]


def test_process_fault_is_visible_before_terminal_rendering(machine):
    rows = debug_rows(machine, "~vga 300 1 1;", "ss05")
    assert "FAULT" in rows[2]


def test_cpu_displays_full_width_addresses(machine):
    rows = debug_rows(machine, f"~write p ^{addr(300)}H;run p;", "ss01")
    assert rows[3][30:34] == "012C"
    assert len(rows[12][6:10]) == 4
    assert int(rows[12][6:10], 16) > 255
