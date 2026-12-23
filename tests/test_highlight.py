"""Check input highlighting after shaping and its monochrome fallback."""

from collections.abc import Iterator
from pathlib import Path

import pytest
import uharfbuzz as hb
from fontTools.ttLib import TTFont

FONT = Path(__file__).resolve().parent.parent / "build" / "opentype-os-colr.ttf"


@pytest.fixture(scope="module")
def font() -> Iterator[TTFont]:
    with TTFont(FONT) as result:
        yield result


def shaped(text: str, font: TTFont) -> list[tuple[str, int]]:
    hb_font = hb.Font(hb.Face(FONT.read_bytes()))  # type: ignore
    buffer = hb.Buffer()  # type: ignore
    buffer.add_str(text)
    buffer.guess_segment_properties()
    hb.shape(hb_font, buffer)  # type: ignore
    return [
        (font.getGlyphName(info.codepoint), position.x_advance)
        for info, position in zip(buffer.glyph_infos, buffer.glyph_positions, strict=True)
    ]


@pytest.mark.parametrize(
    ("text", "runs"),
    [
        ("~add 3 -2;", [("add", 1), (" ", None), ("3", 2), (" ", None), ("-2", 2), (";", 0)]),
        ("~add", [("add", 1)]),
        ("~addx 3 4;", [("addx 3 4", None), (";", 0)]),
        ("~add 1 x;", [("add", 1), (" ", None), ("1", 2), (" x", None), (";", 0)]),
        (
            "~echo 12;add 3 4;",
            [
                ("echo", 1),
                (" ", None),
                ("12", 4),
                (";", 0),
                ("add", 1),
                (" ", None),
                ("3", 2),
                (" ", None),
                ("4", 2),
                (";", 0),
            ],
        ),
        (
            "~write f hi there;cat f;",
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
            '~write e [^YG"u$H;run e;mul 13 12;',
            [
                ("write", 1),
                (" ", None),
                ("e", 3),
                (" ", None),
                ('[^YG"u$H', 4),
                (";", 0),
                ("run", 1),
                (" ", None),
                ("e", 3),
                (";", 0),
                ("mul", 1),
                (" ", None),
                ("13", 2),
                (" ", None),
                ("12", 2),
                (";", 0),
            ],
        ),
    ],
)
def test_input_roles_and_outlines(
    text: str, runs: list[tuple[str, int | None]], font: TTFont
) -> None:
    glyphs = shaped(text, font)
    names = [name for name, _ in glyphs]
    start, end = names.index("prompt") + 1, names.index("divider")
    visible = [(name, advance) for name, advance in glyphs[start:end] if advance]
    expected = [(char, role) for part, role in runs for char in part]
    assert len(visible) == len(expected)
    colr = font["COLR"].ColorLayers
    glyf = font["glyf"]
    for (name, advance), (char, role) in zip(visible, expected, strict=True):
        assert advance == 600
        layers = colr.get(name)
        assert (layers[0].colorID if layers else None) == role
        original = "literal" + str(ord(char) if char != ";" else 0)
        assert glyf[name].getCoordinates(glyf) == glyf[original].getCoordinates(glyf)


@pytest.mark.parametrize(
    "command",
    [
        "ls",
        "pwd",
        "cd",
        "mkdir",
        "write",
        "cat",
        "rm",
        "echo",
        "run",
        "exec",
        "help",
        "exit",
        "add",
        "sub",
        "mul",
    ],
)
def test_command_names_are_highlighted(command: str, font: TTFont) -> None:
    names = [name for name, advance in shaped(f"~{command};", font) if advance]
    start, end = names.index("prompt") + 1, names.index("input_separator")
    assert len(names[start:end]) == len(command)
    assert all(font["COLR"].ColorLayers[name][0].colorID == 1 for name in names[start:end])


@pytest.mark.parametrize("text", ["add 3 4;", "x~echo 12;", " ~add 3 4;", "plain;echo hi;"])
def test_plain_text_has_no_highlight(text: str, font: TTFont) -> None:
    glyphs = shaped(text, font)
    names = [name for name, _ in glyphs]
    assert "prompt" not in names
    assert not (set(names) & set(font["COLR"].ColorLayers))
    assert sum(advance for _, advance in glyphs) == 600 * len(text)
