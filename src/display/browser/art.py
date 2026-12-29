"""Small vector primitives for the browser, measured from the screen's top left."""

import itertools
from collections.abc import Sequence
from functools import cache
from math import cos, hypot, pi, sin
from typing import TYPE_CHECKING

from fontTools.pens.reverseContourPen import ReverseContourPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.svgLib.path import parse_path
from fontTools.ttLib.tables._g_l_y_f import Glyph

from src.display.quantum_art import FONT
from src.display.types import Point
from src.font import outlines
from src.font.color import Color, Fill

if TYPE_CHECKING:
    from src.display.framebuffer import Framebuffer

# Text adjusts to the light and dark terminal palettes. Small accents use the
# RGB332 palette directly. Keep those indices separate even when numerically equal.
INK, MUTED = Color.TEXT, Color.SEPARATOR
LINK, POSITIVE, ERROR, PURPLE = Color.NUMBER, Color.SUCCESS, Color.ERROR, Color.COMMAND
RED, GOLD, GREEN = 229, 248, 53
PIXELS = FONT | {
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    "W": ("10001", "10001", "10001", "10101", "10101", "10101", "01010"),
    " ": ("000",) * 7,
}


@cache
def face(bold: bool) -> dict[str, Glyph]:
    # Extra characters are part of fixed page artwork, outside the ASCII FIFO.
    source = outlines.BOLD_SOURCE if bold else outlines.SOURCE
    chars = [*map(chr, range(32, 127)), *("ñçê" if bold else "’")]
    return outlines.load(source, bold=bold, chars=chars)


class Drawing:
    """Emit one zero-advance glyph per ink, with identical mono and COLR geometry."""

    def __init__(self, video: Framebuffer) -> None:
        self.video, self.top = video, video.top(0)
        self.pens: dict[tuple[bool, int], TTGlyphPen] = {}
        self.backgrounds: dict[TTGlyphPen, dict[int, TTGlyphPen]] = {}
        self.inks: dict[Fill, int] = {}

    def color(self, fill: Fill) -> int:
        """Share an exact fill across the pages and their tab icons."""
        if fill not in self.inks:
            self.inks[fill] = len(self.video.colors)
            self.video.colors.append(fill)
        return self.inks[fill]

    def pen(self, color: int, *, behind: int | None = None) -> TTGlyphPen:
        if behind is not None:
            # COLR-only underlays share one outline per fill and base glyph.
            pens = self.backgrounds.setdefault(self.pen(behind), {})
            if color not in pens:
                pens[color] = TTGlyphPen(None)
            return pens[color]
        key = isinstance(color, Color), color
        if key not in self.pens:
            self.pens[key] = TTGlyphPen(None)
        return self.pens[key]

    def save(self, name: str, *, layered: bool = False, mark: bool = False) -> list[str]:
        """Give opaque artwork one ordered COLR stack and a foreground-only fallback."""
        result: list[str] = []
        stack = []
        for i, ((_, color), pen) in enumerate(self.pens.items()):
            glyph = (
                next(self.video.layer_ids)
                if layered
                else self.video.cpu.g("web." + name + (f".{i}" if i else ""), internal=mark)
            )
            self.video.outlines[glyph] = pen.glyph()
            layers = stack if layered else []
            for fill, underlay in self.backgrounds.pop(pen, {}).items():
                paper = next(self.video.layer_ids)
                self.video.outlines[paper] = underlay.glyph()
                layers.append((paper, fill))
            layers.append((glyph, color))
            if not layered:
                self.video.layers[glyph] = layers
            result.append(glyph)
        self.pens.clear()
        if not layered:
            return result
        # Separate glyphs can be reordered by renderers that batch small outlines.
        page = self.video.cpu.g("web." + name, internal=mark)
        composite = TTGlyphPen(self.video.outlines)
        for part in result:
            composite.addComponent(part, (1, 0, 0, 1, 0, 0))
        self.video.outlines[page] = composite.glyph()
        self.video.layers[page] = stack
        return [page]

    def path(
        self,
        data: str,
        x: float,
        y: float,
        scale: float,
        color: int,
        backing: Sequence[tuple[int, str]] = (),
    ) -> None:
        """Place a quadratic path and its COLR-only backgrounds at the same scale."""
        pen = self.pen(color)
        transform = (scale, 0, 0, -scale, x, self.top - y)
        parse_path(data, TransformPen(pen, transform))
        for fill, path in backing:
            parse_path(path, TransformPen(self.pen(fill, behind=color), transform))

    def polygon(self, points: Sequence[Point], color: int = INK, *, hole: bool = False) -> None:
        # Clockwise ink in screen coordinates, counterclockwise counters.
        area = sum(
            x * points[(i + 1) % len(points)][1] - y * points[(i + 1) % len(points)][0]
            for i, (x, y) in enumerate(points)
        )
        if (area < 0) != hole:
            points = points[::-1]
        pen = self.pen(color)
        for i, (x, y) in enumerate(points):
            (pen.lineTo if i else pen.moveTo)((x, self.top - y))
        pen.closePath()

    def line(self, points: Sequence[Point], weight: int = 48, color: int = INK) -> None:
        for (x, y), (u, v) in itertools.pairwise(points):
            scale = weight / (2 * hypot(u - x, v - y))
            dx, dy = (v - y) * scale, (x - u) * scale
            self.polygon(
                [(x + dx, y + dy), (u + dx, v + dy), (u - dx, v - dy), (x - dx, y - dy)], color
            )
        for x, y in points[1:-1]:
            self.dot(x, y, weight / 2, color)

    def box(
        self,
        x: float,
        y: float,
        w: float,
        h: float,
        color: int = INK,
        *,
        radius: float = 0,
        stroke: int = 0,
        hole: bool = False,
        behind: int | None = None,
    ) -> None:
        pen = self.pen(color, behind=behind)
        if not radius:
            x0, x1 = (x + w, x) if hole else (x, x + w)
            outlines.rectangle(pen, x0, self.top - y - h, x1, self.top - y)
        else:
            r = min(radius, w / 2, h / 2)
            a, b = self.top - y, self.top - y - h
            p, q, d = (x + w, x, -r) if hole else (x, x + w, r)
            pen.moveTo((p + d, a))
            pen.lineTo((q - d, a))
            pen.qCurveTo((q, a), (q, a - r))
            pen.lineTo((q, b + r))
            pen.qCurveTo((q, b), (q - d, b))
            pen.lineTo((p + d, b))
            pen.qCurveTo((p, b), (p, b + r))
            pen.lineTo((p, a - r))
            pen.qCurveTo((p, a), (p + d, a))
            pen.closePath()
        if stroke:
            self.box(
                x + stroke,
                y + stroke,
                w - 2 * stroke,
                h - 2 * stroke,
                color,
                radius=max(radius - stroke, 0),
                hole=True,
                behind=behind,
            )

    def dot(
        self,
        x: float,
        y: float,
        radius: float,
        color: int = INK,
        *,
        stroke: int = 0,
        hole: bool = False,
        behind: int | None = None,
    ) -> None:
        # Eight tangent quadratics give smooth circles even at globe scale.
        pen = self.pen(color, behind=behind)
        step = -pi / 4 if hole else pi / 4
        outer = radius / cos(step / 2)
        pen.moveTo((x + radius, self.top - y))
        for i in range(8):
            mid, end = (i + 0.5) * step, (i + 1) * step
            pen.qCurveTo(
                (x + outer * cos(mid), self.top - y - outer * sin(mid)),
                (x + radius * cos(end), self.top - y - radius * sin(end)),
            )
        pen.closePath()
        if stroke:
            self.dot(x, y, radius - stroke, color, hole=True, behind=behind)

    def text(
        self,
        value: str,
        x: float,
        y: float,
        size: int,
        color: int = INK,
        *,
        bold: bool = False,
        center: bool = False,
        width: float = 1,
        max_width: int | None = None,
        hole: bool = False,
    ) -> None:
        """Set Geist Mono at a top-left origin using its 700-unit cap height."""
        font = face(bold)
        sy, sx = size / 1000, size * width / 1000
        if max_width:
            sx = min(sx, max_width / (len(value) * outlines.ADVANCE))
        step = outlines.ADVANCE * sx
        if center:
            x -= len(value) * step / 2
        target = ReverseContourPen(self.pen(color)) if hole else self.pen(color)
        for ch in value:
            if ch != " ":
                pen = TransformPen(target, (sx, 0, 0, sy, x, self.top - y - 700 * sy))
                font[outlines.component_name(ch, bold=bold)].draw(pen, font)
            x += step

    def pixels(self, rows: Sequence[str], x: int, y: int, size: int, color: int = INK) -> None:
        """Merge runs down adjacent rows to avoid seams and reduce gvar data."""
        runs: dict[tuple[int, int], int] = {}
        for j, row in enumerate((*rows, "")):
            spans = set()
            start = None
            for i, bit in enumerate(row + "0"):
                if bit == "1" and start is None:
                    start = i
                elif bit != "1" and start is not None:
                    spans.add((start, i))
                    start = None
            for a, b in sorted(runs.keys() - spans):
                first = runs.pop((a, b))
                self.box(x + a * size, y + first * size, (b - a) * size, (j - first) * size, color)
            for span in spans:
                runs.setdefault(span, j)

    def label(
        self, value: str, x: int, y: int, unit: int, color: int = INK, *, center: bool = False
    ) -> None:
        if center:
            x -= (sum(len(PIXELS[ch][0]) + 1 for ch in value) - 1) * unit // 2
        for ch in value:
            rows = PIXELS[ch]
            self.pixels(rows, x, y, unit, color)
            x += (len(rows[0]) + 1) * unit

    def button(self, value: str, x: int, y: int, w: int, color: int = LINK) -> None:
        self.box(x, y, w, 890, color, radius=155, stroke=50)
        size = min(475, (w - 650) * 1000 // (len(value) * outlines.ADVANCE))
        self.text(value, x + w / 2, y + (890 - size * 0.7) / 2, size, color, bold=True, center=True)
