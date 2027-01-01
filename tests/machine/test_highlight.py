"""Check input and output highlighting after shaping."""

import pytest

from src.font.color import Color
from src.font.ot import Assembler
from src.machine.highlight import highlight_input
from src.machine.isa import BASE, addr
from src.machine.shell import assemble
from tests.support.fonts import GSUBFont, Machine, color_layers, glyph_run
from tests.support.terminal import screen

shell = assemble()
MULTIPLY = addr(BASE + shell.labels["multiply"])
OK_EMIT = addr(BASE + shell.code.index("E", shell.labels["ok"]))


def shaped(text: str, machine: Machine) -> list[tuple[str, int]]:
    """Return the compact color font run, including zero-width delimiters."""
    _, tt, _, font = machine
    return [
        (tt.getGlyphName(gid), advance)
        for gid, _, advance, *_ in glyph_run(font, text, {"calt": False})
    ]


@pytest.mark.parametrize(
    ("text", "runs"),
    [
        (
            "$calc 3 + -2;",
            [
                ("calc", 1),
                (" ", None),
                ("3", 2),
                (" ", None),
                ("+", 2),
                (" ", None),
                ("-2", 2),
                (";", 0),
            ],
        ),
        (
            "$calc -7 / 2;",
            [
                ("calc", 1),
                (" ", None),
                ("-7", 2),
                (" ", None),
                ("/", 2),
                (" ", None),
                ("2", 2),
                (";", 0),
            ],
        ),
        ("$calc", [("calc", 1)]),
        ("$  calc", [("  ", None), ("calc", 1)]),
        ("$calcx 3 + 4;", [("calcx 3 + 4", None), (";", 0)]),
        (
            "$calc 1 + x;",
            [("calc", 1), (" ", None), ("1", 2), (" ", None), ("+", 2), (" x", None), (";", 0)],
        ),
        (
            "  $  calc 3 + 2 ;  calc 8 - 5;",
            [
                ("  ", None),
                ("calc", 1),
                (" ", None),
                ("3", 2),
                (" ", None),
                ("+", 2),
                (" ", None),
                ("2", 2),
                (" ", None),
                (";", 0),
                ("  ", None),
                ("calc", 1),
                (" ", None),
                ("8", 2),
                (" ", None),
                ("-", 2),
                (" ", None),
                ("5", 2),
                (";", 0),
            ],
        ),
        ("$  echo hi  ;", [("  ", None), ("echo", 1), (" ", None), ("hi  ", 4), (";", 0)]),
        ("$qr a b;", [("qr", 1), (" ", None), ("a b", 4), (";", 0)]),
        ("$chrome html:A&amp;B;", [("chrome", 1), (" ", None), ("html:A&amp;B", 4), (";", 0)]),
        (
            "$game radar 42;",
            [("game", 1), (" ", None), ("radar", 3), (" ", None), ("42", 2), (";", 0)],
        ),
        ("$game bow 42;", [("game", 1), (" ", None), ("bow", 3), (" ", None), ("42", 2), (";", 0)]),
        ("$game radar;", [("game", 1), (" ", None), ("radar", 3), (";", 0)]),
        (
            "$game custom 99;",
            [("game", 1), (" ", None), ("custom", 3), (" ", None), ("99", 2), (";", 0)],
        ),
        (
            "$axis FLIP 0 100 50;",
            [
                ("axis", 1),
                (" ", None),
                ("FLIP", 3),
                (" ", None),
                ("0", 2),
                (" ", None),
                ("100", 2),
                (" ", None),
                ("50", 2),
                (";", 0),
            ],
        ),
        (
            "$axis wght -100 +400 700;",
            [
                ("axis", 1),
                (" ", None),
                ("wght", 3),
                (" ", None),
                ("-100", 2),
                (" ", None),
                ("+400", 2),
                (" ", None),
                ("700", 2),
                (";", 0),
            ],
        ),
        ("$axis FLIP;", [("axis", 1), (" ", None), ("FLIP", 3), (";", 0)]),
        ("$play pixel;", [("play", 1), (" ", None), ("pixel", 3), (";", 0)]),
        ("$play vector;", [("play", 1), (" ", None), ("vector", 3), (";", 0)]),
        ("$play bad-apple;", [("play", 1), (" ", None), ("bad-apple", 3), (";", 0)]),
        ("$play naiwa;", [("play", 1), (" ", None), ("naiwa", 3), (";", 0)]),
        (
            "$wall 3C42A581a599423c;",
            [("wall", 1), (" ", None), ("3C42A581a599423c", 2), (";", 0)],
        ),
        (
            "$dma 100 120 0066FFFF7e3c1800;",
            [
                ("dma", 1),
                (" ", None),
                ("100", 2),
                (" ", None),
                ("120", 2),
                (" ", None),
                ("0066FFFF7e3c1800", 2),
                (";", 0),
            ],
        ),
        (
            "$chr 41 U+0042 u+43 20 4e2D;",
            [
                ("chr", 1),
                (" ", None),
                ("41", 2),
                (" ", None),
                ("U+0042", 2),
                (" ", None),
                ("u+43", 2),
                (" ", None),
                ("20", 2),
                (" ", None),
                ("4e2D", 2),
                (";", 0),
            ],
        ),
        (
            "$row 3 .#123..#;",
            [
                ("row", 1),
                (" ", None),
                ("3", 2),
                (" ", None),
                (".", 0),
                ("#123", 4),
                ("..", 0),
                ("#", 4),
                (";", 0),
            ],
        ),
        (
            "$map U+2665 H;",
            [("map", 1), (" ", None), ("U+2665", 2), (" ", None), ("H", 3), (";", 0)],
        ),
        (
            "$map 2665 H;",
            [("map", 1), (" ", None), ("2665", 2), (" ", None), ("H", 3), (";", 0)],
        ),
        (
            "$liga -> R;",
            [("liga", 1), (" ", None), ("->", 4), (" ", None), ("R", 3), (";", 0)],
        ),
        (
            "$salt r R;",
            [("salt", 1), (" ", None), ("r", 4), (" ", None), ("R", 3), (";", 0)],
        ),
        (
            "$glyph A 183C66667E666600;type A!;show A;",
            [
                ("glyph", 1),
                (" ", None),
                ("A", 3),
                (" ", None),
                ("183C66667E666600", 2),
                (";", 0),
                ("type", 1),
                (" ", None),
                ("A!", 4),
                (";", 0),
                ("show", 1),
                (" ", None),
                ("A", 3),
                (";", 0),
            ],
        ),
        (
            "$echo 12;calc 3 + 4;",
            [
                ("echo", 1),
                (" ", None),
                ("12", 4),
                (";", 0),
                ("calc", 1),
                (" ", None),
                ("3", 2),
                (" ", None),
                ("+", 2),
                (" ", None),
                ("4", 2),
                (";", 0),
            ],
        ),
        (
            "$bf p hi;",
            [("bf", 1), (" ", None), ("p", 3), (" ", None), ("hi", 4), (";", 0)],
        ),
        (
            "$cc p hex 6*7;",
            [
                ("cc", 1),
                (" ", None),
                ("p", 3),
                (" ", None),
                ("hex", 1),
                (" ", None),
                ("6*7", 2),
                (";", 0),
            ],
        ),
        (
            "$cc hex px x a b",
            [
                ("cc", 1),
                (" ", None),
                ("hex", 3),
                (" ", None),
                ("px", 1),
                (" ", None),
                ("x", 3),
                (" ", None),
                ("a", 3),
                (" ", None),
                ("b", 3),
            ],
        ),
        (
            "$cc p a='A',do{out a,a++}while a<'F';run p;",
            [
                ("cc", 1),
                (" ", None),
                ("p", 3),
                (" ", None),
                ("a", 3),
                ("=", 2),
                ("'A'", 4),
                (",", 0),
                ("do", 1),
                ("{", 0),
                ("out", 1),
                (" ", None),
                ("a", 3),
                (",", 0),
                ("a", 3),
                ("++", 2),
                ("}", 0),
                ("while", 1),
                (" ", None),
                ("a", 3),
                ("<", 2),
                ("'F'", 4),
                (";", 0),
                ("run", 1),
                (" ", None),
                ("p", 3),
                (";", 0),
            ],
        ),
        (
            "$write f hi there;cat f;",
            [
                ("write", 1),
                (" ", None),
                ("f", 3),
                (" ", None),
                ("hi there", 4),
                (";", 0),
                ("cat", 1),
                (" ", None),
                ("f", 3),
                (";", 0),
            ],
        ),
        (
            f'$write e [^{MULTIPLY}"u$H;run e;calc 13 * 12;',
            [
                ("write", 1),
                (" ", None),
                ("e", 3),
                (" ", None),
                (f'[^{MULTIPLY}"u$H', 4),
                (";", 0),
                ("run", 1),
                (" ", None),
                ("e", 3),
                (";", 0),
                ("calc", 1),
                (" ", None),
                ("13", 2),
                (" ", None),
                ("*", 2),
                (" ", None),
                ("12", 2),
                (";", 0),
            ],
        ),
    ],
)
def test_input_roles_and_outlines(
    text: str, runs: list[tuple[str, int | None]], machine: Machine
) -> None:
    color_font = machine[1]
    glyphs = shaped(text, machine)
    names = [name for name, _ in glyphs]
    start, end = names.index("prompt") + 1, names.index("divider")
    visible = [(name, advance) for name, advance in glyphs[start:end] if advance]
    expected = [(char, role) for part, role in runs for char in part]
    assert len(visible) == len(expected)
    colr = color_layers(color_font)
    glyf = color_font["glyf"]
    for (name, advance), (char, role) in zip(visible, expected, strict=True):
        assert advance == 600
        layers = colr.get(name)
        assert (layers[0].colorID if layers else None) == role
        original = (
            f"command_{ord(char)}"
            if role == Color.COMMAND
            else "literal" + str(ord(char) if char != ";" else 0)
        )
        assert glyf[name].getCoordinates(glyf) == glyf[original].getCoordinates(glyf)


def test_cc_terminal_cells(machine: Machine) -> None:
    rows, _ = screen(machine, "$cc p x=4,if x!=0{hex x/2};run p;")
    assert rows == ["$ cc p x=4,if x!=0{hex x/2}", "> OK", "$ run p", "> 00000002", "$"]


@pytest.mark.parametrize(
    "command",
    [
        "ls",
        "pwd",
        "cd",
        "cc",
        "mkdir",
        "write",
        "cat",
        "rm",
        "echo",
        "run",
        "exec",
        "bf",
        "help",
        "exit",
        "bye",
        "cls",
        "game",
        "play",
        "chrome",
        "calc",
    ],
)
def test_command_names_are_highlighted(command: str, machine: Machine):
    color_font = machine[1]
    names = [name for name, advance in shaped(f"${command};", machine) if advance]
    start, end = names.index("prompt") + 1, names.index("input_separator")
    assert len(names[start:end]) == len(command)
    assert all(color_layers(color_font)[name][0].colorID == 1 for name in names[start:end])


@pytest.mark.parametrize("text", ["calc 3 + 4;", "x$echo 12;", "  x$calc 3 + 4;", "plain;echo hi;"])
def test_plain_text_has_no_highlight(text: str, machine: Machine):
    color_font = machine[1]
    glyphs = shaped(text, machine)
    names = [name for name, _ in glyphs]
    assert "prompt" not in names
    assert not (set(names) & set(color_layers(color_font)))
    assert sum(advance for _, advance in glyphs) == 600 * len(text)


def test_leading_spaces_prompt_kept(machine: Machine):
    glyphs = shaped("  $ echo hi;", machine)
    visible = [(name, advance) for name, advance in glyphs if advance]
    assert visible[:3] == [("literal32", 600), ("literal32", 600), ("prompt", 600)]


def output_glyphs(text: str, machine: Machine) -> list[tuple[str, int | None]]:
    """Return each visible output glyph and its COLR palette index."""
    color_font = machine[1]
    infos = shaped(text, machine)
    divider = next(i for i, (name, _) in enumerate(infos) if name == "divider")
    result: list[tuple[str, int | None]] = []
    colors = color_layers(color_font)
    glyf = color_font["glyf"]
    for name, advance in infos[divider + 1 :]:
        if not advance:
            continue
        if name.startswith("dout"):
            text = chr(int(name[4:].split(".", 1)[0]))
            original = f"dout{ord(text)}"
        elif name.startswith("value"):
            text = f"{int(name[5:]):02X}"
            original = name
        elif name == "separator":
            text = " | "
            original = name
        else:
            raise AssertionError(f"Unexpected output glyph {name!r}")
        layers = colors.get(name)
        role = layers[0].colorID if layers else None
        assert advance == len(text) * 600
        assert glyf[name].getCoordinates(glyf) == glyf[original].getCoordinates(glyf)
        result.append((text, role))
    return result


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("$echo ERR;calc 1 + x;", [("ERR", None), (" | ", 0), ("ERR", 6)]),
        ("$echo 5;calc 2 + 3;", [("5", None), (" | ", 0), ("5", 2)]),
        (
            "$echo OK;write f OK;cat f;",
            [("OK", None), (" | ", 0), ("OK", 5), (" | ", 0), ("OK", None)],
        ),
        ("$cat missing;", [("NOT FOUND", 6)]),
        (
            "$" + "".join(f"glyph {name} 183C66667E666600;" for name in "ABCDEFGHIJKLMNOPQ"),
            [("OK", 5), (" | ", 0)] * 16 + [("FULL", 6)],
        ),
        ("$run sh;rm sh;", [("BUSY", 6)]),
        ("$calc 3 - 8;", [("-5", 2)]),
        ("$calc 2147483647 + 1;", [("-2147483648", 2)]),
        (
            "$echo 00000001;write p +OH;run p;",
            [("00000001", None), (" | ", 0), ("OK", 5), (" | ", 0), ("00000001", 2)],
        ),
        ('$write p "5EH;run p;', [("OK", 5), (" | ", 0), ("5", None)]),
        ('$write p -E"AEH;run p;', [("OK", 5), (" | ", 0), ("A", None)]),
        (
            '$write p -E"AE#H;run p;echo q;',
            [("OK", 5), (" | ", 0), ("A", None), (" | ", 0), ("q", None)],
        ),
        (f'$write e [^{MULTIPLY}"u$H;run e;calc 13 * 12;', [("OK", 5), (" | ", 0), ("25", 2)]),
        (f'$write e [^{OK_EMIT}"E$H;run e;mkdir d;', [("OK", 5), (" | ", 0), ("OK", 5)]),
        (f'$write e [^{OK_EMIT}"H$H;run e;mkdir d;', [("OK", 5)]),
        ("$calc 1 + 2;echo;", [("3", 2), (" | ", 0)]),
        ("$echo;", []),
    ],
)
def test_output_colors(text: str, expected: list[tuple[str, int | None]], machine: Machine):
    actual = output_glyphs(text, machine)
    expected_chars = [(char, color) for fragment, color in expected for char in fragment]
    actual_chars = [(char, color) for fragment, color in actual for char in fragment]
    assert actual_chars == expected_chars


@pytest.fixture(scope="module")
def highlighter() -> tuple[GSUBFont, dict[str, Color]]:
    assembler = Assembler()
    cmap = {}
    for code in range(32, 127):
        char = chr(code)
        name = f"literal{code}"
        assembler.glyph(name, char, 600, internal=False)
        cmap[char] = name
    for name, char in (("prompt", "$"), ("separator", ";"), ("divider", "")):
        assembler.glyph(name, char, 600, internal=False)
        if char:
            cmap[char] = name
    colors = {}

    def glyph(name: str, char: str) -> str:
        return assembler.glyph(name, char, 600, internal=False)

    highlight_input(assembler, colors, glyph, "separator")
    return GSUBFont(assembler, cmap), colors


@pytest.mark.parametrize(
    ("token", "role"),
    [
        *(
            (word, Color.COMMAND)
            for word in ("hex", "out", "nl", "send", "recv", "px", "if", "while", "do")
        ),
        *((name, Color.FILENAME) for name in "xab"),
        ("0123456789+=++-=--*=!=<>/", Color.NUMBER),
        (",{}", Color.SEPARATOR),
        *((f"'{char}'", Color.TEXT) for char in "Axab0+,{} "),
        *(
            (word, Color.TEXT)
            for word in ("hexx", "apx", "output", "undo", "_if", "x_", "ab", "xyz", "?")
        ),
    ],
)
def test_cc_source_token(
    highlighter: tuple[GSUBFont, dict[str, Color]], token: str, role: Color
) -> None:
    font, colors = highlighter
    prefix = "$cc prog   "
    glyphs, _ = font.shape_text(f"{prefix}{token},x;")
    assert [colors.get(g) for g in glyphs[len(prefix) : -1]] == [
        *([role] * len(token)),
        Color.SEPARATOR,
        Color.FILENAME,
    ]


@pytest.mark.parametrize("command", ["write p", "bf p", "echo"])
def test_cc_tokens_stay_in_source(
    highlighter: tuple[GSUBFont, dict[str, Color]], command: str
) -> None:
    font, colors = highlighter
    prefix = f"$cc p hex x;{command} "
    payload = "px a+=1,if x!=0{out 'b'}"
    glyphs, _ = font.shape_text(f"{prefix}{payload};calc 1+2!=x;")
    start = len(prefix)
    assert [colors.get(g) for g in glyphs[start : start + len(payload)]] == [Color.TEXT] * len(
        payload
    )
    assert [colors.get(g) for g in glyphs[-7:-1]] == [Color.NUMBER] * 3 + [None] * 3


@pytest.mark.parametrize("expression", ["3 * 2", "12 + -3", "+12 - 3", "-7 / 2"])
def test_calc_expression_chars_colored(
    highlighter: tuple[GSUBFont, dict[str, Color]], expression: str
):
    font, colors = highlighter
    glyphs, _ = font.shape_text(f"$calc {expression};")
    # The command prefix and separator retain their own colors.
    for char, glyph in zip(expression, glyphs[6:-1], strict=True):
        assert colors.get(glyph) == (None if char == " " else Color.NUMBER)


def test_calc_punct_other_num_cmds(highlighter: tuple[GSUBFont, dict[str, Color]]):
    font, colors = highlighter
    glyphs, _ = font.shape_text("$vga 1 * 2;")
    assert colors.get(glyphs[7]) is None


@pytest.mark.parametrize("expression", ["(4 + 2)", "4 % 2"])
def test_unsupported_calc_not_colored(
    highlighter: tuple[GSUBFont, dict[str, Color]], expression: str
):
    font, colors = highlighter
    glyphs, _ = font.shape_text(f"$calc {expression};")
    for char, glyph in zip(expression, glyphs[6:-1], strict=True):
        if char in "()%":
            assert colors.get(glyph) is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("$vga 123abc;", [Color.NUMBER] * 3 + [None] * 3),
        ("$axis FLIP abc;", [Color.FILENAME] * 4 + [None] + [None] * 3),
        ("$axis FLIP 12abc;", [Color.FILENAME] * 4 + [None] + [Color.NUMBER] * 2 + [None] * 3),
        ("$game radar xyz;", [Color.FILENAME] * 5 + [None] + [None] * 3),
        ("$wall 3C42 1234;", [Color.NUMBER] * 4 + [None] + [None] * 4),
        ("$glyph A 183C 99;", [Color.FILENAME] + [None] + [Color.NUMBER] * 4 + [None] + [None] * 2),
        ("$row 4 xyz;", [Color.NUMBER] + [None] + [None] * 3),
        ("$chr 41 ZZZ;", [Color.NUMBER] * 2 + [None] + [None] * 3),
        (
            "$map 2665 H extra;",
            [Color.NUMBER] * 4 + [None] + [Color.FILENAME] + [None] + [None] * 5,
        ),
        ("$liga -> R extra;", [Color.TEXT] * 2 + [None] + [Color.FILENAME] + [None] + [None] * 5),
        ("$salt r R extra;", [Color.TEXT] + [None] + [Color.FILENAME] + [None] + [None] * 5),
    ],
)
def test_command_argument_isolation(
    highlighter: tuple[GSUBFont, dict[str, Color]], text: str, expected: list[Color | None]
) -> None:
    font, colors = highlighter
    glyphs, _ = font.shape_text(text)
    arg_start = text.index(" ") + 1
    assert [colors.get(g) for g in glyphs[arg_start:-1]] == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "$row 10 .######.;",
            [Color.NUMBER] * 2 + [None, Color.SEPARATOR] + [Color.TEXT] * 6 + [Color.SEPARATOR],
        ),
        ("$glyph A 183C66667e666600;", [Color.FILENAME, None] + [Color.NUMBER] * 16),
    ],
)
def test_row_and_glyph_edge_cases(
    highlighter: tuple[GSUBFont, dict[str, Color]], text: str, expected: list[Color | None]
) -> None:
    font, colors = highlighter
    glyphs, _ = font.shape_text(text)
    arg_start = text.index(" ") + 1
    assert [colors.get(g) for g in glyphs[arg_start:-1]] == expected
