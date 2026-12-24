"""Static calibration cards in pixel and quadratic-outline form."""

PIXEL_PALETTE = {
    "a": "10151e",
    "b": "eee9dc",
    "c": "e8c45f",
    "d": "6cc5c5",
    "e": "68af78",
    "f": "b874ac",
    "g": "d66c67",
    "h": "607fc1",
    "i": "535b64",
    "j": "949b9c",
    "k": "c6c8c1",
}
PIXEL_INK = "adfh"


def pixel_frame(i: int) -> list[str]:
    """Return a television-style color, grayscale, and resolution card."""
    rows = [list("a" * 128) for _ in range(96)]

    def rect(x, y, w, h, color):
        for row in rows[y : y + h]:
            row[x : x + w] = [color] * w

    # Thin neutral frame and seven equal-width color bars.
    rect(3, 3, 122, 90, "b")
    rect(5, 5, 118, 86, "a")
    for n, color in enumerate("bcdefgh"):
        rect(8 + 16 * n, 8, 16, 42, color)
    # Registration band, neutral steps, and alternating frequency combs.
    for n, color in enumerate("ahgfedcb"):
        rect(8 + 14 * n, 52, 14, 5, color)
    for n, color in enumerate("aijkb"):
        rect(8 + 12 * n, 61, 12, 11, color)
    rect(72, 61, 48, 11, "b")
    for x in range(72, 88, 2):
        rect(x, 61, 1, 11, "a")
    for x in range(88, 104, 4):
        rect(x, 61, 2, 11, "a")
    for x in range(104, 120, 8):
        rect(x, 61, 4, 11, "a")
    rect(8, 77, 112, 10, "b")
    for y in range(77, 87, 2):
        rect(8, y, 35, 1, "a")
    for y in range(77, 87, 4):
        rect(46, y, 35, 2, "a")
    rect(84, 77, 36, 5, "a")
    return ["".join(row) for row in rows]


VECTOR_PALETTE = {
    "a": "f2eee4",  # warm paper
    "b": "d4d8d2",  # light construction grid
    "c": "31556a",  # main geometry
    "d": "d57a63",  # warm accents
    "e": "52958f",  # cool accents
}
VECTOR_INK = "cde"


def _circle(cx, cy, r):
    # Eight quadratic arcs, with tangent-intersection control points.
    k = 0.4142135623730951
    q = 0.7071067811865476
    return [
        (cx + r, cy),
        (cx + r, cy + k * r, cx + q * r, cy + q * r),
        (cx + k * r, cy + r, cx, cy + r),
        (cx - k * r, cy + r, cx - q * r, cy + q * r),
        (cx - r, cy + k * r, cx - r, cy),
        (cx - r, cy - k * r, cx - q * r, cy - q * r),
        (cx - k * r, cy - r, cx, cy - r),
        (cx + k * r, cy - r, cx + q * r, cy - q * r),
        (cx + r, cy - k * r, cx + r, cy),
    ]


def _ring(cx, cy, radius, thickness):
    # Reverse the inner contour to cut a hole under the nonzero winding rule.
    outer = _circle(cx, cy, radius)
    inner = _circle(cx, cy, radius - thickness)
    start = inner[0]
    points = [start]
    previous = start
    pieces = []
    for cx1, cy1, x, y in inner[1:]:
        pieces.append((cx1, cy1, *previous))
        previous = (x, y)
    points.extend(reversed(pieces))
    return [outer, points]


def _rect(x, y, width, height):
    return [(x, y), (x + width, y), (x + width, y + height), (x, y + height)]


def vector_frame(i: int) -> dict[str, list]:
    """Return alignment marks, concentric rings, and calibration ticks."""
    grid = [_rect(x, 7, 0.4, 82) for x in (32, 48, 64, 80, 96)]
    grid += [_rect(8, y, 112, 0.4) for y in (24, 36, 48, 60, 72)]
    ink = []
    for r, thickness in ((30, 1.2), (22, 0.8), (12, 1)):
        ink.extend(_ring(64, 48, r, thickness))
    ink += [_rect(63.5, 12, 1, 72), _rect(28, 47.5, 72, 1)]
    # Four L-shaped alignment marks frame the card.
    for x, sx in ((8, 1), (120, -1)):
        for y, sy in ((8, 1), (88, -1)):
            ink.append(_rect(x if sx > 0 else x - 10, y - 0.75, 10, 1.5))
            ink.append(_rect(x - 0.75, y if sy > 0 else y - 10, 1.5, 10))
    for offset in range(-24, 25, 6):
        length = 4 if offset % 12 == 0 else 2
        ink.append(_rect(63.5 + offset, 47 - length, 1, 2 * length))
        ink.append(_rect(63 - length, 47.5 + offset, 2 * length, 1))
    return {
        "a": [_rect(0, 0, 128, 96)],
        "b": grid,
        "c": ink,
        "d": [_rect(12, 41, 8, 14), _rect(108, 41, 8, 14)],
        "e": [_rect(57, 6, 14, 5), _rect(57, 85, 14, 5)],
    }
