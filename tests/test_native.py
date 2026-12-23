"""Run Native programs through HarfBuzz and inspect the rendered glyphs."""

from pathlib import Path

import pytest
import uharfbuzz as hb
from fontTools.ttLib import TTFont

FONT = Path(__file__).resolve().parent.parent / "build" / "opentype-os.ttf"


@pytest.fixture(scope="module")
def machine_font() -> tuple[bytes, list[str]]:
    font = TTFont(FONT)
    glyphs = font.getGlyphOrder()
    font.close()
    return FONT.read_bytes(), glyphs


def run_machine(text: str, machine_font: tuple[bytes, list[str]]) -> str:
    data, glyph_order = machine_font
    font = hb.Font(hb.Face(data))  # type: ignore
    buffer = hb.Buffer()  # type: ignore
    buffer.add_str(text)
    buffer.guess_segment_properties()
    hb.shape(font, buffer)  # type: ignore
    output = []
    markers = {
        "separator": " | ",
        "waiting": "[IPC WAIT] ",
        "full": "[OUTPUT LIMIT] ",
        "watchdog": "[CPU LIMIT] ",
        "errorB": "[RANGE] ",
        "invalid": "[RANGE] ",
        "more": "[LIMIT] ",
        "overrun": "[SHAPING LIMIT]",
    }
    for info in buffer.glyph_infos:
        name = glyph_order[info.codepoint]
        if name.startswith("dout"):
            output.append(chr(int(name[4:])))
        elif name.startswith("value"):
            output.append(f"{int(name[5:]):02X}")
        elif name in markers:
            output.append(markers[name])
    return "".join(output)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("~echo hello;", "hello"),
        ("~write f hi;cat f;", "OK | hi"),
        ("~write f hi;rm f;cat f;", "OK | OK | NOT FOUND"),
        ("~mkdir d;cd d;pwd;cd /;pwd;", "OK | OK | /d | OK | /"),
        ("~write p -OH;run p;", "OK | FFFFFFFF"),
        ("~write p +OH;run p;", "OK | 00000001"),
        ("~write p +DDDDDDDDOH;run p;", "OK | 00000100"),
        ("~run sh;ls;exit;echo hi;", "sh  | hi"),
        ("~write p ?OH;run p;write q -!H;exec q;", "OK | OK | FFFFFFFF"),
        ('~write e [^9A"l$H;run e;ls;ll;', "OK | ERR | sh e "),
    ],
)
def test_native_execution(text: str, expected: str, machine_font: tuple[bytes, list[str]]) -> None:
    assert run_machine(text, machine_font) == expected


def test_each_shaping_run_starts_from_initial_disk(machine_font: tuple[bytes, list[str]]) -> None:
    assert run_machine("~write f hi;cat f;", machine_font) == "OK | hi"
    assert run_machine("~cat f;", machine_font) == "NOT FOUND"


@pytest.mark.parametrize("text", ["hello", 'print("hi")', "x~echo hi;"])
def test_plain_text_does_not_start_machine(
    text: str, machine_font: tuple[bytes, list[str]]
) -> None:
    data, glyph_order = machine_font
    font = hb.Font(hb.Face(data))  # type: ignore
    buffer = hb.Buffer()  # type: ignore
    buffer.add_str(text)
    buffer.guess_segment_properties()
    hb.shape(font, buffer)  # type: ignore
    names = [glyph_order[info.codepoint] for info in buffer.glyph_infos]
    assert "divider" not in names
    rendered = "".join(chr(int(name[7:]) or 59) for name in names if name.startswith("literal"))
    assert rendered == text
