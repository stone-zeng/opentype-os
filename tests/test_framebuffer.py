"""Probe the compiled CPU, memory, scanout and palettes with HarfBuzz."""

from io import BytesIO
from pathlib import Path

import pytest
import uharfbuzz as hb
from fontTools.ttLib import TTFont

from src.isa import addr

BUILD = Path(__file__).resolve().parent.parent / "build"
WIDTH = HEIGHT = 256
PITCH = 50
PALETTE_START = 7
COLORS = 256
TILE = 16


@pytest.fixture(scope="module")
def machine():
    mono_data = (BUILD / "opentype-os.ttf").read_bytes()
    color_data = (BUILD / "opentype-os-colr.ttf").read_bytes()
    with TTFont(BytesIO(mono_data)) as mono, TTFont(BytesIO(color_data)) as color:
        yield mono, color, hb.Font(hb.Face(mono_data)), hb.Font(hb.Face(color_data))


def shape(font, program):
    b = hb.Buffer()
    b.add_str(program)
    b.guess_segment_properties()
    hb.shape(font, b, {"calt": False})
    return [
        (i.codepoint, i.cluster, p.x_advance, p.y_advance, p.x_offset, p.y_offset)
        for i, p in zip(b.glyph_infos, b.glyph_positions, strict=True)
    ]


def run(machine, program, *, expected_frame=None):
    """Compare all substitutions and positions before decoding the display."""
    tt, _, mono, color = machine
    result = shape(mono, program)
    assert result == shape(color, program)
    text = []
    pixels = {}
    cols = []
    x = None
    for gid, _, advance, _, dx, dy in result:
        name = tt.getGlyphName(gid)
        if name.startswith("dout"):
            text.append(chr(int(name[4:].split(".")[0])))
        elif name.startswith("value"):
            text.append(f"{int(name[5:]):02X}")
        elif name == "separator":
            text.append(" | ")
        elif name in {"invalid", "errorB"}:
            text.append("[RANGE]")
        assert name not in {"more", "overrun", "watchdog", "waiting"}
        assert not name.startswith(("vio_", "vioB_", "vioDone_", "vdata_"))
        if name == "videoMargin":
            x = 0
        elif x is not None:
            if name.startswith("pixel_"):
                assert dx == advance == 0
                y, remainder = divmod(6700 - dy, PITCH)
                assert remainder == 0 and 0 <= y < HEIGHT
                assert x % PITCH == 0 and (x // PITCH, y) not in pixels
                pixels[x // PITCH, y] = int(name[6:])
            if advance:
                assert advance == PITCH
                cols.append(name)
            x += advance
    if x is not None:
        assert x == WIDTH * PITCH
        assert len(cols) == WIDTH
    if expected_frame is not None:
        check_frame(machine[1], result, expected_frame)
    return "".join(text), pixels, cols


def test_matching_layout(machine):
    mono, color, *_ = machine
    assert "COLR" not in mono and "CPAL" not in mono
    assert mono.getGlyphOrder() == color.getGlyphOrder()
    assert mono["hmtx"].metrics == color["hmtx"].metrics
    for tag in ("GSUB", "GPOS", "GDEF"):
        assert mono.getTableData(tag) == color.getTableData(tag)
    names = mono.getGlyphOrder()
    assert sum(name.startswith("pixel_") for name in names) == COLORS
    assert sum(name.startswith("vdata_") for name in names) == COLORS
    assert not any(name.startswith(("vhigh_", "vpick_")) for name in names)


def test_chart_and_color_capacity(machine):
    _, tt, *_ = machine
    text, pixels, columns = run(machine, "~vga;")
    assert text == "OK" and not pixels
    assert columns == [f"chart{x // TILE}" for x in range(WIDTH)]
    used = set()
    for x, name in enumerate(columns[::TILE]):
        layers = tt["COLR"].ColorLayers[name]
        assert len(layers) == HEIGHT // TILE
        for y, layer in enumerate(layers):
            blue = 2 * (y // 8) + x // 8
            assert layer.colorID == PALETTE_START + (x % 8) * 32 + (y % 8) * 4 + blue
            top = 6750 - y * TILE * PITCH
            assert ink_rows(tt["glyf"], layer.name) == set(range(top - TILE * PITCH, top, PITCH))
            used.add(layer.colorID)
    assert used == set(range(PALETTE_START, PALETTE_START + COLORS))
    for palette in tt["CPAL"].palettes:
        assert len(palette) == PALETTE_START + COLORS
        for code in range(COLORS):
            r, g, b = rgb332(code)
            color = palette[PALETTE_START + code]
            assert (color.red, color.green, color.blue, color.alpha) == (
                round(r * 255),
                round(g * 255),
                round(b * 255),
                255,
            )


def rgb332(code):
    r, gb = divmod(code, 8 * 4)
    g, b = divmod(gb, 4)
    return r / 7, g / 7, b / 3


def foreground(code):
    """Apply BT.601 at half intensity before rounding RGB332 to CPAL bytes."""
    # Scale the three channels to 0..21 so ties (e.g. code 53) are exact.
    r, g, b = (round(channel * 21) for channel in rgb332(code))
    return 299 * r + 587 * g + 114 * b >= 500 * 21


def ink_rows(glyf, name):
    """Recover painted rows from the rectangles, allowing adjacent runs to merge."""
    coords, ends, _ = glyf[name].getCoordinates(glyf)
    rows = set()
    start = 0
    for end in ends:
        points = coords[start : end + 1]
        start = end + 1
        ys = [y for _, y in points]
        lo, hi = min(ys), max(ys)
        assert lo % PITCH == hi % PITCH == 0 and lo < hi
        assert set(points) == {(x, y) for x in (0, PITCH) for y in (lo, hi)}
        rows.update(range(lo, hi, PITCH))
    return rows


def test_pixel_outlines(machine):
    mono, color, *_ = machine
    layers = color["COLR"].ColorLayers
    for font in (mono, color):
        glyf = font["glyf"]
        assert not ink_rows(glyf, "pixel_0")
        assert ink_rows(glyf, "pixel_255") == {0}
        for code in range(COLORS):
            name = f"pixel_{code}"
            assert [layer.colorID for layer in layers[name]] == [PALETTE_START + code]
            assert ink_rows(glyf, name) == ({0} if foreground(code) else set()), name


def test_chart_and_page_outlines(machine):
    mono, color, *_ = machine
    _, _, columns = run(machine, "~vga;")
    layers = color["COLR"].ColorLayers
    pages = {f"vspan_{i}" for i in range(COLORS)}
    for i in range(COLORS):
        (layer,) = layers[f"vspan_{i}"]
        assert layer.colorID == PALETTE_START + i
        assert ink_rows(color["glyf"], layer.name) == set(range(0, TILE * PITCH, PITCH))
    for name in set(columns) | pages:
        expected = set()
        for layer in layers[name]:
            if foreground(layer.colorID - PALETTE_START):
                expected.update(ink_rows(color["glyf"], layer.name))
        for font in (mono, color):
            assert ink_rows(font["glyf"], name) == expected, name


@pytest.mark.parametrize("launch", ["exec", "run"])
def test_last_address(machine, launch):
    program = rf"~write p ^{addr(WIDTH - 1)}-t\P_\ROH;{launch} p;"
    text, pixels, _ = run(machine, program)
    assert text == "OK | 000000FF"
    assert pixels == {(WIDTH - 1, y): 255 if y == 255 else 0 for y in range(240, 256)}
    assert run(machine, f"~vga {WIDTH - 1} 255;")[0] == "0"


def test_math_and_shared_memory(machine):
    # The child computes 122 * 122 after setting X=3, T=7, then stores ACC.
    program = r'~write p ^03"7rt"zW*\PH;run p;vga 3 7;'
    text, pixels, _ = run(machine, program)
    assert text == "OK | 36"
    assert pixels[3, 7] == 122**2 % 256
    # Load over 0xFFFFFFFF to verify that reads clear all three upper bytes.
    assert run(machine, r'~vga 3 7 201;write p ^03"7rt_-\ROH;run p;')[0] == "OK | OK | 000000C9"


def test_chart_copy_on_write(machine):
    last = WIDTH - 1
    program = f"~vga;vga {last} 255 5;vga {last} 254;vga {last} 255;vga {last - 1} 255;"
    text, pixels, _ = run(machine, program)
    assert text == "OK | OK | 255 | 5 | 255"
    assert pixels[last, 255] == 5 and pixels[last, 254] == 255
    # The last two columns share a chart sample. Opening their final pages
    # must preserve all original rows except for the one overwritten pixel.
    _, color, *_ = machine
    columns = run(machine, "~vga;")[2]
    original = color["COLR"].ColorLayers[columns[last]]
    for x in (last - 1, last):
        for y in range(240, 256):
            code = original[y // TILE].colorID - PALETTE_START
            assert pixels[x, y] == (5 if (x, y) == (last, 255) else code)


def test_overwrite_and_boundaries(machine):
    text, pixels, _ = run(machine, "~vga 15 15 73;vga 16 16 511;vga 15 15 65545;vga 15 15;")
    assert text == "OK | OK | OK | 9"
    assert pixels[15, 15] == 9 and pixels[16, 16] == 255
    assert run(machine, "~vga 255 255 255;vga 255 255;")[0] == "OK | 255"
    assert run(machine, "~vga 0 0 255;vga 0 0 256;vga 0 0;")[0] == "OK | OK | 0"
    for x, y in [(-1, 0), (WIDTH, 0), (0, HEIGHT), (0, -1)]:
        assert run(machine, f"~vga {x} {y} 9;") == ("[RANGE]", {}, [])
    assert run(machine, "~vga 1 2 red;") == ("ERR", {}, [])


def test_terminal_is_unchanged_until_power_on(machine):
    assert run(machine, "~mkdir d;cd d;pwd;mul 13 12;") == ("OK | OK | /d | 156", {}, [])
    assert run(machine, r"~echo \P;") == (r"\P", {}, [])


def test_full_file_of_horizontal_writes(machine):
    code = "-" + ">".join([r"\P"] * 10) + "H"
    assert len(code) == 31
    text, pixels, _ = run(machine, f"~write p {code};run p;")
    assert text == "OK"
    assert {k for k, v in pixels.items() if v} == {(x, 0) for x in range(10)}
    assert all(pixels[x, 0] == 255 for x in range(10))


def check_frame(font, result, expected):
    """Rasterize the positioned COLR outlines, checking for gaps and double draws."""
    layers = font["COLR"].ColorLayers
    screen = [[None] * WIDTH for _ in range(HEIGHT)]
    cursor = None
    for gid, _, advance, _, dx, dy in result:
        name = font.getGlyphName(gid)
        if name == "videoMargin":
            cursor = 0
        elif cursor is not None:
            x, remainder = divmod(cursor + dx, PITCH)
            for layer in layers.get(name, []):
                assert not remainder and 0 <= x < WIDTH
                for bottom in ink_rows(font["glyf"], layer.name):
                    y, offset = divmod(6700 - dy - bottom, PITCH)
                    assert not offset and 0 <= y < HEIGHT and screen[y][x] is None
                    screen[y][x] = layer.colorID - PALETTE_START
            cursor += advance
    for y, row in enumerate(screen):
        assert row == [expected(x, y) for x in range(WIDTH)], f"row {y}"


# A deliberately asymmetric pattern distinguishes row order, bit order and transpose.
BITMAP = bytes.fromhex("81c02418a5064f01")


def bit(x, y):
    return 255 if BITMAP[y] & (128 >> x) else 0


def test_full_redraw(machine):
    start = "~vga;vga 17 18 99;"
    wall = start + f"wall {BITMAP.hex().upper()};vga 17 18;"
    text, *_ = run(machine, wall, expected_frame=lambda x, y: bit(x // 32, y // 32))
    assert text == "OK | OK | OK | 255"
    clear = start + "fill 0 0 255 255 42;vga 17 18;"
    assert run(machine, clear, expected_frame=lambda x, y: 42)[0] == "OK | OK | OK | 42"


def test_overlapping_fills(machine):
    program = "~vga 4 12 81;fill 4 13 251 133 17;fill 63 64 98 143 223;fill 64 60 64 144 124;"

    def expected(x, y):
        if x == 64 and 60 <= y <= 144:
            return 124
        if 63 <= x <= 98 and 64 <= y <= 143:
            return 223
        if 4 <= x <= 251 and 13 <= y <= 133:
            return 17
        return 81 if (x, y) == (4, 12) else 0

    assert run(machine, program, expected_frame=expected)[0] == "OK | OK | OK | OK"


def test_full_width_fill_on_colored_background(machine):
    program = "~fill 0 0 255 255 3;fill 0 0 255 127 224;"
    assert run(machine, program, expected_frame=lambda x, y: 224 if y < 128 else 3)[0] == "OK | OK"


def test_dma_and_overlapping_blit(machine):
    program = f"~fill 0 0 255 255 73;dma 13 14 {BITMAP.hex()};"

    def original(x, y):
        return bit(x - 13, y - 14) if 13 <= x < 21 and 14 <= y < 22 else 73

    def copied(x, y):
        if 15 <= x < 31 and 15 <= y < 31:
            return original(x - 2, y - 1)
        return original(x, y)

    assert run(machine, program, expected_frame=original)[0] == "OK | OK"
    program += "blit 13 14 15 15 16 16;"
    assert run(machine, program, expected_frame=copied)[0] == "OK | OK | OK"


def test_child_process_graphics(machine):
    # A user program fills the inclusive square (48, 48)..(64, 64).
    fill = r'~write p "0\X\A"@\B\C_-\FH;run p;vga 48 48;vga 64 64;vga 65 65;'
    assert run(machine, fill)[0] == "OK | 255 | 255 | 0"
    # Copy from the child's lower-right corner towards the top left.
    blit = r'~write p "B\X\A"2\B\C"8r\D\Y\LH;vga 66 66 45;run p;vga 50 50;'
    assert run(machine, blit)[0] == "OK | OK | 45"


def test_repaint_after_bitmap_transfer(machine):
    program = f"~dma 0 0 {BITMAP.hex()};blit 0 0 248 248 8 8;wall ffffffffffffffff;vga 255 255;"
    assert run(machine, program, expected_frame=lambda x, y: 255)[0] == "OK | OK | OK | 255"


def test_graphics_errors(machine):
    for cmd in ("wall 0123", "dma 1 2 0123456789abcdef0", "fill 0 1 2 3", "blit 1 2 3 4 x 6"):
        assert run(machine, f"~{cmd};")[0] == "ERR"
    for cmd in (
        "wall 0123456789abcdeZ",
        "dma 249 0 0123456789abcdef",
        "fill 1 0 0 1 2",
        "fill 0 1 1 0 2",
        "blit 0 0 0 0 0 1",
        "blit 0 0 0 0 1 17",
        "blit 250 0 0 0 8 1",
        "blit 0 0 0 250 1 8",
    ):
        assert run(machine, f"~{cmd};")[0] == "[RANGE]"
