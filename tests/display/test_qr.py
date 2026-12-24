"""Check rendered QR modules against independent version 4-L references."""

from hashlib import sha256

import pytest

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


def modules(machine, text, features=None):
    """Read the actual square contours of the shaped fixed and data glyphs."""
    font = machine[0]
    result = shape(machine, text, features)
    ink = [
        (name, x, y)
        for name, x, y, *_ in result
        if name == "qr.fixed" or name.startswith("qr.module_")
    ]
    if not ink:
        return None
    assert sum(name == "qr.fixed" for name, _, _ in ink) == 1
    assert len({(x, y) for _, x, y in ink}) == 1
    grid = bytearray(33 * 33)
    for name, _, _ in ink:
        glyph = font["glyf"][name]
        coordinates, ends, _ = glyph.getCoordinates(font["glyf"])
        start = 0
        for end in ends:
            contour = coordinates[start : end + 1]
            start = end + 1
            xs, ys = {point[0] for point in contour}, {point[1] for point in contour}
            assert len(xs) == len(ys) == 2
            x0, x1 = sorted(xs)
            y0, y1 = sorted(ys)
            assert x1 - x0 == y1 - y0 == 310
            # The 33-module symbol is centered in a 12800-unit framebuffer.
            x, dx = divmod(x0 - 1285, 310)
            y, dy = divmod(6750 - 1285 - y1, 310)
            assert dx == dy == 0 and 0 <= x < 33 and 0 <= y < 33
            assert not grid[y * 33 + x], (name, x, y)
            grid[y * 33 + x] = 1
    return sha256(grid).hexdigest()


@pytest.mark.parametrize("text", list(REFERENCES))
@pytest.mark.parametrize("features", [None, {"calt": False}])
def test_qr_matches_reference(machine, text, features):
    assert modules(machine, f"$qr {text};", features) == REFERENCES[text]


def test_qr_color_background_and_advance(machine):
    _, color, _, _ = machine
    shaped = shape(machine, "$qr Hi;")
    names = [name for name, *_ in shaped]
    assert names.count("qr.background") == names.count("qr.fixed") == 1
    assert next(advance for name, _, _, advance, _ in shaped if name == "qr.advance") == 12800
    assert color["COLR"].ColorLayers["qr.background"][0].name == "qr.white"
    assert color["COLR"].ColorLayers["qr.background"][0].colorID == 7 + 255
    assert color["COLR"].ColorLayers["qr.fixed"][0].colorID == 7
    assert machine[0]["glyf"]["qr.background"].numberOfContours == 0


def test_streamed_argument_wraps_and_keeps_the_next_prompt(machine):
    command = "$qr " + "x" * 78
    rows = ["$ qr " + "x" * 43, "  " + "x" * 35]
    assert screen(machine, command)[0] == rows
    assert screen(machine, command + ";pwd;")[0] == [*rows, "> OK", "$ pwd", "> /", "$"]


@pytest.mark.parametrize("command", ["qr", "qr ", "qr " + "x" * 79])
def test_invalid_payload_preserves_previous_symbol(machine, command):
    program = f"$qr Hi;{command};pwd;"
    assert screen(machine, program)[0][-4:] == ["> ERR", "$ pwd", "> /", "$"]
    assert modules(machine, program) == REFERENCES["Hi"]


def test_replacement_and_clear(machine):
    assert modules(machine, "$qr Hi;qr " + "x" * 78 + ";") == REFERENCES["x" * 78]
    assert modules(machine, "$vga;qr Hi;") == REFERENCES["Hi"]
    assert modules(machine, "$qr Hi;vga;") is None
    assert modules(machine, "$qr Hi;", {"ss03": True}) is None
    assert modules(machine, "$qr Hi;cls;") is None


def test_pixel_access_replaces_the_symbol(machine):
    program = "$qr Hi;vga 127 128 23;vga 127 128;"
    assert screen(machine, program)[0][-2:] == ["> 23", "$"]
    assert not any(name.startswith("qr.") for name, *_ in shape(machine, program))
    assert modules(machine, "$qr Hi;vga;qr A;") == REFERENCES["A"]


@pytest.mark.parametrize("text", ["$qr Hi", "$qr Hi;bye;", "qr Hi;", "x$qr Hi;"])
def test_no_symbol_without_completed_active_command(machine, text):
    assert modules(machine, text) is None
