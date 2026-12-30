"""Check virtual terminal positions with a real OpenType shaper."""

from src.font.color import PALETTES, Color
from tests.support.fonts import Machine, color_layers
from tests.support.terminal import INK, LEADING, PITCH, replay, screen, shape
from tests.support.terminal import A as BITMAP_A


def cursors(
    machine: Machine,
    text: str,
    features: dict[str, bool] | None = None,
    *,
    allow_caret: bool = False,
) -> list[tuple[int, int]]:
    """Return normalized (row, col) positions of visible underline cursor marks."""
    result = []
    for name, x, y, advance, y_advance in shape(machine, text, features):
        if not allow_caret:
            assert name != "tty.caret"
        if name == "tty.cursor":
            assert advance == y_advance == 0
            assert x % PITCH == y % LEADING == 0
            result.append((-y // LEADING, x // PITCH))
        elif name == "tty.cursor_after":
            assert advance == y_advance == 0
            assert x % PITCH == y % LEADING == 0
            result.append((-y // LEADING, x // PITCH + 1))
    return result


def test_interleaved_input_and_output(machine: Machine):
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
        "$ calc 13 * 12",
        "> 156",
        "$",
    ]


def test_incomplete_cmd_input_prompt(machine: Machine):
    rows, _ = screen(machine, "$echo hello;calc 3")
    assert rows == ["$ echo hello", "> hello", "$ calc 3"]


def test_clear_keeps_restarts_terminal(machine: Machine):
    rows, _ = screen(machine, "$mkdir d;cd d;write f hello;cls;pwd;cat f;")
    assert rows == ["$ pwd", "> /d", "$ cat f", "> hello", "$"]


def test_user_bitmap_letters_share_line(machine: Machine):
    rows, bitmaps = screen(machine, f"$glyph A {BITMAP_A};type A\\A!;")
    assert rows == [f"$ glyph A {BITMAP_A}", "> OK", "$ type A\\A!", "> ▣A!", "$"]
    assert bitmaps == {(3, 2): [(i, int(digit, 16)) for i, digit in enumerate(BITMAP_A)]}


def test_exit_stops_no_extra_prompt(machine: Machine):
    rows, _ = screen(machine, "$echo before;exit;echo ignored;")
    assert rows == ["$ echo before", "> before", "$ exit"]


def test_plain_text_compact_option(machine: Machine):
    plain = shape(machine, "ordinary text;")
    assert not any(name.startswith("tty.") for name, *_ in plain)
    compact = shape(machine, "$echo hello;", {"calt": False})
    assert not any(name.startswith("tty.") for name, *_ in compact)
    assert next(name for name, _, _, advance, _ in compact if advance) == "prompt"
    assert any(name == "divider" for name, *_ in compact)


def test_video_panel_overlap_terminal(machine: Machine):
    result = shape(machine, "$vga;")
    columns = [(x, y) for name, x, y, *_ in result if name.startswith("chart")]
    assert len(columns) == 256
    assert columns[0] == (30000, -6100)
    rows, _ = screen(machine, "$vga;")
    assert rows == ["$ vga", "> OK", "$"]


def test_prompt_colors(machine: Machine):
    _, tt, _, _ = machine
    entries = shape(machine, "$echo x;")
    roles = {
        name.removeprefix(INK): color_layers(tt)[name][0].colorID
        for name, *_ in entries
        if name in {INK + "dollar", INK + "greater"}
    }
    assert roles == {"dollar": Color.SUCCESS, "greater": Color.SEPARATOR}


def test_startup_and_repeated_clear(machine: Machine):
    for program in ("$", "$echo hi;cls;cls;"):
        assert screen(machine, program)[0] == ["$"]


def test_shutdown_keeps_typed_input(machine: Machine):
    text = "$vga;echo $~;bye;ls;"
    result = shape(machine, text)
    assert not any(name.startswith("tty.") for name, *_ in result)
    assert sum(advance for _, _, _, advance, _ in result) == len(text) * PITCH


def test_empty_output_silent_proc(machine: Machine):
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


def test_program_emit_more_than_line(machine: Machine):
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


def test_help_examples_repeat_and_clear(machine: Machine):
    help_rows = [
        "$ help",
        "> Files   ls;write f hi;cat f;",
        "> Math    calc 13 * 12;",
        "> Video   vga;",
        "> Glyph   new A;row 4 .######.;show;",
    ]
    assert screen(machine, "$help;")[0] == [*help_rows, "$"]
    assert screen(machine, "$help;help;")[0] == [*help_rows, *help_rows, "$"]
    assert screen(machine, "$help;cls;help;pwd;")[0] == [*help_rows, "$ pwd", "> /", "$"]


def test_long_result_short_results(machine: Machine):
    names = [ch * 8 for ch in "abcde"]
    setup = "".join(f"write {name} A;" for name in names)
    rows, _ = screen(machine, f"${setup}cls;pwd;ls;pwd;")
    assert rows[:3] == ["$ pwd", "> /", "$ ls"]
    assert len(rows[3]) == 48
    assert rows[3] + rows[4].removeprefix("  ") == "> sh bf " + " ".join(names) + " "
    assert rows[5:] == ["$ pwd", "> /", "$"]


def test_history_scrolls_clearing_files(machine: Machine):
    rows, _ = screen(machine, "$write f saved;" + "pwd;" * 7 + "cat f;")
    assert rows == ["$ pwd", "> /"] * 6 + ["$ cat f", "> saved", "$"]


def test_history_many_keeps_live_prompt(machine: Machine):
    rows, _ = screen(machine, "$write p OOOOOOOH;run p;" + "pwd;" * 5)
    assert rows == ["> 00000000"] * 5 + ["$ pwd", "> /"] * 5 + ["$"]


def test_excess_input_diagnostic(machine: Machine):
    rows, _ = screen(machine, "$echo " + "x" * 50 + ";pwd;")
    assert rows == ["$ echo " + "x" * 41, "> ERR", "$ pwd", "> /", "$"]


def test_range_fault_follows_failed_cmd(machine: Machine):
    result = shape(machine, "$pwd;vga 300 2 5;pwd;")
    assert [(x, y) for name, x, y, *_ in result if name == INK + "invalid"] == [
        (2 * PITCH, -3 * LEADING)
    ]
    assert not any(name == "invalid" for name, *_ in result)


def test_open_pixel_use_origin_chart(machine: Machine):
    result = shape(machine, "$vga 5 5 255;")
    assert [(x, y) for name, x, y, *_ in result if name == "pixel_255"] == [
        (30000 + 5 * 50, 650 - 6 * 50)
    ]


def test_multi_page_last_rows_visible(machine: Machine):
    program = "$write p " + "O" * 18 + "H;run p;pwd;"
    rows, _ = screen(machine, program)
    assert rows == ["> 00000000"] * 13 + ["$ pwd", "> /", "$"]


def test_layer1_live_end_cursor(machine: Machine):
    assert cursors(machine, "$") == [(0, 2)]
    assert cursors(machine, "$echo hi;") == [(2, 2)]
    assert cursors(machine, "$echo hi;calc 3") == [(2, 8)]
    assert cursors(machine, "$qr " + "a" * 44) == [(1, 3)]
    assert cursors(machine, "$chrome " + "a" * 40) == [(1, 3)]
    assert cursors(machine, "$exit;") == []
    assert cursors(machine, "$vga 300 2 5;") == []
    assert cursors(machine, "$echo before;exit;echo ignored;") == []
    assert cursors(machine, "$vga;echo $~;bye;ls;") == []
    assert cursors(machine, "ordinary text;") == []
    assert cursors(machine, "$echo hi;", {"ss01": True}) == []
    assert cursors(machine, "$echo hi;", {"calt": False}) == []
    # A STEP-paused user program has no live prompt, so Layer 1 stays hidden.
    paused = replay(machine, "$write p H;run p;", position=33, step=1)
    assert not any(name in ("tty.cursor", "tty.cursor_after") for name, *_ in paused)


def test_cursor_outline_and_color_palettes(machine: Machine):
    tt, color_tt, _, _ = machine
    glyf = tt["glyf"]
    for name, dx in (("tty.cursor", 0), ("tty.cursor_after", PITCH)):
        glyph = glyf[name]
        assert (glyph.xMin, glyph.yMin, glyph.xMax, glyph.yMax) == (40 + dx, -325, 560 + dx, -165)
        assert tt["hmtx"][name][0] == 0
        all_layers = color_layers(color_tt)
        layers = all_layers[name]
        assert len(layers) == 1
        # Use a plain non-COLR component layer so Firefox macOS respects dark palettes.
        assert layers[0].name != name and layers[0].name not in all_layers
        assert layers[0].colorID == Color.CURSOR
    assert color_layers(color_tt)[INK + "dollar"][0].colorID == Color.SUCCESS
    palettes = color_tt["CPAL"].palettes
    assert len(palettes) == 2
    for index, expected in enumerate(PALETTES):
        r, g, b, a = expected[Color.CURSOR]
        entry = palettes[index][Color.CURSOR]
        assert (entry.red, entry.green, entry.blue, entry.alpha) == (
            round(r * 255),
            round(g * 255),
            round(b * 255),
            round(a * 255),
        )


def test_cv01_blinks_cursor_without_altering_text(machine: Machine):
    assert cursors(machine, "$", {"cv01": True}) == []
    assert cursors(machine, "$echo hi;calc 3", {"cv01": True}) == []
    assert cursors(machine, "$echo he\ue000llo;pwd;", {"cv01": True}) == []
    assert cursors(machine, "$echo hi\ue000;pwd;", {"cv01": True}) == []
    assert cursors(machine, "$echo hi;", {"calt": False, "cv01": True}) == []
    assert cursors(machine, "$echo hi;", {"ss01": True, "cv01": True}) == []
    # Screen text and cell layout stay identical when cv01 hides the cursor.
    mono_tt, _, mono_hb, _ = machine
    from tests.support.fonts import glyph_run

    program = "$echo he\ue000llo;pwd;"
    shown = [
        (mono_tt.getGlyphName(gid), x_adv, dx, dy)
        for gid, _, x_adv, _, dx, dy in glyph_run(mono_hb, program)
        if mono_tt.getGlyphName(gid).startswith(INK)
    ]
    hidden = [
        (mono_tt.getGlyphName(gid), x_adv, dx, dy)
        for gid, _, x_adv, _, dx, dy in glyph_run(mono_hb, program, {"cv01": True})
        if mono_tt.getGlyphName(gid).startswith(INK)
    ]
    assert hidden == shown


def test_layer2_explicit_caret_positions(machine: Machine):
    program = "$echo he\ue000llo;pwd;"
    assert screen(machine, program) == screen(machine, "$echo hello;pwd;")
    assert cursors(machine, program) == [(0, 9)]

    assert cursors(machine, "$\ue000echo hi;") == [(0, 2)]
    assert cursors(machine, "$echo hi;\ue000pwd;") == [(2, 2)]
    assert screen(machine, "$echo hi;\ue000pwd;") == screen(machine, "$echo hi;pwd;")
    assert cursors(machine, "$echo hi\ue000;pwd;") == [(0, 9)]
    assert cursors(machine, "$echo hi\ue000") == [(0, 9)]
    assert cursors(machine, "$echo hi;\ue000") == [(2, 2)]
    assert cursors(machine, "$\ue000") == [(0, 2)]

    # Mid-wrap on a streamed command places the cursor directly under the wrapped char.
    wrapped = "$qr " + "a" * 43 + "\ue000bc"
    assert cursors(machine, wrapped) == [(1, 2)]
    assert screen(machine, wrapped) == screen(machine, "$qr " + "a" * 43 + "bc")

    # A completed 46-character command keeps its row layout without spuriously wrapping.
    full = "$echo " + "x" * 41
    assert screen(machine, full + "\ue000;pwd;") == screen(machine, full + ";pwd;")
    assert cursors(machine, full + "\ue000;pwd;") == [(0, 48)]


def test_layer2_caret_hidden_and_disabled_contexts(machine: Machine):
    # Scrolled-out history and ignored commands after exit show no cursor.
    assert cursors(machine, "$write f sav\ue000ed;" + "pwd;" * 7 + "cat f;") == []
    assert cursors(machine, "$echo before;exit;echo ign\ue000ored;") == []
    assert cursors(machine, "$echo he\ue000llo;", {"ss01": True}, allow_caret=True) == []
    assert cursors(machine, "$echo he\ue000llo;", {"calt": False}, allow_caret=True) == []

    # Plain text and shutdown keep original advance width and emit no visible cursor.
    plain = shape(machine, "hel\ue000lo")
    assert not any(name in ("tty.cursor", "tty.cursor_after") for name, *_ in plain)
    assert sum(advance for _, _, _, advance, _ in plain) == 5 * PITCH

    shutdown = "$vga;echo $\ue000~;bye;ls;"
    stopped = shape(machine, shutdown)
    assert not any(name in ("tty.cursor", "tty.cursor_after") for name, *_ in stopped)
    assert sum(advance for _, _, _, advance, _ in stopped) == (len(shutdown) - 1) * PITCH

    # HIST truncation drops a caret in the truncated suffix.
    truncated = replay(machine, "$echo one;echo t\ue000wo;", position=1)
    assert not any(name == "tty.caret" for name, *_ in truncated)
    assert len([name for name, *_ in truncated if name in ("tty.cursor", "tty.cursor_after")]) == 1
