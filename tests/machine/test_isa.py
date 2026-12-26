"""Regression tests for instruction encoding and the resident shell image."""

import pytest

from src.machine import brainfuck
from src.machine.isa import BASE, BF_BANK, HIABC, SIZE, Image, addr
from src.machine.shell import ShellImage, assemble, image
from tests.support.fonts import Machine
from tests.support.terminal import screen, terminal


@pytest.mark.parametrize(
    ("value", "encoded"),
    [
        (0, "00"),
        (31, "0V"),
        (32, "10"),
        (56, "1O"),
        (1023, "VV"),
        (1024, "W0"),
        (1279, "dV"),
        (1280, "e0"),
        (1407, "hV"),
        (1408, "i0"),
        (1663, "pV"),
        (1664, "q0"),
        (1919, "xV"),
        (1920, "y0"),
        (2431, "?V"),
        (2432, "@0"),
        (2943, '"V'),
        (2944, "\\0"),
        (3007, " V"),
    ],
)
def test_address_encoding(value: int, encoded: str):
    assert addr(value) == encoded


def test_forward_and_backward_branches():
    program = Image()
    program.mark("start")
    program.branch("J", "end")
    program.emit("+")
    program.mark("end")
    program.branch("|", "start")
    assert program.link() == "J04+|00"
    assert program.link() == "J04+|00"


def test_compact_branches_per_opcode():
    program = ShellImage()
    program.mark("start")
    program.branch("J", "end")
    program.branch("T", "end")
    program.branch("T", "start")
    program.branch("&", "start")
    program.branch("T", "end")
    program.mark("end")
    assert program.link() == "J0T0T1&0T0"
    assert program.compact_targets["T"] == ["end", "start"]
    assert program.compact_targets["&"] == ["start"]

    program.branch("|", "unknown")
    with pytest.raises(KeyError):
        program.link()


@pytest.mark.parametrize(
    ("label", "opcode", "target", "expected"),
    [("check_chr", "&", "next_operand", "AB"), ("chr_next", "|", "chr_missing", "□□")],
)
def test_patched_compact_branch(
    machine: Machine, label: str, opcode: str, target: str, expected: str
):
    shell = assemble()
    operand = shell.code.index(opcode, shell.labels[label]) + 1
    value = HIABC[shell.compact_targets[opcode].index(target)]
    program = f'$write p [^{addr(BASE + operand)}"{value}$H;run p;chr 41 42;'
    assert terminal(machine, program) == "OK | " + expected


@pytest.mark.parametrize(
    ("label", "vector", "command"),
    [
        ("root", "5", "cd /;echo done;"),
        ("video_xy", "8", "vga 1 1;"),
        ("video_xy", "8", "vga1;"),
        ("check_chr", "6", "chr 41;"),
        ("check_chr", "6", "chr ;"),
        ("check_new", "1", "new A;"),
        ("video_color", "4", "vga 1 1 7;"),
        ("fill", "7", "fill 1 1 2 2 3;"),
        ("check_new", "3", "new A;"),
    ],
)
def test_patched_rom_match_original(machine: Machine, label: str, vector: str, command: str):
    # Writing the same byte forces dynamic decoding of the original instruction.
    shell = assemble()
    offset = shell.code.index(vector, shell.labels[label])
    program = f'$write p [^{addr(BASE + offset)}"{vector}$H;run p;' + command
    expected, _ = screen(machine, "$" + command)
    actual, _ = screen(machine, program)
    assert actual[-len(expected) :] == expected


def test_invalid_programs():
    program = Image()
    program.mark("start")
    with pytest.raises(AssertionError):
        program.mark("start")
    with pytest.raises(AssertionError):
        program.branch("?", "start")

    unresolved = Image()
    unresolved.branch("J", "missing")
    with pytest.raises(KeyError):
        unresolved.link()

    invalid = Image()
    invalid.emit("\n")
    with pytest.raises(AssertionError):
        invalid.link()


def test_image_capacity():
    program = Image()
    program.emit("X" * (SIZE - BASE - 1))
    assert len(program.link()) == SIZE - BASE - 1
    program.emit("X")
    with pytest.raises(ValueError, match="Image is too large"):
        program.link()


def test_shell_image():
    shell = assemble()
    code = shell.link()
    assert BASE + len(code) + 1 + len(brainfuck.assemble().code) < SIZE
    assert not shell.fixups
    assert code == shell.code
    for targets in shell.compact_targets.values():
        assert len(targets) <= len(HIABC)
        assert len(targets) == len(set(targets))
        assert all(0 <= shell.labels[target] < len(code) for target in targets)
    for offset, line in shell.lines.items():
        assert code.startswith(";" + line + "\0", offset)
    assert code[shell.labels["multiply"]] == "*"
    assert code[shell.labels["read"]] == "I"
    assert image(shell)[0] == "sh".ljust(BASE, "\0") + code


def test_resident_program_relocation():
    files = image()
    bf = brainfuck.assemble()
    origin = len(files[0]) - BASE + 1
    assert files[BF_BANK] == "bf".ljust(BASE, "\0") + bf.link(origin)
    for offset, label in bf.fixups:
        assert files[BF_BANK][BASE + offset : BASE + offset + 2] == addr(origin + bf.labels[label])
    for offset, line in bf.lines.items():
        assert files[BF_BANK].startswith(";" + line + "\0", BASE + offset)
    assert len(bf.code) > 31
    with pytest.raises(ValueError, match="Image is too large"):
        bf.link(SIZE - BASE - len(bf.code))


def test_shell_output_roles():
    shell = assemble()
    code = shell.link()
    roles = shell.output_roles

    assert len(roles) == 24
    assert all(code[offset] == "E" for offset in roles)
    for offset, tag in roles.items():
        if tag.role in {"success", "error"}:
            assert len(tag.characters) == 1
            assert code[offset - 2 : offset] == '"' + tag.characters

    messages = {
        label: "".join(
            roles[offset].characters
            for offset in sorted(roles)
            if shell.labels[label] <= offset < shell.labels[end]
        )
        for label, end in (
            ("ok", "busy"),
            ("busy", "full"),
            ("full", "missing"),
            ("missing", "error"),
            ("error", "newline"),
        )
    }
    assert messages == {
        "ok": "OK",
        "busy": "BUSY",
        "full": "FULL",
        "missing": "NOT FOUND",
        "error": "ERR",
    }
    assert {tag.characters for tag in roles.values() if tag.role == "number"} == {
        "-",
        "0123456789",
    }
    assert sum(tag.role == "success" for tag in roles.values()) == 2
    assert sum(tag.role == "error" for tag in roles.values()) == 20
    assert sum(tag.role == "number" for tag in roles.values()) == 2
