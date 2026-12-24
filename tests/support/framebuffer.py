"""Helpers for decoding and checking the framebuffer."""

import uharfbuzz as hb

WIDTH = HEIGHT = 256
PITCH = 50
PALETTE_START = 7
COLORS = 256
TILE = 16
BITMAP = bytes.fromhex("81c02418a5064f01")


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


def bit(x, y):
    return 255 if BITMAP[y] & (128 >> x) else 0
