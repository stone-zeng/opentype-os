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
    hb.shape(font, buffer, {"calt": False})  # type: ignore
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
            output.append(chr(int(name[4:].split(".", 1)[0])))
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


@pytest.mark.parametrize(
    "text",
    [
        "hello",
        'print("hi")',
        "x~echo hi;",
        "  x~echo hi;",
        "addition",
        "multiply",
        "xadd 3 2",
        "add 3 2",
        "sub 2 5",
        "mul 13 12",
        "echo hello",
        "pwd",
    ],
)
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


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("~add 3 2;", "5"),
        ("~sub 2 5;", "-3"),
        ("~mul 13 12;", "156"),
        ("~mul -12 -76;", "912"),
        ("~mul -13 12;", "-156"),
        ("~add +0003 -0002;", "1"),
        ("~add 2147483647 1;", "-2147483648"),
        ("~sub -2147483648 1;", "2147483647"),
        ("~mul -2147483648 1;", "-2147483648"),
        ("~mul 65536 65536;", "0"),
        ("~add 12 34;sub 3 8;mul 7 9;", "46 | -5 | 63"),
        ("~add;", "ERR"),
        ("~add 1;", "ERR"),
        ("~add 1 x;", "ERR"),
        ("~mul 1 2 3;", "ERR"),
        ("~write p ++W_+++uOH;run p;", "OK | 00000005"),
        ("~write p ++W_+++sOH;run p;", "OK | 00000001"),
        ("~write p ++W_+++*OH;run p;", "OK | 00000006"),
    ],
)
def test_arithmetic(text: str, expected: str, machine_font: tuple[bytes, list[str]]) -> None:
    assert run_machine(text, machine_font) == expected


def test_arithmetic_against_integer_reference(machine_font: tuple[bytes, list[str]]) -> None:
    import random

    random_source = random.Random(42)
    operations = {
        "add": lambda a, b: a + b,
        "sub": lambda a, b: a - b,
        "mul": lambda a, b: a * b,
    }
    for name, operation in operations.items():
        for _ in range(15):
            a = random_source.randint(-(1 << 31), (1 << 31) - 1)
            b = random_source.randint(-(1 << 31), (1 << 31) - 1)
            result = operation(a, b) & 0xFFFFFFFF
            signed = result if result < (1 << 31) else result - (1 << 32)
            assert run_machine(f"~{name} {a} {b};", machine_font) == str(signed)


def test_program_can_modify_shell_multiplication(machine_font: tuple[bytes, list[str]]) -> None:
    assert run_machine('~write e [^YG"u$H;run e;mul 13 12;', machine_font) == "OK | 25"


def test_program_can_access_extended_disk_address(machine_font: tuple[bytes, list[str]]) -> None:
    assert run_machine('~write p [^eM"Q$@OH;run p;', machine_font) == "OK | 00000051"


def test_last_rom_byte(machine_font: tuple[bytes, list[str]]) -> None:
    assert run_machine('~write p [^"V"X$@EH;run p;', machine_font) == "OK | X"


def test_extended_user_budget(machine_font: tuple[bytes, list[str]]) -> None:
    # Load 12 and count down in a three-instruction loop. This takes 40
    # instructions total, more than the old 32-instruction watchdog.
    program = '~write loop "<r-`|03OH;run loop;echo finished;'
    assert run_machine(program, machine_font) == "OK | 00000000 | finished"


def test_unterminated_command_waits(machine_font: tuple[bytes, list[str]]) -> None:
    assert run_machine("~echo hello", machine_font) == ""
    assert run_machine("~add 3 2", machine_font) == ""
    assert run_machine("~add 3 2;echo hello", machine_font) == "5"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (" ~echo hello;", "hello"),
        ("  ~   add 3 2  ;  sub 8 5 ;", "5 | 3"),
        ("~ pwd  ;", "/"),
        ("~  ;", ""),
        ("~ mkdir d  ; cd d  ; pwd ;", "OK | OK | /d"),
        ("~ mkdir d ; cd d ; cd   ; pwd ;", "OK | OK | OK | /"),
        ("~ mkdir d ; cd d ; cd /  ; pwd ;", "OK | OK | OK | /"),
        ("~  add 3 2 ;  mul 7 9 ;", "5 | 63"),
        ("~ echo  hello  ;", " hello  "),
        ("~ write f hi  there  ; cat f ;", "OK | hi  there  "),
        ("~write p IEIEH;exec p; X;", "OK |  X"),
        ("~write p IEIEH;exec p;  X;", "OK |   "),
        ("~  add 3 2 ; echo hello", "5"),
    ],
)
def test_spaces_around_command_delimiters(
    text: str, expected: str, machine_font: tuple[bytes, list[str]]
) -> None:
    assert run_machine(text, machine_font) == expected


@pytest.mark.parametrize("prefix", ["é", "\t", "🙂"])
def test_unmapped_prefix_does_not_start_machine(
    prefix: str, machine_font: tuple[bytes, list[str]]
) -> None:
    data, glyph_order = machine_font
    font = hb.Font(hb.Face(data))  # type: ignore
    buffer = hb.Buffer()  # type: ignore
    buffer.add_str(prefix + "~echo hi;")
    buffer.guess_segment_properties()
    hb.shape(font, buffer)  # type: ignore
    assert "divider" not in [glyph_order[info.codepoint] for info in buffer.glyph_infos]
