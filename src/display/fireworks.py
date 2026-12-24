"""Open treasure chest and fireworks in radar screen coordinates."""

from math import cos, hypot, pi, sin

# Keep the smaller bursts clear of the frame, title and signal strip.
_CANDIDATES = tuple((x, y) for y in (2050, 4750, 7500, 9600) for x in (2200, 5000, 7800, 10800))


def _burst(layers, center, scale, phase, color_shift, inner_base=0.48):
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


def _chest(layers, x, y):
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


def fireworks(x, y):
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
