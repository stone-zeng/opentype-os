"""Check virtual terminal positions with a real OpenType shaper."""

from collections import defaultdict

import test_framebuffer as fb
import uharfbuzz as hb

from src.color import Color

machine = fb.machine

PITCH = 600
LEADING = 1300
INK = "tty.ink."
BITMAP_A = "183C66667E666600"


def shape(machine, text, features=None):
    """Check both faces and keep absolute positions after advancing the pen."""
    tt, _, mono, color = machine

    def one(font):
        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        hb.shape(font, buf, features)
        x = y = 0
        result = []
        for info, pos in zip(buf.glyph_infos, buf.glyph_positions, strict=True):
            result.append(
                (
                    tt.getGlyphName(info.codepoint),
                    x + pos.x_offset,
                    y + pos.y_offset,
                    pos.x_advance,
                    pos.y_advance,
                )
            )
            x += pos.x_advance
            y += pos.y_advance
        return result

    result = one(mono)
    assert result == one(color)
    return result


def screen(machine, text):
    """Recover visible rows from the positioned text and bitmap marks."""
    rows = defaultdict(dict)
    bitmaps = defaultdict(list)
    for name, x, y, advance, y_advance in shape(machine, text):
        if not name.startswith(INK):
            continue
        source = name.removeprefix(INK)
        assert advance == y_advance == 0
        assert x % PITCH == y % LEADING == 0
        col, row = x // PITCH, -y // LEADING
        assert 0 <= col < 48 and 0 <= row < 16
        if source.startswith("bitmap"):
            index, value = map(int, source.removeprefix("bitmap").split("_"))
            bitmaps[row, col].append((index, value))
            rows[row][col] = "▣"
            continue
        if source == "dollar":
            char = "$"
        elif source == "greater":
            char = ">"
        elif source.startswith("dout"):
            char = chr(int(source.removeprefix("dout").split(".")[0]))
        elif source == "input_gap":
            char = " "
        else:
            prefix = next(
                p
                for p in (
                    "literal",
                    "command_",
                    "number_",
                    "filename_",
                    "write_filename_",
                    "text_",
                    "hex_digit",
                )
                if source.startswith(p)
            )
            char = chr(int(source.removeprefix(prefix)))
        assert col not in rows[row], (row, col, source, rows[row])
        rows[row][col] = char

    def row_text(row):
        if row not in rows:
            return ""
        return "".join(rows[row].get(col, " ") for col in range(max(rows[row]) + 1))

    return [row_text(row) for row in range(max(rows, default=-1) + 1)], bitmaps


def test_interleaved_input_and_output(machine):
    program = "~mkdir d;cd d;pwd;write f hello;cat f;mul 13 12;"
    rows, _ = screen(machine, program)
    assert rows == [
        "$ mkdir d",
        "> OK",
        "$ cd d",
        "> OK",
        "$ pwd",
        "> /d",
        "$ write f hello",
        "> OK",
        "$ cat f",
        "> hello",
        "$ mul 13 12",
        "> 156",
        "$",
    ]


def test_incomplete_command_stays_at_input_prompt(machine):
    rows, _ = screen(machine, "~echo hello;add 3")
    assert rows == ["$ echo hello", "> hello", "$ add 3"]


def test_clear_keeps_the_filesystem_and_restarts_the_terminal(machine):
    rows, _ = screen(machine, "~mkdir d;cd d;write f hello;cls;pwd;cat f;")
    assert rows == ["$ pwd", "> /d", "$ cat f", "> hello", "$"]


def test_user_bitmap_and_original_letters_share_one_line(machine):
    rows, bitmaps = screen(machine, f"~glyph A {BITMAP_A};type A\\A!;")
    assert rows == [f"$ glyph A {BITMAP_A}", "> OK", "$ type A\\A!", "> ▣A!", "$"]
    assert bitmaps == {(3, 2): [(i, int(digit, 16)) for i, digit in enumerate(BITMAP_A)]}


def test_exit_stops_without_an_extra_prompt(machine):
    rows, _ = screen(machine, "~echo before;exit;echo ignored;")
    assert rows == ["$ echo before", "> before", "$ exit"]


def test_unaffected_text_and_legacy_option(machine):
    plain = shape(machine, "ordinary text;")
    assert not any(name.startswith("tty.") for name, *_ in plain)
    legacy = shape(machine, "~echo hello;", {"calt": False})
    assert not any(name.startswith("tty.") for name, *_ in legacy)
    assert any(name == "divider" for name, *_ in legacy)


def test_video_panel_does_not_overlap_terminal(machine):
    result = shape(machine, "~vga;")
    columns = [(x, y) for name, x, y, *_ in result if name.startswith("chart")]
    assert len(columns) == 256
    assert columns[0] == (30000, -6100)
    rows, _ = screen(machine, "~vga;")
    assert rows == ["$ vga", "> OK", "$"]


def test_prompt_colors(machine):
    _, tt, _, _ = machine
    entries = shape(machine, "~echo x;")
    roles = {
        name.removeprefix(INK): tt["COLR"].ColorLayers[name][0].colorID
        for name, *_ in entries
        if name in {INK + "dollar", INK + "greater"}
    }
    assert roles == {"dollar": Color.SUCCESS, "greater": Color.SEPARATOR}


def test_startup_and_repeated_clear(machine):
    for program in ("~", "~echo hi;cls;cls;"):
        assert screen(machine, program)[0] == ["$"]


def test_shutdown_preserves_only_the_typed_input(machine):
    text = "~vga;echo hi;bye;ls;"
    result = shape(machine, text)
    assert not any(name.startswith("tty.") for name, *_ in result)
    assert sum(advance for _, _, _, advance, _ in result) == len(text) * PITCH


def test_empty_output_differs_from_a_silent_process(machine):
    assert screen(machine, "~write p H;run p;echo;pwd;")[0] == [
        "$ write p H",
        "> OK",
        "$ run p",
        "$ echo",
        ">",
        "$ pwd",
        "> /",
        "$",
    ]


def test_program_can_emit_more_than_one_line(machine):
    rows, _ = screen(machine, "~write p -O#OH;run p;pwd;")
    assert rows == [
        "$ write p -O#OH",
        "> OK",
        "$ run p",
        "> FFFFFFFF",
        ">",
        "> FFFFFFFF",
        "$ pwd",
        "> /",
        "$",
    ]


def test_long_result_wraps_between_short_results(machine):
    rows, _ = screen(machine, "~pwd;help;pwd;")
    assert rows[:3] == ["$ pwd", "> /", "$ help"]
    assert len(rows[3]) == 48
    assert rows[3] + rows[4].removeprefix("  ") == (
        "> ls pwd cd mkdir write cat rm echo run exec help exit add sub mul bye cls"
    )
    assert rows[5:] == ["$ pwd", "> /", "$"]


def test_history_scrolls_without_clearing_files(machine):
    rows, _ = screen(machine, "~write f saved;" + "pwd;" * 7 + "cat f;")
    assert rows == ["$ pwd", "> /"] * 6 + ["$ cat f", "> saved", "$"]


def test_history_with_many_lines_keeps_the_live_prompt(machine):
    rows, _ = screen(machine, "~write p OOOOOOOH;run p;" + "pwd;" * 5)
    assert rows == ["> 00000000"] * 5 + ["$ pwd", "> /"] * 5 + ["$"]


def test_excess_input_does_not_overwrite_its_diagnostic(machine):
    rows, _ = screen(machine, "~echo " + "x" * 50 + ";pwd;")
    assert rows == ["$ echo " + "x" * 41, "> ERR", "$ pwd", "> /", "$"]


def test_range_fault_follows_the_failed_command(machine):
    result = shape(machine, "~pwd;vga 300 2 5;pwd;")
    assert [(x, y) for name, x, y, *_ in result if name == INK + "invalid"] == [
        (2 * PITCH, -3 * LEADING)
    ]
    assert not any(name == "invalid" for name, *_ in result)


def test_open_pixel_uses_the_same_origin_as_the_chart(machine):
    result = shape(machine, "~vga 5 5 255;")
    assert [(x, y) for name, x, y, *_ in result if name == "pixel_255"] == [
        (30000 + 5 * 50, 650 - 6 * 50)
    ]


def test_multi_page_program_output_leaves_the_last_rows_visible(machine):
    program = "~write p " + "O" * 18 + "H;run p;pwd;"
    rows, _ = screen(machine, program)
    assert rows == ["> 00000000"] * 13 + ["$ pwd", "> /", "$"]
