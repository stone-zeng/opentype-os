"""Check virtual terminal positions with a real OpenType shaper."""

from src.font.color import Color
from tests.support.fonts import color_layers
from tests.support.terminal import INK, LEADING, PITCH, screen, shape
from tests.support.terminal import A as BITMAP_A


def test_interleaved_input_and_output(machine):
    program = "$mkdir d;cd d;pwd;write f hello;cat f;calc 13 * 12;"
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
    rows, _ = screen(machine, "$echo hello;calc 3")
    assert rows == ["$ echo hello", "> hello", "$ calc 3"]


def test_clear_keeps_the_filesystem_and_restarts_the_terminal(machine):
    rows, _ = screen(machine, "$mkdir d;cd d;write f hello;cls;pwd;cat f;")
    assert rows == ["$ pwd", "> /d", "$ cat f", "> hello", "$"]


def test_user_bitmap_and_original_letters_share_one_line(machine):
    rows, bitmaps = screen(machine, f"$glyph A {BITMAP_A};type A\\A!;")
    assert rows == [f"$ glyph A {BITMAP_A}", "> OK", "$ type A\\A!", "> ▣A!", "$"]
    assert bitmaps == {(3, 2): [(i, int(digit, 16)) for i, digit in enumerate(BITMAP_A)]}


def test_exit_stops_without_an_extra_prompt(machine):
    rows, _ = screen(machine, "$echo before;exit;echo ignored;")
    assert rows == ["$ echo before", "> before", "$ exit"]


def test_unaffected_text_and_compact_option(machine):
    plain = shape(machine, "ordinary text;")
    assert not any(name.startswith("tty.") for name, *_ in plain)
    compact = shape(machine, "$echo hello;", {"calt": False})
    assert not any(name.startswith("tty.") for name, *_ in compact)
    assert next(name for name, _, _, advance, _ in compact if advance) == "prompt"
    assert any(name == "divider" for name, *_ in compact)


def test_video_panel_does_not_overlap_terminal(machine):
    result = shape(machine, "$vga;")
    columns = [(x, y) for name, x, y, *_ in result if name.startswith("chart")]
    assert len(columns) == 256
    assert columns[0] == (30000, -6100)
    rows, _ = screen(machine, "$vga;")
    assert rows == ["$ vga", "> OK", "$"]


def test_prompt_colors(machine):
    _, tt, _, _ = machine
    entries = shape(machine, "$echo x;")
    roles = {
        name.removeprefix(INK): color_layers(tt)[name][0].colorID
        for name, *_ in entries
        if name in {INK + "dollar", INK + "greater"}
    }
    assert roles == {"dollar": Color.SUCCESS, "greater": Color.SEPARATOR}


def test_startup_and_repeated_clear(machine):
    for program in ("$", "$echo hi;cls;cls;"):
        assert screen(machine, program)[0] == ["$"]


def test_shutdown_preserves_only_the_typed_input(machine):
    text = "$vga;echo $~;bye;ls;"
    result = shape(machine, text)
    assert not any(name.startswith("tty.") for name, *_ in result)
    assert sum(advance for _, _, _, advance, _ in result) == len(text) * PITCH


def test_empty_output_differs_from_a_silent_process(machine):
    assert screen(machine, "$write p H;run p;echo;pwd;")[0] == [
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
    rows, _ = screen(machine, "$write p -O#OH;run p;pwd;")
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


def test_help_examples_repeat_and_clear(machine):
    help_rows = [
        "$ help",
        "> Files   ls;write f hi;cat f;",
        "> Math    calc 13 + 12 * 2;",
        "> Video   vga;",
        "> Glyph   new A;row 4 .######.;show;",
    ]
    assert screen(machine, "$help;")[0] == [*help_rows, "$"]
    assert screen(machine, "$help;help;")[0] == [*help_rows, *help_rows, "$"]
    assert screen(machine, "$help;cls;help;pwd;")[0] == [*help_rows, "$ pwd", "> /", "$"]


def test_long_result_wraps_between_short_results(machine):
    names = [ch * 8 for ch in "abcde"]
    setup = "".join(f"write {name} A;" for name in names)
    rows, _ = screen(machine, f"${setup}cls;pwd;ls;pwd;")
    assert rows[:3] == ["$ pwd", "> /", "$ ls"]
    assert len(rows[3]) == 48
    assert rows[3] + rows[4].removeprefix("  ") == "> sh bf " + " ".join(names) + " "
    assert rows[5:] == ["$ pwd", "> /", "$"]


def test_history_scrolls_without_clearing_files(machine):
    rows, _ = screen(machine, "$write f saved;" + "pwd;" * 7 + "cat f;")
    assert rows == ["$ pwd", "> /"] * 6 + ["$ cat f", "> saved", "$"]


def test_history_with_many_lines_keeps_the_live_prompt(machine):
    rows, _ = screen(machine, "$write p OOOOOOOH;run p;" + "pwd;" * 5)
    assert rows == ["> 00000000"] * 5 + ["$ pwd", "> /"] * 5 + ["$"]


def test_excess_input_does_not_overwrite_its_diagnostic(machine):
    rows, _ = screen(machine, "$echo " + "x" * 50 + ";pwd;")
    assert rows == ["$ echo " + "x" * 41, "> ERR", "$ pwd", "> /", "$"]


def test_range_fault_follows_the_failed_command(machine):
    result = shape(machine, "$pwd;vga 300 2 5;pwd;")
    assert [(x, y) for name, x, y, *_ in result if name == INK + "invalid"] == [
        (2 * PITCH, -3 * LEADING)
    ]
    assert not any(name == "invalid" for name, *_ in result)


def test_open_pixel_uses_the_same_origin_as_the_chart(machine):
    result = shape(machine, "$vga 5 5 255;")
    assert [(x, y) for name, x, y, *_ in result if name == "pixel_255"] == [
        (30000 + 5 * 50, 650 - 6 * 50)
    ]


def test_multi_page_program_output_leaves_the_last_rows_visible(machine):
    program = "$write p " + "O" * 18 + "H;run p;pwd;"
    rows, _ = screen(machine, program)
    assert rows == ["> 00000000"] * 13 + ["$ pwd", "> /", "$"]
