"""Radar labels, grid, treasure chest and fireworks in screen coordinates."""

from collections.abc import Iterator
from math import cos, hypot, pi, sin

from fontTools.pens.ttGlyphPen import TTGlyphPen

from src.font.outlines import rectangle

type Polygon = tuple[tuple[int, int], ...]
type Layers = tuple[list[Polygon], ...]

# A tiny single-stroke display alphabet, drawn as filled pixels.
FONT = {
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "D": ("11110", "10001", "10001", "10001", "10001", "10001", "11110"),
    "G": ("01111", "10000", "10000", "10111", "10001", "10001", "01111"),
    "I": ("111", "010", "010", "010", "010", "010", "111"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
}


def label_pixels(text: str, x: int, unit: int) -> Iterator[tuple[int, int]]:
    for letter in text:
        rows = FONT[letter]
        for row, bits in enumerate(rows):
            for col, bit in enumerate(bits):
                if bit == "1":
                    yield x + col * unit, row * unit
        x += (len(rows[0]) + 1) * unit


def label(pen: TTGlyphPen, text: str, x: int, y: int, unit: int) -> None:
    for left, down in label_pixels(text, x, unit):
        rectangle(pen, left, y - down - unit, left + unit, y - down)


def rings() -> list[Polygon]:
    """Return the radar's grid and dashed rings in screen coordinates."""
    contours = []
    for x in range(2000, 11001, 1500):
        for y in range(2000, 10001, 1600):
            contours.extend(
                [((x - 65, y - 65), (x + 65, y - 65), (x + 65, y + 65), (x - 65, y + 65))]
            )
    for radius in (1900, 3200, 4500):
        for n in range(24):
            angle = n * pi / 12
            x, y = 6400 + radius * cos(angle), 5900 - radius * sin(angle)
            dx, dy = -sin(angle), -cos(angle)
            nx, ny = cos(angle), -sin(angle)
            contours.append(
                tuple(
                    (round(x + along * dx + across * nx), round(y + along * dy + across * ny))
                    for along, across in ((-150, -50), (150, -50), (150, 50), (-150, 50))
                )
            )
    return contours


# Keep the smaller bursts clear of the frame, title and signal strip.
_CANDIDATES = tuple((x, y) for y in (2050, 4750, 7500, 9600) for x in (2200, 5000, 7800, 10800))


def _burst(
    layers: Layers,
    center: tuple[int, int],
    scale: int,
    phase: float,
    color_shift: int,
    inner_base: float = 0.48,
) -> None:
    """Draw trails and embers around an open center."""
    cx, cy = center
    for i in range(16):
        angle = phase + i * pi / 8
        ux, uy = cos(angle), sin(angle)
        vx, vy = -uy, ux
        # Stagger the ends of neighboring trails.
        inner = scale * (inner_base + 0.04 * (i % 3))
        outer = scale * (0.91 if i % 2 == 0 else 0.74)
        half_width = scale * (0.060 if i % 2 == 0 else 0.045)
        polygon = tuple(
            (round(cx + r * ux + w * vx), round(cy + r * uy + w * vy))
            for r, w in (
                (inner, -half_width),
                (outer, -half_width),
                (outer, half_width),
                (inner, half_width),
            )
        )
        layers[(i + color_shift) % 3].append(polygon)
        if i % 2 == 0:
            # Detached square embers give the burst a loose, irregular edge.
            distance = scale * (1.09 + 0.06 * (i % 3))
            x, y = cx + distance * ux, cy + distance * uy
            size = max(65, round(scale * 0.055))
            layers[(i + color_shift + 1) % 3].append(
                (
                    (round(x - size), round(y - size)),
                    (round(x + size), round(y - size)),
                    (round(x + size), round(y + size)),
                    (round(x - size), round(y + size)),
                )
            )


# Empty cells separate the raised lid, coins, metal bands and lock in monochrome.
_CHEST = (
    "....BBBBBBBBBBBBBBB....",
    "..BBOOORRRRRRRRROOOBB..",
    ".BOO...............OOB.",
    ".BO.BBBBBBBBBBBBBBB.OB.",
    ".BO.B.............B.OB.",
    ".BO.B.....OOO.....B.OB.",
    ".BO....OO.OOO.OO....OB.",
    "..B.OO.OOO...OOOO.OOB..",
    "...OOO....OOO....OOO...",
    ".......................",
    ".BBBBBBBB.....BBBBBBBB.",
    ".BOOOOOOO.OOO.OOOOOOOB.",
    "..BRR.OOR.O.O.ROO.RRB..",
    "..BRR.OOR.OOO.ROO.RRB..",
    "..BRR.OOR.....ROO.RRB..",
    "..BRR.OORRRRRRROO.RRB..",
    "..BRR.OORRRRRRROO.RRB..",
    "..BBBBBBBBBBBBBBBBBBB..",
    "...BB.............BB...",
)


def _chest(layers: Layers, x: int, y: int) -> None:
    pitch = 80
    left = x - len(_CHEST[0]) * pitch // 2
    top = y - len(_CHEST) * pitch // 2
    for row, pixels in enumerate(_CHEST):
        col = 0
        while col < len(pixels):
            color = pixels[col]
            end = col + 1
            while end < len(pixels) and pixels[end] == color:
                end += 1
            if color != ".":
                x0, y0 = left + col * pitch, top + row * pitch
                x1 = left + end * pitch
                layers[{"B": 0, "R": 1, "O": 2}[color]].append(
                    ((x0, y0), (x1, y0), (x1, y0 + pitch), (x0, y0 + pitch))
                )
            col = end


def fireworks(x: int, y: int) -> tuple[tuple[Polygon, ...], ...]:
    """Return blue, red and gold polygons around a target in screen coordinates."""
    main = (x, y)
    medium = max(_CANDIDATES, key=lambda p: hypot(p[0] - x, p[1] - y))
    small = max(
        _CANDIDATES,
        key=lambda p: min(
            hypot(p[0] - x, p[1] - y) - 2500, hypot(p[0] - medium[0], p[1] - medium[1]) - 1000
        ),
    )
    layers = ([], [], [])
    _burst(layers, main, 1950, pi / 16, 1, inner_base=0.62)
    _chest(layers, x, y)
    _burst(layers, medium, 900, pi / 24, 0)
    _burst(layers, small, 650, pi / 12, 2)
    return tuple(tuple(layer) for layer in layers)
