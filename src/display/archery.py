"""A two-axis archery range, selected by the shell's mixed seed."""

from fontTools.pens.ttGlyphPen import TTGlyphPen

from ..font.color import rgba
from . import archery_art as art
from . import archery_trail as trail
from .radar_ink import ink_glyph, ink_variations

# Two independent four-bit coordinates. Adjacent hit bands never overlap.
RANGES = range(15, 241, 15)
HEIGHTS = range(10, 236, 15)
TOLERANCE = 6
HIT = (
    "100010111011111",
    "100010010000100",
    "111110010000100",
    "100010010000100",
    "100010111000100",
)


def celebration(top, reach, height):
    """Pixel lettering and sparks that expand only on a double hit."""
    rects = []

    def box(x, y, w, h):
        rects.append(((x, y), (x + w, y), (x + w, y + h), (x, y + h)))

    for row, line in enumerate(HIT):
        for col, bit in enumerate(line):
            if bit == "1":
                box(4900 + col * 200, 500 + row * 200, 200, 200)
    x, y = trail.LAUNCH
    for cx, cy in ((x + reach // 2, y - height), (x + reach, y)):
        for dx, dy in ((-1050, -650), (1050, -650), (-1000, 600), (1000, 600)):
            box(cx + dx - 250, cy + dy - 50, 500, 100)
            box(cx + dx - 50, cy + dy - 250, 100, 500)
    return ink_glyph((), rects, top)


class Archery:
    def __init__(self, cpu):
        self.starts = tuple(cpu.g(f"bow.range{x}") for x in RANGES)
        self.heights = tuple(cpu.g(f"bow.height{y}") for y in HEIGHTS)
        self.variations = {}

    @staticmethod
    def fold(byte):
        """Use both nibbles of one mixed seed byte for a coordinate."""
        return (byte ^ (byte >> 4)) & 15

    def scanout(self, video):
        top = video.top(0)
        palette = {key: len(video.colors) + i for i, key in enumerate(art.PALETTE)}
        video.colors.extend(map(rgba, art.PALETTE.values()))

        c = video.cpu

        def glyph(name, outline, dx=0, width=0):
            name = c.g("bow." + name, width=width, internal=False)
            if dx:
                outline.coordinates.translate((dx, 0))
            video.outlines[name] = outline
            return name

        def pixels(name, picture, dx=0):
            mono = glyph(name, picture.mono.glyph(), dx)
            layers = [
                (glyph(f"{name}.{key}", picture.layers[key].glyph(), dx), palette[key])
                for key in palette
                if key in picture.layers
            ]
            return mono, layers

        def composite(names, dx=0):
            pen = TTGlyphPen(video.outlines)
            for name in names:
                pen.addComponent(name, (1, 0, 0, 1, dx, 0))
            return pen.glyph()

        scene, paints = pixels("scene", art.landscape(top))
        arrow = trail.install(video, self.variations)
        rings = {}
        for y in HEIGHTS:
            back, front = art.ring(top, trail.LAUNCH, trail.shot(0, y)[1])
            rings[y] = pixels(f"back{y}", back), pixels(f"front{y}", front)

        screens, select = {}, []
        for marker, x in zip(self.starts, RANGES, strict=True):
            reach = trail.shot(x, 0)[0]
            # Put the pen at the ring center. Each row of rings is then
            # shared across all ranges, including in COLRv0 (no transforms).
            origin = trail.LAUNCH[0] + reach // 2
            space = c.g(f"bow.offset{x}", width=origin, internal=False)
            screens[marker] = [video.margin, space]
            field = (
                glyph(f"field{x}", composite([scene], -origin)),
                [
                    (glyph(f"field{x}.{i}", composite([part], -origin)), color)
                    for i, (part, color) in enumerate(paints)
                ],
            )
            target = pixels(f"target{x}", art.target(top, trail.LAUNCH, reach), -origin)
            boards = {}
            for row, y in zip(self.heights, HEIGHTS, strict=True):
                outline, deltas = celebration(top, reach, trail.shot(x, y)[1])
                hit = glyph(f"hit{x}_{y}", outline, -origin)
                self.variations[hit] = ink_variations(deltas, (x, y), TOLERANCE)
                back, front = rings[y]
                # Keep all ink in one base glyph. Renderers can batch marks
                # separately and otherwise paint the sky over the arrow.
                parts = [
                    field,
                    target,
                    back,
                    *arrow(x, y, origin),
                    front,
                    (hit, [(hit, palette["K"])]),
                ]
                board = glyph(
                    f"board{x}_{y}", composite(part for part, _ in parts), width=12800 - origin
                )
                video.layers[board] = [layer for _, layers in parts for layer in layers]
                boards[row] = board
            select.append(c.a.rule(self.heights, c.sub(boards), back=[marker]))
        c.a.add(select, c.vis(self.starts, self.heights))
        c.multi(screens)
