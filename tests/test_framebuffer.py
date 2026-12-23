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
COLORS = 1 << 14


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
    hb.shape(font, b)
    return [
        (i.codepoint, i.cluster, p.x_advance, p.y_advance, p.x_offset, p.y_offset)
        for i, p in zip(b.glyph_infos, b.glyph_positions, strict=True)
    ]


def run(machine, program):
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
        assert not name.startswith(("vio_", "vioB_", "vioDone_", "vhigh_", "vdata_"))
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
    return "".join(text), pixels, cols


def test_matching_layout(machine):
    mono, color, *_ = machine
    assert "COLR" not in mono and "CPAL" not in mono
    assert mono.getGlyphOrder() == color.getGlyphOrder()
    assert mono["hmtx"].metrics == color["hmtx"].metrics
    for tag in ("GSUB", "GPOS", "GDEF"):
        assert mono.getTableData(tag) == color.getTableData(tag)
    names = mono.getGlyphOrder()
    assert sum(name.startswith("vdata_") for name in names) == 256
    assert sum(name.startswith("vhigh_") for name in names) == 64
    assert not any(name.startswith("vpick_") for name in names)


def test_chart_and_color_capacity(machine):
    _, tt, *_ = machine
    text, pixels, columns = run(machine, "~vga;")
    assert text == "OK" and not pixels
    assert len(columns) == WIDTH
    used = {layer.colorID for name in columns for layer in tt["COLR"].ColorLayers[name]}
    assert used == set(range(PALETTE_START, PALETTE_START + COLORS))
    for palette in tt["CPAL"].palettes:
        assert len({palette[i].hex() for i in used}) == COLORS
        for code, rgb in [
            (0, "000000"),
            (15872, "FF0000"),
            (496, "00FF00"),
            (15, "0000FF"),
            (16383, "FFFFFF"),
        ]:
            assert palette[PALETTE_START + code].hex().upper() == "#" + rgb + "FF"


def foreground(code):
    """Apply BT.601 at half intensity before rounding RGB554 to CPAL bytes."""
    r, gb = divmod(code, 32 * 16)
    g, b = divmod(gb, 16)
    return 0.299 * (r / 31) + 0.587 * (g / 31) + 0.114 * (b / 15) >= 0.5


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
        assert ink_rows(glyf, "pixel_16383") == {0}
        for code in range(COLORS):
            name = f"pixel_{code}"
            assert [layer.colorID for layer in layers[name]] == [PALETTE_START + code]
            assert ink_rows(glyf, name) == ({0} if foreground(code) else set()), name


def test_chart_and_page_outlines(machine):
    mono, color, *_ = machine
    _, _, columns = run(machine, "~vga;")
    layers = color["COLR"].ColorLayers
    pages = {name for name in layers if name.startswith("testPage")}
    assert len(pages) == len(set(columns)) * (HEIGHT // 16)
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
    assert text == "OK | 00003FFF"
    assert pixels == {(WIDTH - 1, y): 16383 if y == 255 else 0 for y in range(240, 256)}
    assert run(machine, f"~vga {WIDTH - 1} 255;")[0] == "0"


def test_math_and_shared_memory(machine):
    # The child computes 122 * 122 after setting X=3, T=7, then stores ACC.
    program = r'~write p ^03"7rt"zW*\PH;run p;vga 3 7;'
    text, pixels, _ = run(machine, program)
    assert text == "OK | 14884"
    assert pixels[3, 7] == 122**2
    # Transfer in the other direction and inspect all four bytes.
    assert run(machine, r'~vga 3 7 12345;write p ^03"7rt\ROH;run p;')[0] == "OK | OK | 00003039"


def test_chart_copy_on_write(machine):
    last = WIDTH - 1
    program = f"~vga;vga {last} 255 5;vga {last} 254;vga {last} 255;vga {last - 1} 255;"
    text, pixels, _ = run(machine, program)
    assert text == "OK | OK | 16383 | 5 | 16383"
    assert pixels[last, 255] == 5 and pixels[last, 254] == 16383
    # The last two columns share a chart sample. Opening their final pages
    # must preserve all original rows except for the one overwritten pixel.
    _, color, *_ = machine
    columns = run(machine, "~vga;")[2]
    original = color["COLR"].ColorLayers[columns[last]]
    for x in (last - 1, last):
        for y in range(240, 256):
            code = original[y // 2].colorID - PALETTE_START
            assert pixels[x, y] == (5 if (x, y) == (last, 255) else code)


def test_overwrite_and_boundaries(machine):
    text, pixels, _ = run(machine, "~vga 15 15 73;vga 16 16 1555;vga 15 15 65545;vga 15 15;")
    assert text == "OK | OK | OK | 9"
    assert pixels[15, 15] == 9 and pixels[16, 16] == 1555
    assert run(machine, "~vga 255 255 16383;vga 255 255;")[0] == "OK | 16383"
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
    assert all(pixels[x, 0] == 16383 for x in range(10))
