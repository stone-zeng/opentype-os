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
    assert columns[0] == (20400, -6100)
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
    calt_rows, _ = screen(machine, text)
    assert calt_rows == [text]
    compact = shape(machine, text, {"calt": False})
    assert not any(name.startswith("tty.") for name, *_ in compact)
    assert sum(advance for _, _, _, advance, _ in compact) == len(text) * PITCH


def test_shutdown_wraps_at_32_columns(machine: Machine):
    text = "$echo " + "a" * 50 + ";bye;"
    rows, _ = screen(machine, text)
    assert rows == [text[:32], text[32:]]
    assert cursors(machine, text) == []
    assert cursors(machine, text, {"calt": False}) == []
    compact = shape(machine, text, {"calt": False})
    assert sum(advance for _, _, _, advance, _ in compact) == len(text) * PITCH

    # 4 lines (100 chars) and clipping beyond 24 lines (768 chars).
    four = "$echo " + "b" * 89 + ";bye;"
    assert len(four) == 100
    assert screen(machine, four)[0] == [four[i : i + 32] for i in range(0, len(four), 32)]

    huge = "$" + "c" * 794 + ";bye;"
    assert len(huge) == 800
    huge_rows, _ = screen(machine, huge)
    assert len(huge_rows) == 24
    assert huge_rows[-1] == huge[-32:]

    # Layer 2 caret works inside wrapped bye; text without affecting calt: False.
    # Debugger views (ss01) stay inactive on powered-off bye; lines.
    edited = "$echo " + "d" * 30 + "\u034fef;bye;"
    assert cursors(machine, edited) == [(1, 4)]
    assert screen(machine, edited) == screen(machine, edited.replace("\u034f", ""))
    assert cursors(machine, edited, {"calt": False}, allow_caret=True) == []
    assert cursors(machine, edited, {"ss01": True}) == [(1, 4)]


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
        "> FS   ls;write f hi;cat f;",
        "> Run  calc 3 + 2;llm hi;qr hi;",
        "> View vga;qc h0;chrome x.com;",
        "> Font new A;show;ocr;game bow;",
    ]
    assert all(len(row) <= 32 for row in help_rows)
    assert screen(machine, "$help;")[0] == [*help_rows, "$"]
    assert screen(machine, "$help;help;")[0] == [*help_rows, *help_rows, "$"]
    assert screen(machine, "$help;cls;help;pwd;")[0] == [*help_rows, "$ pwd", "> /", "$"]


def test_long_result_short_results(machine: Machine):
    names = [ch * 8 for ch in "abcde"]
    setup = "".join(f"write {name} A;" for name in names)
    rows, _ = screen(machine, f"${setup}cls;pwd;ls;pwd;")
    assert rows[:3] == ["$ pwd", "> /", "$ ls"]
    full_reply = "> sh bf " + " ".join(names) + " "
    assert rows[3] == full_reply[:32]
    assert rows[4] == "  " + full_reply[32:]
    assert rows[5:] == ["$ pwd", "> /", "$"]


def test_history_scrolls_clearing_files(machine: Machine):
    rows, _ = screen(machine, "$write f saved;" + "pwd;" * 7 + "cat f;")
    assert rows == [
        "$ write f saved",
        "> OK",
        *(["$ pwd", "> /"] * 7),
        "$ cat f",
        "> saved",
        "$",
    ]
    overflow, _ = screen(machine, "$write f saved;" + "pwd;" * 11 + "cat f;")
    assert len(overflow) == 24
    assert overflow == ["> /", *(["$ pwd", "> /"] * 10), "$ cat f", "> saved", "$"]


def test_history_many_keeps_live_prompt(machine: Machine):
    rows, _ = screen(machine, "$write p OOOOOOOH;run p;" + "pwd;" * 5)
    assert rows == [
        "$ write p OOOOOOOH",
        "> OK",
        "$ run p",
        *(["> 00000000"] * 7),
        *(["$ pwd", "> /"] * 5),
        "$",
    ]


def test_excess_input_diagnostic(machine: Machine):
    rows, _ = screen(machine, "$echo " + "x" * 50 + ";pwd;")
    assert rows == [
        "$ echo " + "x" * 25,
        "  " + "x" * 25,
        "> ERR",
        "$ pwd",
        "> /",
        "$",
    ]


def test_range_fault_follows_failed_cmd(machine: Machine):
    result = shape(machine, "$pwd;vga 300 2 5;pwd;")
    assert [(x, y) for name, x, y, *_ in result if name == INK + "invalid"] == [
        (2 * PITCH, -3 * LEADING)
    ]
    assert not any(name == "invalid" for name, *_ in result)


def test_open_pixel_use_origin_chart(machine: Machine):
    result = shape(machine, "$vga 5 5 255;")
    assert [(x, y) for name, x, y, *_ in result if name == "pixel_255"] == [
        (20400 + 5 * 50, 650 - 6 * 50)
    ]


def test_multi_page_last_rows_visible(machine: Machine):
    program = "$write p " + "O" * 18 + "H;run p;pwd;"
    rows, _ = screen(machine, program)
    assert rows == [
        "$ write p " + "O" * 18 + "H",
        "> OK",
        "$ run p",
        *(["> 00000000"] * 18),
        "$ pwd",
        "> /",
        "$",
    ]


def test_layer1_live_end_cursor(machine: Machine):
    assert cursors(machine, "$") == [(0, 2)]
    assert cursors(machine, "$echo hi;") == [(2, 2)]
    assert cursors(machine, "$echo hi;calc 3") == [(2, 8)]
    assert cursors(machine, "$echo " + "a" * 28) == [(1, 5)]
    assert cursors(machine, "$qr " + "a" * 60) == [(2, 5)]
    assert cursors(machine, "$chrome " + "a" * 86) == [(3, 5)]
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
    assert cursors(machine, "$echo he\u034fllo;pwd;", {"cv01": True}) == []
    assert cursors(machine, "$echo hi\u034f;pwd;", {"cv01": True}) == []
    assert cursors(machine, "$echo hi;", {"calt": False, "cv01": True}) == []
    assert cursors(machine, "$echo hi;", {"ss01": True, "cv01": True}) == []
    # Screen text and cell layout stay identical when cv01 hides the cursor.
    mono_tt, _, mono_hb, _ = machine
    from tests.support.fonts import glyph_run

    program = "$echo he\u034fllo;pwd;"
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
    program = "$echo he\u034fllo;pwd;"
    assert screen(machine, program) == screen(machine, "$echo hello;pwd;")
    assert cursors(machine, program) == [(0, 9)]

    assert cursors(machine, "$\u034fecho hi;") == [(0, 2)]
    assert cursors(machine, "$echo hi;\u034fpwd;") == [(2, 2)]
    assert screen(machine, "$echo hi;\u034fpwd;") == screen(machine, "$echo hi;pwd;")
    assert cursors(machine, "$echo hi\u034f;pwd;") == [(0, 9)]
    assert cursors(machine, "$echo hi\u034f") == [(0, 9)]
    assert cursors(machine, "$echo hi;\u034f") == [(2, 2)]
    assert cursors(machine, "$\u034f") == [(0, 2)]

    # Mid-wrap on any wrapped command places the cursor directly under the wrapped char.
    wrapped = "$qr " + "a" * 27 + "\u034fbc"
    assert cursors(machine, wrapped) == [(1, 2)]
    assert screen(machine, wrapped) == screen(machine, "$qr " + "a" * 27 + "bc")

    # A completed 30-character command keeps its row layout without spuriously wrapping.
    full = "$echo " + "x" * 25
    assert screen(machine, full + "\u034f;pwd;") == screen(machine, full + ";pwd;")
    assert cursors(machine, full + "\u034f;pwd;") == [(0, 32)]


def test_layer2_caret_hidden_and_disabled_contexts(machine: Machine):
    # Scrolled-out history and ignored commands after exit show no cursor.
    assert cursors(machine, "$write f sav\u034fed;" + "pwd;" * 15 + "cat f;") == []
    assert cursors(machine, "$echo before;exit;echo ign\u034fored;") == []
    assert cursors(machine, "$echo he\u034fllo;", {"ss01": True}, allow_caret=True) == []
    assert cursors(machine, "$echo he\u034fllo;", {"calt": False}, allow_caret=True) == []

    # Plain text keeps original advance width and emits no visible cursor.
    plain = shape(machine, "hel\u034flo")
    assert not any(name in ("tty.cursor", "tty.cursor_after") for name, *_ in plain)
    assert sum(advance for _, _, _, advance, _ in plain) == 5 * PITCH

    # HIST truncation drops a caret in the truncated suffix.
    truncated = replay(machine, "$echo one;echo t\u034fwo;", position=1)
    assert not any(name == "tty.caret" for name, *_ in truncated)
    assert len([name for name, *_ in truncated if name in ("tty.cursor", "tty.cursor_after")]) == 1


def test_consecutive_semicolons_fill_without_shrinking(machine: Machine):
    base = "$help;llm what is opentype os;chrome about:help;"
    initial, _ = screen(machine, base)
    assert len(initial) == 10
    previous = initial
    for count in range(1, 18):
        rows, _ = screen(machine, base + ";" * count)
        expected_len = min(24, len(initial) + count)
        assert len(rows) == expected_len
        assert len(rows) >= len(previous)
        if len(previous) < 24:
            assert rows == [*previous, "$"]
        else:
            assert rows == [*previous[1:], "$"]
        previous = rows


def test_empty_and_silent_commands_fill_24_rows(machine: Machine):
    for count in (8, 16, 20, 22, 24):
        rows, _ = screen(machine, "$echo hi;" + ";" * count)
        expected = [*(["$ echo hi", "> hi"] + ["$"] * count)[-23:], "$"]
        assert rows == expected
        assert len(rows) == min(24, 3 + count)

    assert screen(machine, "$" + ";" * 24)[0] == ["$"] * 24
    assert screen(machine, "$" + ";" * 23 + "exit;")[0] == ["$"] * 23 + ["$ exit"]
    assert screen(machine, "$write p H;" + "run p;" * 10)[0] == [
        "$ write p H",
        "> OK",
        *(["$ run p"] * 10),
        "$",
    ]
    assert screen(machine, "$help;cls;" + ";" * 24)[0] == ["$"] * 24


def test_orthogonal_input_output_line_pairing(machine: Machine):
    # (2 input, 0 output): empty wrapped command followed by pwd.
    assert screen(machine, "$" + " " * 35 + ";pwd;")[0] == [
        "$" + " " * 31,
        " " * 7,
        "$ pwd",
        "> /",
        "$",
    ]

    # (2 input, 1 output): wrapped echo.
    text2 = "a" * 30
    assert screen(machine, f"$echo {text2};pwd;")[0] == [
        f"$ echo {text2[:25]}",
        f"  {text2[25:]}",
        "> ERR" if len(f"echo {text2}") > 39 else f"> {text2}",
        "$ pwd",
        "> /",
        "$",
    ]

    # (2 input, 2 output): echo of 34 chars yields 2-line input and 2-line output.
    text34 = "b" * 34
    assert screen(machine, f"$echo {text34};pwd;")[0] == [
        f"$ echo {text34[:25]}",
        f"  {text34[25:]}",
        f"> {text34[:30]}",
        f"  {text34[30:]}",
        "$ pwd",
        "> /",
        "$",
    ]

    # (3 input, 1 output): streamed 3-line qr command.
    qr70 = "q" * 70
    assert screen(machine, f"$qr {qr70};pwd;")[0] == [
        f"$ qr {qr70[:27]}",
        f"  {qr70[27:57]}",
        f"  {qr70[57:]}",
        "> OK",
        "$ pwd",
        "> /",
        "$",
    ]

    # (4 input, 1 output): streamed 4-line chrome command.
    url88 = "c" * 88
    assert screen(machine, f"$chrome {url88};pwd;")[0] == [
        f"$ chrome {url88[:23]}",
        f"  {url88[23:53]}",
        f"  {url88[53:83]}",
        f"  {url88[83:]}",
        "> 404 Not Found",
        "$ pwd",
        "> /",
        "$",
    ]

    # (2 input, 5 output): long ord produces multi-line output after a 2-line input.
    ord_in = "x" * 28
    ord_rows, _ = screen(machine, f"$ord {ord_in};pwd;")
    expected_ord = " ".join(["U+0078"] * len(ord_in))
    chunks = [expected_ord[i : i + 30] for i in range(0, len(expected_ord), 30)]
    assert ord_rows == [
        f"$ ord {ord_in[:26]}",
        f"  {ord_in[26:]}",
        f"> {chunks[0]}",
        *["  " + chunk for chunk in chunks[1:]],
        "$ pwd",
        "> /",
        "$",
    ]

    # (5+ input clipped to 4 lines): extra input beyond 120 chars does not overrun output.
    huge = "z" * 130
    assert screen(machine, f"$echo {huge};pwd;")[0] == [
        f"$ echo {huge[:25]}",
        f"  {huge[25:55]}",
        f"  {huge[55:85]}",
        f"  {huge[85:115]}",
        "> ERR",
        "$ pwd",
        "> /",
        "$",
    ]


def test_mixed_multiline_scrolling_past_24_rows(machine: Machine):
    # Mix 2-line echo, 3-line qr, 4-line chrome, and short commands past 24 rows.
    prog = (
        "$help;"
        + f"echo {'a' * 34};"
        + f"qr {'b' * 70};"
        + f"chrome {'c' * 88};"
        + "pwd;" * 6
        + "cat missing;"
    )
    rows, _ = screen(machine, prog)
    assert len(rows) == 24
    assert rows[-3:] == ["$ cat missing", "> NOT FOUND", "$"]
    assert "$ pwd" in rows
    assert "> 404 Not Found" in rows


def semicolons(machine: Machine, text: str, features: dict[str, bool] | None = None) -> list[tuple[int, int]]:
    """Return normalized (row, col) positions of visible semicolon markers."""
    result = []
    for name, x, y, advance, y_advance in shape(machine, text, features):
        if name in ("tty.semi", "tty.semi_empty"):
            assert advance == y_advance == 0
            assert x % PITCH == y % LEADING == 0
            result.append((-y // LEADING, x // PITCH))
    return result


def test_semicolon_end_markers(machine: Machine):
    # Non-empty submitted commands place ';' right after the last char; live prompt has none.
    program = "$help;llm hi;pwd;"
    rows, _ = screen(machine, program)
    assert semicolons(machine, program) == [
        (0, len(rows[0])),
        (5, len(rows[5])),
        (7, len(rows[7])),
    ]

    # Full 30-character command places ';' at column 32 without wrapping.
    full = "$echo " + "x" * 25
    assert screen(machine, full + ";pwd;") == screen(machine, full + "\u034f;pwd;")
    assert semicolons(machine, full + ";pwd;") == [(0, 32), (2, 5)]
    assert cursors(machine, full + "\u034f;pwd;") == [(0, 32)]

    # Empty submitted command renders ';' at col 2 under the cursor.
    empty = "$echo hi;;pwd;"
    assert semicolons(machine, empty) == [(0, 9), (2, 2), (3, 5)]
    assert cursors(machine, "$echo hi;\u034f;pwd;") == [(2, 2)]
    assert semicolons(machine, "$echo hi;\u034f;pwd;") == [(0, 9), (2, 2), (3, 5)]

    # Ignored commands after exit and scrolled-out history show no ';' marker.
    assert semicolons(machine, "$echo before;exit;echo ignored;") == [(0, 13), (2, 6)]
    assert semicolons(machine, "$exit;;pwd;") == [(0, 6)]

    # Plain text and calt: False keep original shaping; cv01 only blinks the cursor.
    assert semicolons(machine, "ordinary text;") == []
    assert semicolons(machine, "$echo hi;", {"calt": False}) == []
    assert semicolons(machine, "$echo hi;", {"cv01": True}) == [(0, 9)]

    # Both semicolon markers use a plain non-COLR component layer in Color.SEPARATOR.
    _, color_tt, _, _ = machine
    all_layers = color_layers(color_tt)
    for name in ("tty.semi", "tty.semi_empty"):
        layers = all_layers[name]
        assert len(layers) == 1
        assert layers[0].name != name and layers[0].name not in all_layers
        assert layers[0].colorID == Color.SEPARATOR


def test_debugger_views_keep_48_column_width(machine: Machine):
    for view in ("ss01", "ss02", "ss03", "ss04", "ss05"):
        result = shape(machine, "$echo hi;", {view: True})
        assert sum(advance for _, _, _, advance, _ in result) == 48 * PITCH
