"""Regression tests for instruction encoding and the resident shell image."""

from hashlib import sha256

import pytest

from src.machine import brainfuck
from src.machine.guest import assemble, image
from src.machine.isa import BASE, BF_BANK, HIABC, SIZE, Image, addr
from tests.support.terminal import terminal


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
def test_address_encoding(value: int, encoded: str) -> None:
    assert addr(value) == encoded


def test_forward_and_backward_branches() -> None:
    program = Image()
    program.mark("start")
    program.branch("J", "end")
    program.emit("+")
    program.mark("end")
    program.branch("|", "start")
    assert program.link() == "J04+|00"
    assert program.link() == "J04+|00"


def test_compact_branches_share_targets_per_opcode() -> None:
    program = Image()
    program.mark("start")
    program.branch("J", "end")
    program.compact_start = len(program.code)
    program.branch("T", "end")
    program.branch("T", "start")
    program.branch("&", "start")
    program.branch("T", "end")
    program.mark("end")
    assert program.link() == "J0BT0T1&0T0"
    assert program.compact_targets["T"] == ["end", "start"]
    assert program.compact_targets["&"] == ["start"]
    assert not program.is_compact(2) and program.is_compact(3)
    assert not program.is_compact(len(program.code))

    program.branch("|", "unknown")
    with pytest.raises(KeyError):
        program.link()


@pytest.mark.parametrize(
    ("label", "opcode", "target", "expected"),
    [("check_chr", "&", "next_operand", "AB"), ("chr_next", "|", "chr_missing", "□□")],
)
def test_patched_compact_branch(machine, label, opcode, target, expected):
    shell = assemble()
    operand = shell.code.index(opcode, shell.labels[label]) + 1
    value = HIABC[shell.compact_targets[opcode].index(target)]
    program = f'$write p [^{addr(BASE + operand)}"{value}$H;run p;chr 41 42;'
    assert terminal(machine, program) == "OK | " + expected


def test_invalid_programs() -> None:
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


def test_image_capacity() -> None:
    program = Image()
    program.emit("X" * (SIZE - BASE - 1))
    assert len(program.link()) == SIZE - BASE - 1
    program.emit("X")
    with pytest.raises(ValueError, match="Image is too large"):
        program.link()


def test_shell_image() -> None:
    shell = assemble()
    code = shell.link()
    assert len(code) == 2703
    assert sha256(code.encode("ascii")).hexdigest() == (
        "43a799803e0b068bbd7b3ca0940a7722408043dff2d4c9e8e45ec9b3f5d099d0"
    )
    assert len(shell.labels) == 232
    assert len(shell.fixups) == 172
    for offset, line in shell.lines.items():
        assert code.startswith(";" + line + "\0", offset)
    assert code[1088] == "*"
    assert {key: shell.labels[key] for key in ("input", "read", "pwd", "error", "newline")} == {
        "input": 56,
        "read": 57,
        "pwd": 495,
        "error": 980,
        "newline": 989,
    }
    assert image(shell)[0] == "sh".ljust(BASE, "\0") + code


def test_resident_program_relocation() -> None:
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


def test_shell_output_roles() -> None:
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
