"""Regression tests for instruction encoding and the resident shell image."""

from hashlib import sha256

import pytest

from guest import assemble, image
from isa import BASE, SIZE, Image, addr


@pytest.mark.parametrize(
    ("value", "encoded"),
    [(0, "00"), (31, "0V"), (32, "10"), (56, "1O"), (1023, "VV")],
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


def test_native_shell_image() -> None:
    shell = assemble()
    code = shell.link()
    assert len(code) == 993
    assert sha256(code.encode("ascii")).hexdigest() == (
        "65d3c804b0e22ff83474cf37628cf768f1caec76c4e213e123d47907a15d8f60"
    )
    assert len(shell.labels) == 92
    assert len(shell.fixups) == 147
    assert {key: shell.labels[key] for key in ("input", "read", "pwd", "error", "newline")} == {
        "input": 56,
        "read": 57,
        "pwd": 495,
        "error": 980,
        "newline": 989,
    }
    assert image(shell) == {0: "sh".ljust(BASE, "\0") + code}
