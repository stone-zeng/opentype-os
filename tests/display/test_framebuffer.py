"""Probe the compiled CPU, memory, scanout and palettes with HarfBuzz."""

import pytest

from src.display.browser.sites import Brand
from src.display.games.bow_art import PALETTE
from src.display.games.radar import METER_COLORS
from src.display.games.trail import TRAIL_COLORS
from src.display.video import CLIPS, controls
from src.font.color import Gradient
from src.machine.isa import addr
from tests.support.fonts import Machine, color_layers
from tests.support.framebuffer import (
    BITMAP,
    COLORS,
    HEIGHT,
    PALETTE_START,
    PITCH,
    TILE,
    WIDTH,
    bit,
    foreground,
    ink_rows,
    rgb332,
    run,
)


def test_matching_layout(machine: Machine):
    mono, color, *_ = machine
    assert "COLR" not in mono and "CPAL" not in mono
    assert mono.getGlyphOrder() == color.getGlyphOrder()
    assert mono["hmtx"].metrics == color["hmtx"].metrics
    assert mono.reader is not None and color.reader is not None
    for tag in ("GSUB", "GPOS", "GDEF"):
        assert mono.reader[tag] == color.reader[tag]
    names = mono.getGlyphOrder()
    assert sum(name.startswith("pixel_") for name in names) == COLORS
    assert sum(name.startswith("ramBus_") for name in names) == COLORS
    assert not any(name.startswith(("vy_", "vdata_")) for name in names)
    assert not any(name.startswith(("vhigh_", "vpick_")) for name in names)


def test_chart_and_color_capacity(machine: Machine):
    _, tt, *_ = machine
    text, pixels, columns = run(machine, "$vga;")
    assert text == "OK" and not pixels
    assert columns == [f"chart{x // TILE}" for x in range(WIDTH)]
    used = set()
    for x, name in enumerate(columns[::TILE]):
        layers = color_layers(tt)[name]
        assert len(layers) == HEIGHT // TILE
        for y, layer in enumerate(layers):
            blue = 2 * (y // 8) + x // 8
            assert layer.colorID == PALETTE_START + (x % 8) * 32 + (y % 8) * 4 + blue
            top = 6750 - y * TILE * PITCH
            assert ink_rows(tt["glyf"], layer.name) == set(range(top - TILE * PITCH, top, PITCH))
            used.add(layer.colorID)
    assert used == set(range(PALETTE_START, PALETTE_START + COLORS))
    for palette in tt["CPAL"].palettes:
        assert len(palette) == (
            PALETTE_START
            + COLORS
            + len(METER_COLORS)
            + len(PALETTE)
            + len(TRAIL_COLORS)
            + sum(len(clip.palette) + len(controls.PALETTE) for clip in CLIPS.values())
            + len(Brand)
            + 2
            * sum(
                isinstance(fill, Gradient)
                for clip in CLIPS.values()
                for fill in clip.palette.values()
            )
        )
        for code in range(COLORS):
            r, g, b = rgb332(code)
            color = palette[PALETTE_START + code]
            assert (color.red, color.green, color.blue, color.alpha) == (
                round(r * 255),
                round(g * 255),
                round(b * 255),
                255,
            )


def test_pixel_outlines(machine: Machine):
    mono, color, *_ = machine
    layers = color_layers(color)
    for font in (mono, color):
        glyf = font["glyf"]
        assert not ink_rows(glyf, "pixel_0")
        assert ink_rows(glyf, "pixel_255") == {0}
        for code in range(COLORS):
            name = f"pixel_{code}"
            assert [layer.colorID for layer in layers[name]] == [PALETTE_START + code]
            assert ink_rows(glyf, name) == ({0} if foreground(code) else set()), name


def test_chart_and_page_outlines(machine: Machine):
    mono, color, *_ = machine
    _, _, columns = run(machine, "$vga;")
    layers = color_layers(color)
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
def test_last_address(machine: Machine, launch: str):
    program = rf"$write p ^{addr(WIDTH - 1)}-t\P_\ROH;{launch} p;"
    text, pixels, _ = run(machine, program)
    assert text == "OK | 000000FF"
    assert pixels == {(WIDTH - 1, y): 255 if y == 255 else 0 for y in range(240, 256)}
    assert run(machine, f"$vga {WIDTH - 1} 255;")[0] == "0"


def test_math_and_shared_memory(machine: Machine):
    # The child computes 122 * 122 after setting X=3, T=7, then stores ACC.
    program = r'$write p ^03"7rt"zW*\PH;run p;vga 3 7;'
    text, pixels, _ = run(machine, program)
    assert text == "OK | 36"
    assert pixels[3, 7] == 122**2 % 256
    # Load over 0xFFFFFFFF to verify that reads clear all three upper bytes.
    assert run(machine, r'$vga 3 7 201;write p ^03"7rt_-\ROH;run p;')[0] == "OK | OK | 000000C9"


def test_chart_copy_on_write(machine: Machine):
    last = WIDTH - 1
    program = f"$vga;vga {last} 255 5;vga {last} 254;vga {last} 255;vga {last - 1} 255;"
    text, pixels, _ = run(machine, program)
    assert text == "OK | OK | 255 | 5 | 255"
    assert pixels[last, 255] == 5 and pixels[last, 254] == 255
    # The last two columns share a chart sample. Opening their final pages
    # must preserve all original rows except for the one overwritten pixel.
    _, color, *_ = machine
    columns = run(machine, "$vga;")[2]
    original = color_layers(color)[columns[last]]
    for x in (last - 1, last):
        for y in range(240, 256):
            code = original[y // TILE].colorID - PALETTE_START
            assert pixels[x, y] == (5 if (x, y) == (last, 255) else code)


def test_overwrite_and_boundaries(machine: Machine):
    text, pixels, _ = run(machine, "$vga 15 15 73;vga 16 16 511;vga 15 15 65545;vga 15 15;")
    assert text == "OK | OK | OK | 9"
    assert pixels[15, 15] == 9 and pixels[16, 16] == 255
    assert run(machine, "$vga 255 255 255;vga 255 255;")[0] == "OK | 255"
    assert run(machine, "$vga 0 0 255;vga 0 0 256;vga 0 0;")[0] == "OK | OK | 0"
    for x, y in [(-1, 0), (WIDTH, 0), (0, HEIGHT), (0, -1)]:
        assert run(machine, f"$vga {x} {y} 9;") == ("[RANGE]", {}, [])
    assert run(machine, "$vga 1 2 red;") == ("ERR", {}, [])


def test_terminal_unchanged_until_power(machine: Machine):
    assert run(machine, "$mkdir d;cd d;pwd;calc 13 * 12;") == ("OK | OK | /d | 156", {}, [])
    assert run(machine, r"$echo \P;") == (r"\P", {}, [])


def test_full_file_of_horizontal_writes(machine: Machine):
    code = "-" + ">".join([r"\P"] * 10) + "H"
    assert len(code) == 31
    text, pixels, _ = run(machine, f"$write p {code};run p;")
    assert text == "OK"
    assert {k for k, v in pixels.items() if v} == {(x, 0) for x in range(10)}
    assert all(pixels[x, 0] == 255 for x in range(10))


def test_full_redraw(machine: Machine):
    start = "$vga;vga 17 18 99;"
    wall = start + f"wall {BITMAP.hex().upper()};vga 17 18;"
    text, *_ = run(machine, wall, expected_frame=lambda x, y: bit(x // 32, y // 32))
    assert text == "OK | OK | OK | 255"
    clear = start + "fill 0 0 255 255 42;vga 17 18;"
    assert run(machine, clear, expected_frame=lambda x, y: 42)[0] == "OK | OK | OK | 42"


def test_overlapping_fills(machine: Machine):
    program = "$vga 4 12 81;fill 4 13 251 133 17;fill 63 64 98 143 223;fill 64 60 64 144 124;"

    def expected(x: int, y: int) -> int:
        if x == 64 and 60 <= y <= 144:
            return 124
        if 63 <= x <= 98 and 64 <= y <= 143:
            return 223
        if 4 <= x <= 251 and 13 <= y <= 133:
            return 17
        return 81 if (x, y) == (4, 12) else 0

    assert run(machine, program, expected_frame=expected)[0] == "OK | OK | OK | OK"


def test_width_fill_colored_background(machine: Machine):
    program = "$fill 0 0 255 255 3;fill 0 0 255 127 224;"
    assert run(machine, program, expected_frame=lambda x, y: 224 if y < 128 else 3)[0] == "OK | OK"


@pytest.mark.parametrize("source,target", [((13, 14), (15, 15)), ((15, 15), (13, 14))])
def test_dma_and_overlapping_blit(
    machine: Machine, source: tuple[int, int], target: tuple[int, int]
):
    program = f"$fill 0 0 255 255 73;dma 13 14 {BITMAP.hex()};"

    def original(x: int, y: int) -> int:
        return bit(x - 13, y - 14) if 13 <= x < 21 and 14 <= y < 22 else 73

    def copied(x: int, y: int) -> int:
        sx, sy = source
        tx, ty = target
        if tx <= x < tx + 16 and ty <= y < ty + 16:
            return original(x - tx + sx, y - ty + sy)
        return original(x, y)

    assert run(machine, program, expected_frame=original)[0] == "OK | OK"
    program += f"blit {source[0]} {source[1]} {target[0]} {target[1]} 16 16;"
    assert run(machine, program, expected_frame=copied)[0] == "OK | OK | OK"


@pytest.mark.parametrize("height", [1, 3, 15, 16])
def test_blit_reuse_via_last_column(machine: Machine, height: int):
    # The destination starts one column earlier and one row lower. Keep
    # distinct values at the first and last byte across the page boundary.
    text = f"$vga 15 15 13;vga 30 {14 + height} 19;blit 15 15 14 16 16 {height};"
    output, pixels, _ = run(machine, text)
    assert output == "OK | OK | OK"
    assert {pos: value for pos, value in pixels.items() if value} == {
        (15, 15): 13,
        (14, 16): 13,
        (30, 14 + height): 19,
        (29, 15 + height): 19,
    }


@pytest.mark.parametrize(
    "source,target,width,height,pattern",
    [
        ((40, 40), (44, 40), 16, 16, "columns"),  # x < dx
        ((44, 40), (40, 40), 16, 16, "columns"),  # x > dx
        ((41, 40), (40, 44), 8, 8, "columns"),  # dx + 1 == x, sy < dy
        ((41, 44), (40, 40), 8, 8, "columns"),  # dx + 1 == x, sy > dy
        ((41, 40), (40, 40), 8, 8, "columns"),  # dx + 1 == x, sy == dy
        ((41, 40), (40, 44), 16, 16, "columns"),
        ((41, 44), (40, 40), 16, 16, "columns"),
        ((41, 40), (40, 40), 16, 16, "columns"),
        ((40, 40), (40, 44), 16, 16, "rows"),  # x == dx, sy < dy
        ((40, 44), (40, 40), 16, 16, "rows"),  # x == dx, sy > dy
        ((40, 40), (40, 40), 16, 16, "rows"),  # x == dx, sy == dy
        ((80, 80), (81, 80), 1, 1, "pixel"),
        ((82, 82), (82, 83), 1, 1, "pixel"),
        ((90, 90), (90, 91), 1, 16, "pixel"),
        ((92, 92), (93, 92), 16, 1, "pixel"),
        ((40, 14), (40, 10), 8, 8, "rows"),
    ],
)
def test_blit_overlap_directions_edges(
    machine: Machine,
    source: tuple[int, int],
    target: tuple[int, int],
    width: int,
    height: int,
    pattern: str,
):
    sx, sy = source
    tx, ty = target
    initial = {}
    commands = ["$fill 0 0 255 255 0;"]
    if pattern == "columns":
        for i in range(width):
            value = 17 + i
            commands.append(f"fill {sx + i} {sy} {sx + i} {sy + height - 1} {value};")
            for y in range(sy, sy + height):
                initial[sx + i, y] = value
    elif pattern == "rows":
        for i in range(height):
            value = 17 + i
            commands.append(f"fill {sx} {sy + i} {sx + width - 1} {sy + i} {value};")
            for x in range(sx, sx + width):
                initial[x, sy + i] = value
    else:
        for y in range(sy, sy + height):
            for x in range(sx, sx + width):
                value = 200 + (x - sx) + (y - sy)
                commands.append(f"vga {x} {y} {value};")
                initial[x, y] = value
    commands.append(f"blit {sx} {sy} {tx} {ty} {width} {height};")
    source_values = initial.copy()
    for y in range(height):
        for x in range(width):
            initial[tx + x, ty + y] = source_values.get((sx + x, sy + y), 0)

    assert run(machine, "".join(commands), expected_frame=lambda x, y: initial.get((x, y), 0))[0]


def test_child_process_graphics(machine: Machine):
    # A user program fills the inclusive square (48, 48)..(64, 64).
    fill = r'$write p "0\X\A"@\B\C_-\FH;run p;vga 48 48;vga 64 64;vga 65 65;'
    assert run(machine, fill)[0] == "OK | 255 | 255 | 0"
    # Copy from the child's lower-right corner towards the top left.
    blit = r'$write p "B\X\A"2\B\C"8r\D\Y\LH;vga 66 66 45;run p;vga 50 50;'
    assert run(machine, blit)[0] == "OK | OK | 45"


def test_repaint_after_bitmap_transfer(machine: Machine):
    program = f"$dma 0 0 {BITMAP.hex()};blit 0 0 248 248 8 8;wall ffffffffffffffff;vga 255 255;"
    assert run(machine, program, expected_frame=lambda x, y: 255)[0] == "OK | OK | OK | 255"


def test_graphics_errors(machine: Machine):
    for cmd in ("wall 0123", "dma 1 2 0123456789abcdef0", "fill 0 1 2 3", "blit 1 2 3 4 x 6"):
        assert run(machine, f"${cmd};")[0] == "ERR"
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
        assert run(machine, f"${cmd};")[0] == "[RANGE]"
