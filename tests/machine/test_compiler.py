"""Compile shell input and run the resulting VFS files through HarfBuzz."""

import pytest

from tests.machine.test_native import run_machine
from tests.support.fonts import Machine, instance
from tests.support.framebuffer import run as run_framebuffer
from tests.support.terminal import debug_rows, shape, terminal


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("hex 3+4*5", "00000017"),
        ("hex 20-7", "0000000D"),
        ("hex 42/6", "00000007"),
        ("hex 2-3*4", "FFFFFFF6"),
        ("hex 3*4+5", "00000011"),
        ("hex 2+3-4*5", "FFFFFFF1"),
        ("hex -2", "FFFFFFFE"),
        ("hex 5--2", "00000007"),
        ("  hex 3 + 4 * 5 ", "00000017"),
        ("x=3,a=4,b=5,hex x+a*b", "00000017"),
        ("a=8,b=2,hex a/b", "00000004"),
        ("x=-5,hex -x", "00000005"),
        ("x=0,x--,hex x", "FFFFFFFF"),
        ("out 'A',nl,out 'B'", "A | B"),
        ("x=100*100,hex x", "00002710"),
        ("a=7,a+=3,a-=2,a*=4,hex a", "00000020"),
        ("a=65,out a,a++,out a,a--,out a", "ABA"),
        ("a=255,a++,b=255,b++,hex a+b", "00000000"),
        ("a=65,do{out a,a++}while a<70", "ABCDE"),
        ("x=5,a=0,do{a+=x,x--}while x,hex a", "0000000F"),
        ("x=5,while x{hex x,x--}", "00000005 | 00000004 | 00000003 | 00000002 | 00000001"),
        ("a=0,while a{a++},hex a", "00000000"),
        ("a=1,if a{a++},if a==2{hex a}", "00000002"),
    ],
)
def test_compiled_programs(machine: Machine, source: str, expected: str):
    # Keep inputs unpadded. HarfBuzz bases its operation budget on input length.
    assert terminal(machine, f"$cc p {source};run p;") == f"OK | {expected}"


@pytest.mark.parametrize(
    "n", [0, 1, 2, 11, 31, 32, 39, 59, 91, 93, 126, 127, 128, 129, 252, 253, 254, 255]
)
def test_constant_encoding(machine: Machine, n: int):
    assert run_machine(f"$cc p hex {n};run p;", machine) == f"OK | {n:08X}"


@pytest.mark.parametrize("launch", ["run", "exec"])
def test_ram_variable(machine: Machine, launch: str):
    text = f"$cc p b=65,out b;{launch} p;"
    assert terminal(machine, text) == "OK | A"
    row = 8 if launch == "run" else 1
    assert debug_rows(machine, text, "ss02")[row][4:6] == "41"


@pytest.mark.parametrize(
    ("op", "yes", "no"), [("", 1, 0), ("==2", 2, 3), ("!=2", 3, 2), ("<2", 1, 2), (">=2", 2, 1)]
)
def test_conditional_branches(machine: Machine, op: str, yes: int, no: int):
    for value, output in ((yes, "AB"), (no, "B")):
        text = f"$cc p a={value},if a{op}{{out 'A'}},out 'B';run p;"
        assert run_machine(text, machine) == f"OK | {output}"


def test_ipc_and_newline(machine: Machine):
    text = "$cc p send 42;cc q recv x,hex x,nl;run q;exec p;"
    assert terminal(machine, text) == "OK | OK | 0000002A | "


def test_pixel_drawing_preserves_variables(machine: Machine):
    text = "$cc p x=2,a=3,b=4,px x a b,hex x+a+b;run p;vga 2 3;"
    output, pixels, _ = run_framebuffer(machine, text)
    assert output == "OK | 00000009 | 4"
    assert pixels[2, 3] == 4


def test_vga_is_not_cleared_by_compiler_dispatch(machine: Machine):
    output, pixels, _ = run_framebuffer(machine, "$vga;cc p hex 1;vga 16 16;")
    assert output == "OK | OK | 36"
    assert pixels[16, 16] == 36


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "   ",
        "?",
        "hex y",
        "hex 256",
        "hex 9999",
        "out '",
        "out ''",
        "out 'aa'",
        "hex 1+",
        "hex 1 2",
        "x==2",
        "a-= ",
        "recv 3",
        "px 1 2",
        "px xab",
        "px 12 3b",
        "nl,",
        ",nl",
        "nl,,nl",
        "if a{nl",
        "do{nl}",
        "while a{}",
        "if a{if b{nl}}",
        "nl}",
        "hex 255+255+255+255",
    ],
)
def test_invalid_programs_are_atomic(machine: Machine, bad: str):
    assert run_machine(f"$cc p hex 1;cc p {bad};cat p;", machine) == "OK | ERR | _+OH"


def test_output_limits(machine: Machine):
    # 31 bytes including HALT fit in a file. With an eight-byte name the
    # source begins at RAM[12], leaving 27 bytes before the required NUL.
    assert (
        terminal(machine, "$cc p hex 254+255+255+255;cat p;")
        == 'OK | "~D++W"~D+++uW"~D+++uW"~D+++uOH'
    )
    text = "$cc abcdefgh hex 0+255+255+255;cc abcdefgh hex 1+255+255+255;cat abcdefgh;"
    assert terminal(machine, text) == 'OK | ERR | _W"~D+++uW"~D+++uW"~D+++uOH'


@pytest.mark.parametrize(
    "source",
    [
        "   ",
        "123",
        "   *=32",
        "   hex 1",
        "hex 3+4*5",
        "hex 256",
        "hex 255+255+255+255",
        "if a{nl",
        "x=2,a=3,b=4,px x a b,hex x+a+b",
    ],
)
def test_compiler_restores_ram(machine: Machine, source: str):
    names = [name for name, *_ in shape(machine, f"$cc p {source};", {"calt": False})]
    assert not any(g.startswith(("cc.", "transfer")) for g in names)
    ram = bytes(int(g[4:]) for g in names if g.startswith("ram_"))
    assert len(ram) == 80
    assert ram.startswith(b"cc p\0")
    assert ram[39:] == bytes(41)


def test_pixel_arguments_accept_signed_atoms(machine: Machine):
    assert terminal(machine, "$cc p px 1  -2 -3 ;cat p;") == r'OK | _+\X"2rN\Y"3rN\PH'


def test_failed_compile_does_not_create_a_file(machine: Machine):
    assert terminal(machine, "$cc p;cat p;cc p nl;cat p;") == "ERR | NOT FOUND | OK | #H"


def test_directory_and_overwrite(machine: Machine):
    text = "$mkdir d;cd d;cc p hex 20-7;run p;cc p hex 1;cat p;"
    assert terminal(machine, text) == "OK | OK | OK | 0000000D | OK | _+OH"


def test_debugger_and_history_see_compiled_bytecode(machine: Machine):
    program = "$cc p hex 6*7;"
    text = program + "run p;"
    assert debug_rows(instance(machine, HIST=1), text, "ss04") == debug_rows(
        machine, program, "ss04"
    )
    assert debug_rows(machine, text, "ss03")[1].startswith('01 p       00 F "6rW"7r')
    start = debug_rows(instance(machine, STEP=0), text, "ss04")
    assert start[7] == "PROCESS B   PAUSED"
    assert start[9] == "PC    0000"
    assert start[10].split() == ["OP", "22", "LOAD", "IMM", "36"]
    before_mul = instance(machine, STEP=5)
    assert debug_rows(before_mul, text, "ss04")[10] == "OP    2A MUL"
    assert debug_rows(before_mul, text, "ss01")[1][30:38] == "00000007"
    assert debug_rows(machine, "$cc p x=100*100;run p;", "ss05")[5][12:] == "00002710"
