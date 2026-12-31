"""Check rendered QR modules against independent version 4-L references."""

from collections.abc import Iterator
from hashlib import sha256

import pytest
from fontTools.ttLib import TTFont

from tests.support.fonts import Machine, color_layers
from tests.support.framebuffer import PALETTE_START
from tests.support.terminal import screen, shape

# Generated with qrcodegen's QrCode.encode_segments([QrSegment.make_bytes(
# text.encode())], QrCode.Ecc.LOW, 4, 4, 0, False). Hash the row-major 0/1 bytes.
REFERENCES = {
    "A": "b4c5ddcf64006293c826c4fcbaf7f0cd5667fa0d0a86c4c7a0e5b30ec6334c80",
    "Hi": "530c219e2b12376d416eb0d5bd45a8c4052d485e35a1d0bd362906ce841505bc",
    "a  b": "44045814cd88caed30f3737018f28201079c36faccb6264e8891c4a3186d02f3",
    "https://github.com/stone-zeng/opentype-os": (
        "075fa322f50a7183e5df47ca6cbd3939236ec2ec650af314f13338c38d4a1c26"
    ),
    "x" * 78: "58a85205399833c6244116072f838bc46cfbd41d8e33bbcb74b8764214e26982",
}


def squares(font: TTFont, name: str) -> Iterator[tuple[int, int]]:
    """Read the outlines of one fixed pattern or positioned module."""
    coordinates, ends, _ = font["glyf"][name].getCoordinates(font["glyf"])
    start = 0
    for i, end in enumerate(ends):
        contour = coordinates[start : end + 1]
        start = end + 1
        if name == "qr.white" and i < 2:
            # The quiet zone has a counter-wound hole covering the whole
            # matrix. An opaque rectangle here hides the data in Chrome.
            assert (
                list(contour)
                == [
                    [(0, -6050), (0, 6750), (12800, 6750), (12800, -6050)],
                    [(11515, -4765), (11515, 5465), (1285, 5465), (1285, -4765)],
                ][i]
            )
            continue
        xs, ys = {point[0] for point in contour}, {point[1] for point in contour}
        assert len(xs) == len(ys) == 2
        assert max(xs) - min(xs) == max(ys) - min(ys) == 310
        yield min(xs), max(ys)


def modules(machine: Machine, text: str, features: dict[str, bool] | None = None) -> str | None:
    """Each colored cell must be painted exactly once, in either paint order."""
    mono, color, *_ = machine
    result = shape(machine, text, features)
    ink = [(name, x, y) for name, x, y, *_ in result if name.startswith("qr.")]
    if not ink:
        return None
    ((left, baseline),) = [(x, y) for name, x, y in ink if name == "qr.fixed"]
    grid = {}
    layers = color_layers(color)
    for name, x, y in ink:
        if name not in layers:
            continue
        (layer,) = layers[name]
        assert layer.colorID in (PALETTE_START, PALETTE_START + 255)
        black = layer.colorID == PALETTE_START
        cells = list(squares(color, layer.name))
        assert cells
        assert list(squares(mono, name)) == (cells if black else [])
        for x0, y1 in cells:
            col, dx = divmod(x + x0 - left - 1285, 310)
            row, dy = divmod(baseline + 5465 - y - y1, 310)
            assert dx == dy == 0 and 0 <= col < 33 and 0 <= row < 33
            assert (row, col) not in grid, (name, row, col)
            grid[row, col] = black
    assert len(grid) == 33 * 33
    return sha256(bytes(grid[key] for key in sorted(grid))).hexdigest()


@pytest.mark.parametrize("text", list(REFERENCES))
@pytest.mark.parametrize("features", [None, {"calt": False}])
def test_qr_matches_reference(machine: Machine, text: str, features: dict[str, bool] | None):
    assert modules(machine, f"$qr {text};", features) == REFERENCES[text]


def test_qr_color_background_and_advance(machine: Machine):
    _, color, _, _ = machine
    shaped = shape(machine, "$qr Hi;")
    names = [name for name, *_ in shaped]
    assert names.count("qr.background") == names.count("qr.fixed") == 1
    assert sum(advance for name, _, _, advance, _ in shaped if name.startswith("qr.")) == 12800
    assert color_layers(color)["qr.background"][0].name == "qr.white"
    assert color_layers(color)["qr.background"][0].colorID == PALETTE_START + 255
    assert color_layers(color)["qr.fixed"][0].colorID == PALETTE_START
    assert machine[0]["glyf"]["qr.background"].numberOfContours == 0


def test_streamed_argument_next_prompt(machine: Machine):
    command = "$qr " + "x" * 78
    rows = ["$ qr " + "x" * 27, "  " + "x" * 30, "  " + "x" * 21]
    assert screen(machine, command)[0] == rows
    assert screen(machine, command + ";pwd;")[0] == [*rows, "> OK", "$ pwd", "> /", "$"]


@pytest.mark.parametrize("command", ["qr", "qr ", "qr " + "x" * 79])
def test_bad_payload_previous_symbol(machine: Machine, command: str):
    program = f"$qr Hi;{command};pwd;"
    assert screen(machine, program)[0][-4:] == ["> ERR", "$ pwd", "> /", "$"]
    assert modules(machine, program) == REFERENCES["Hi"]


def test_replacement_and_clear(machine: Machine):
    assert modules(machine, "$qr Hi;qr " + "x" * 78 + ";") == REFERENCES["x" * 78]
    assert modules(machine, "$vga;qr Hi;") == REFERENCES["Hi"]
    assert modules(machine, "$qr Hi;vga;") is None
    assert modules(machine, "$qr Hi;", {"ss03": True}) is None
    assert modules(machine, "$qr Hi;cls;") is None


def test_pixel_access_replaces_the_symbol(machine: Machine):
    program = "$qr Hi;vga 127 128 23;vga 127 128;"
    assert screen(machine, program)[0][-2:] == ["> 23", "$"]
    assert not any(name.startswith("qr.") for name, *_ in shape(machine, program))
    assert modules(machine, "$qr Hi;vga;qr A;") == REFERENCES["A"]


def test_qr_after_blit_snapshot(machine: Machine):
    program = "$fill 0 0 15 15 73;blit 0 0 16 16 16 16;qr Hi;"
    assert modules(machine, program) == REFERENCES["Hi"]
    assert screen(machine, program)[0][-2:] == ["> OK", "$"]


def test_blit_after_qr_then_reencode(machine: Machine):
    program = "$qr A;fill 0 0 15 15 73;blit 0 0 16 16 16 16;vga 16 16;qr Hi;"
    assert modules(machine, program) == REFERENCES["Hi"]
    assert "> 73" in screen(machine, program)[0]


@pytest.mark.parametrize("text", ["$qr Hi", "$qr Hi;bye;", "qr Hi;", "x$qr Hi;"])
def test_no_symbol_no_full_active_cmd(machine: Machine, text: str):
    assert modules(machine, text) is None
