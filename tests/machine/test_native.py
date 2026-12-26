"""Run native programs through HarfBuzz and inspect the rendered glyphs."""

import pytest

from src.machine.isa import BASE, addr
from src.machine.native import NativeMachine
from src.machine.shell import assemble
from tests.support.fonts import shape_buffer
from tests.support.framebuffer import run as run_framebuffer
from tests.support.terminal import shape


def run_machine(text: str, machine) -> str:
    mono, _, font, _ = machine
    glyph_order = mono.getGlyphOrder()
    buffer = shape_buffer(font, text, {"calt": False})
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
        ("$echo hello;", "hello"),
        ("$echo $~;", "$~"),
        ("$write f hi;cat f;", "OK | hi"),
        ("$write f hi;rm f;cat f;", "OK | OK | NOT FOUND"),
        ("$mkdir d;cd d;pwd;cd /;pwd;", "OK | OK | /d | OK | /"),
        ("$write p -OH;run p;", "OK | FFFFFFFF"),
        ("$write p +OH;run p;", "OK | 00000001"),
        ("$write p +DDDDDDDDOH;run p;", "OK | 00000100"),
        ("$run sh;ls;exit;echo hi;", "sh bf  | hi"),
        ("$write p ?OH;run p;write q -!H;exec q;", "OK | OK | FFFFFFFF"),
    ],
)
def test_native_execution(text: str, expected: str, machine) -> None:
    assert run_machine(text, machine) == expected


def test_each_shaping_run_starts_from_initial_disk(machine) -> None:
    assert run_machine("$write f hi;cat f;", machine) == "OK | hi"
    assert run_machine("$cat f;", machine) == "NOT FOUND"


def test_llm_command_without_model(machine) -> None:
    if "llmStart" in machine[0].getGlyphOrder():
        pytest.skip("font was built with the language model")
    assert run_machine("$llm hello;echo ok;", machine) == "ERR | ok"


@pytest.mark.parametrize(
    "text",
    [
        "hello",
        "~echo hi;",
        "  ~echo hi;",
        'print("hi")',
        "x$echo hi;",
        "  x$echo hi;",
        "addition",
        "multiply",
        "xcalc 3 + 2",
        "echo hello",
        "pwd",
    ],
)
def test_plain_text_does_not_start_machine(text: str, machine) -> None:
    mono, _, font, _ = machine
    glyph_order = mono.getGlyphOrder()
    buffer = shape_buffer(font, text)
    names = [glyph_order[info.codepoint] for info in buffer.glyph_infos]
    assert "divider" not in names
    rendered = "".join(chr(int(name[7:]) or 59) for name in names if name.startswith("literal"))
    assert rendered == text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("$calc 13 + 12;", "25"),
        ("$calc -12 - -76;", "64"),
        ("$calc 1 + 2;", "3"),
        ("$calc 13 * 12;", "156"),
        ("$calc -7 * 9;", "-63"),
        ("$calc +0003 - 0002;", "1"),
        ("$calc 2147483647 + 1;", "-2147483648"),
        ("$calc 13 / 5;", "2"),
        ("$calc -13 / 5;", "-2"),
        ("$calc 13 / -5;", "-2"),
        ("$calc -13 / -5;", "2"),
        ("$calc 0 / -5;", "0"),
        ("$calc 2147483647 / 3;", "715827882"),
        ("$calc -2147483648 / -1;", "-2147483648"),
        ("$calc 1 / 0;", "ERR"),
        ("$calc;", "ERR"),
        ("$calc 1 +;", "ERR"),
        ("$calc 1 + x;", "ERR"),
        ("$calc 1 + 2 3;", "ERR"),
        ("$calc1 + 2;", "ERR"),
        ("$calc 1+ 2;", "ERR"),
        ("$calc 1 +2;", "ERR"),
        ("$write p ++W_+++uOH;run p;", "OK | 00000005"),
        ("$write p ++W_+++sOH;run p;", "OK | 00000001"),
        ("$write p ++W_+++*OH;run p;", "OK | 00000006"),
    ],
)
def test_arithmetic(text: str, expected: str, machine) -> None:
    assert run_machine(text, machine) == expected


@pytest.mark.parametrize(
    ("program", "expected"),
    [
        (r"++W_+++++++++++\!OH", "00000005"),
        (r"+W_-\!OH", "FFFFFFFF"),
        (r"++W_-\!OH", "7FFFFFFF"),
        (r"+++W_-\!OH", "55555555"),
        (r"-W_-\!OH", "00000001"),
        (r"-W_+\!OH", "00000000"),
    ],
)
def test_unsigned_division_instruction(machine, program, expected) -> None:
    assert run_machine(f"$write p {program};run p;", machine) == "OK | " + expected


def test_arithmetic_against_integer_reference(machine) -> None:
    import random

    random_source = random.Random(42)
    for _ in range(15):
        a = random_source.randint(-(1 << 31), (1 << 31) - 1)
        b = random_source.randint(-(1 << 31), (1 << 31) - 1)
        result = (a + b) & 0xFFFFFFFF
        signed = result if result < (1 << 31) else result - (1 << 32)
        assert run_machine(f"$calc {a} + {b};", machine) == str(signed)
        if b:
            quotient = abs(a) // abs(b)
            if (a < 0) != (b < 0):
                quotient = -quotient
            assert run_machine(f"$calc {a} / {b};", machine) == str(quotient)


def test_program_can_modify_shell_dispatch(machine) -> None:
    shell = assemble()
    operand = shell.code.index("=s", shell.labels["prefix_l"]) + 1
    text = f'$write e [^{addr(BASE + operand)}"l$H;run e;ls;ll;'
    assert run_machine(text, machine) == "OK | ERR | sh bf e "


def test_program_can_modify_shell_multiplication(machine) -> None:
    offset = assemble().labels["multiply"]
    text = f'$write e [^{addr(BASE + offset)}"u$H;run e;calc 13 * 12;'
    assert run_machine(text, machine) == "OK | 25"


def test_program_can_access_extended_disk_address(machine) -> None:
    assert run_machine('$write p [^eM"Q$@OH;run p;', machine) == "OK | 00000051"


def test_last_rom_byte(machine) -> None:
    assert run_machine('$write p [^"V"X$@EH;run p;', machine) == "OK | X"


def test_extended_user_budget(machine) -> None:
    # Load 12 and count down in a three-instruction loop. This takes 40
    # instructions total, more than the old 32-instruction watchdog.
    program = '$write loop "<r-`|03OH;run loop;echo finished;'
    assert run_machine(program, machine) == "OK | 00000000 | finished"


def test_unterminated_command_waits(machine) -> None:
    assert run_machine("$echo hello", machine) == ""
    assert run_machine("$calc 3 + 2", machine) == ""
    assert run_machine("$calc 3 + 2;echo hello", machine) == "5"
    assert run_machine("$calc 3 + 2;echo hello;", machine) == "5 | hello"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (" $echo hello;", "hello"),
        ("  $   calc 3 + 2  ;  calc 8 - 5 ;", "5 | 3"),
        ("$ pwd  ;", "/"),
        ("$  ;", ""),
        ("$ mkdir d  ; cd d  ; pwd ;", "OK | OK | /d"),
        ("$ mkdir d ; cd d ; cd   ; pwd ;", "OK | OK | OK | /"),
        ("$ mkdir d ; cd d ; cd /  ; pwd ;", "OK | OK | OK | /"),
        ("$  calc 3 + 2 ;  calc 7 * 9 ;", "5 | 63"),
        ("$ echo  hello  ;", " hello  "),
        ("$ write f hi  there  ; cat f ;", "OK | hi  there  "),
        ("$write p IEIEH;exec p; X;", "OK |  X"),
        ("$write p IEIEH;exec p;  X;", "OK |   "),
        ("$  calc 3 + 2 ; echo hello", "5"),
    ],
)
def test_spaces_around_command_delimiters(text: str, expected: str, machine) -> None:
    assert run_machine(text, machine) == expected


@pytest.mark.parametrize("prefix", ["é", "\t", "🙂"])
def test_unmapped_prefix_does_not_start_machine(prefix: str, machine) -> None:
    mono, _, font, _ = machine
    glyph_order = mono.getGlyphOrder()
    buffer = shape_buffer(font, prefix + "$echo hi;")
    assert "divider" not in [glyph_order[info.codepoint] for info in buffer.glyph_infos]


def test_ram_stores_full_bytes(machine) -> None:
    # Store the low byte of -1, clear the accumulator, and load it back.
    assert run_machine("$write p -O._,OH;run p;", machine) == ("OK | FFFFFFFF | 000000FF")


def test_shared_scratch_across_processes_blit_and_qr(machine) -> None:
    # Arithmetic and display operations reuse the same scratch lanes.
    prefix = (
        "$write p ++W_+++*OH;run p;calc 123 * 45;calc -2147483648 / -3;"
        "vga 1 1 45;blit 1 1 2 2 1 1;vga 2 2;"
    )
    assert run_framebuffer(machine, prefix)[0] == (
        "OK | 00000006 | 5535 | 715827882 | OK | OK | 45"
    )
    result = shape(machine, prefix + "qr Hi;")
    reference = shape(machine, "$qr Hi;")

    def qr_names(glyphs):
        return [entry[0] for entry in glyphs if entry[0].startswith("qr.")]

    assert qr_names(result) == qr_names(reference)
    assert qr_names(result)
    assert not any(entry[0].startswith(("transfer", "arith_")) for entry in result)


def test_cpu_arithmetic_reuses_display_scratch_glyphs(machine) -> None:
    names = set(machine[0].getGlyphOrder())
    assert not any(name.startswith("arith_") for name in names)
    assert all(f"transfer{lane}_{value}" in names for lane in range(16) for value in range(256))


def test_machine_instances_isolated() -> None:
    first = NativeMachine()
    second = NativeMachine()
    original = dict(second.a.glyphs)
    first.a.glyph("instance_only", text="x", width=123)
    assert "instance_only" not in second.a.glyphs
    assert second.a.glyphs == original
    assert first.a is not second.a
