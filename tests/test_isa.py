"""Regression tests for instruction encoding and the resident shell image."""

from hashlib import sha256

import pytest

from src.guest import assemble, image
from src.isa import BASE, SIZE, Image, addr


@pytest.mark.parametrize(
    ("value", "encoded"),
    [(0, "00"), (31, "0V"), (32, "10"), (56, "1O"), (1023, "VV"), (1024, "W0"), (1279, "dV")],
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
    assert len(code) == 1222
    assert sha256(code.encode("ascii")).hexdigest() == (
        "d1cc87f4b22b7b14a091c5ea0bb05f8c162c43591bd8428904a1b2caa1189ed1"
    )
    assert len(shell.labels) == 109
    assert len(shell.fixups) == 178
    assert {key: shell.labels[key] for key in ("input", "read", "pwd", "error", "newline")} == {
        "input": 56,
        "read": 57,
        "pwd": 495,
        "error": 980,
        "newline": 989,
    }
    assert image(shell) == {0: "sh".ljust(BASE, "\0") + code}
