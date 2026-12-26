"""Dashed quadratic arrows with a variable cut at the gold ring."""

from collections.abc import Callable, Iterator, Sequence
from functools import cache
from itertools import groupby, product
from math import ceil, floor
from typing import TYPE_CHECKING, cast

from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib.tables._g_l_y_f import Glyph
from fontTools.ttLib.tables.TupleVariation import TupleVariation

from src.display.games.bow_art import PIXEL
from src.display.games.variations import axis_terms, normalize
from src.font.color import gradient

if TYPE_CHECKING:
    from src.display.framebuffer import Framebuffer

type Contact = tuple[int, int, int] | None
type Region = dict[str, tuple[float, float, float]]
type Part = tuple[str, list[tuple[str, int]]]

LAUNCH = (2400, 9100)
SEGMENTS = 20
# Even at maximum range the nearest ring is beyond the first five dash centers.
# Share those layers and group the remaining colors to fit the glyph ID space.
PREFIX = range(5)
BANDS = (range(5, 10), range(10, 15), range(15, SEGMENTS))
TRAIL_COLORS = gradient(
    ("414C82", "59578A", "695989", "9D607B", "CB8049"), len(PREFIX) + len(BANDS)
)


def shot(x: int, y: int) -> tuple[int, int]:
    """Return the range and apex height for the two cursor coordinates."""
    return 4000 + 20 * x, 2000 + 20 * y


def _outline(top: int, x: int, y: int, band: range) -> Glyph:
    """Give each dash two quadratic edges and extend the last one into a tip."""
    reach, height = shot(x, y)

    def point(u: float) -> tuple[float, float]:
        return (LAUNCH[0] + reach * u, top - LAUNCH[1] + 4 * height * u * (1 - u))

    def edge(p: tuple[float, float], u: float, side: int) -> tuple[int, int]:
        return round(p[0]) + side * round(76 * (1 - 2 * u)), round(p[1]) - side * 65

    pen = TTGlyphPen(None)
    for index in band:
        last = index == SEGMENTS - 1
        t0 = (index + 0.18) / SEGMENTS
        t1 = 0.983 if last else (index + 0.82) / SEGMENTS
        p0, p2 = point(t0), point(t1)
        span = t1 - t0
        p1 = (p0[0] + reach * span / 2, p0[1] + 2 * height * (1 - 2 * t0) * span)
        mid = (t0 + t1) / 2
        pen.moveTo(edge(p0, t0, -1))
        pen.qCurveTo(edge(p1, mid, -1), edge(p2, t1, -1))
        if last:
            # The center of the wings follows the tangent (reach, -4*height).
            tx, ty = point(1)
            wx, wy = round(tx - 0.023 * reach), round(ty + 0.092 * height)
            pen.lineTo((wx + 195, wy + 90))
            pen.lineTo((tx, ty))
            pen.lineTo((wx - 195, wy - 90))
        pen.lineTo(edge(p2, t1, 1))
        pen.qCurveTo(edge(p1, mid, 1), edge(p0, t0, 1))
        pen.closePath()
    return pen.glyph()


def _contact(distance: float, height: int, x: int, side: int) -> Contact:
    """Invert the parabola at the ring plane for one rim, at cursor X.

    The opening is four pixels high on each side of center and the outer
    radius is seven. Include half a pixel for the stroke. Snap the extra
    height needed to reach the higher edge to one pixel, then use the same
    scale for both edges so neighboring X values share a gvar region.
    """
    t = distance / shot(x, 0)[0]
    if t >= 1:
        return None
    upper = height + side * 550 + 200
    extra = upper / (4 * t * (1 - t)) - upper
    scale = 1 + round(extra / PIXEL) * PIXEL / upper
    low = max(0, ceil(((upper - 400) * scale - 2000) / 20))
    high = min(255, floor((upper * scale - 2000) / 20))
    if low > high:
        return None
    return low, high, round(t * SEGMENTS)


def _terms(tag: str, low: int, high: int) -> Iterator[tuple[Region, int, bool]]:
    # Adjacent samples meet halfway between integer slider positions. A
    # single F2Dot14 transition avoids both holes and double clipping.
    left = -16384 if low == 0 else round(normalize(low - 0.5) * 16384)
    right = 16384 if high == 255 else round(normalize(high + 0.5) * 16384) - 1
    for region, sign in axis_terms(tag, left, right):
        yield region, sign, False
        if not region:
            # The constant term spans both sides of the default. Include
            # the variation of the open dash on each side as well.
            yield {tag: (-1, -1, 0)}, 1, True
            yield {tag: (0, 1, 1)}, 1, True


def _cuts(
    band: range, contacts: Sequence[Contact]
) -> Iterator[tuple[int, Region, int, bool, bool]]:
    """Coalesce cursor columns that hide the same suffix of this color."""

    def region(column: int) -> Contact:
        contact = contacts[column]
        if contact is None or contact[2] >= band.stop:
            return None
        low, high, first = contact
        return low, high, max(first, band.start)

    for bounds, columns in groupby(range(256), region):
        if bounds is None:
            continue
        low, high, first = bounds
        span = list(columns)
        xterms = _terms("CURX", span[0], span[-1])
        yterms = _terms("CURY", low, high)
        for (xr, xs, dx), (yr, ys, dy) in product(xterms, yterms):
            # X and Y motion are independent, so there is no XY cross term.
            if not (dx and dy):
                yield first, xr | yr, xs * ys, dx, dy


def _motion(base: Glyph, top: int, band: range) -> Iterator[TupleVariation]:
    """The four masters translate every point independently in X and Y."""
    for axis, low, high in (("CURX", (0, 128), (255, 128)), ("CURY", (128, 0), (128, 255))):
        for peak, coords in ((-1, low), (1, high)):
            master = _outline(top, *coords, band)
            deltas = [
                (
                    master.coordinates[i][0] - base.coordinates[i][0],
                    master.coordinates[i][1] - base.coordinates[i][1],
                )
                for i in range(len(master.coordinates))
            ]
            yield TupleVariation({axis: (min(0, peak), peak, max(0, peak))}, deltas + [(0, 0)] * 4)


def _clip(
    base: Glyph, motion: list[TupleVariation], band: range, contacts: Sequence[Sequence[Contact]]
) -> None:
    # Closing the stroke onto its curved centerline can still leave a hairline
    # when rasterized. Collapse each dash to its first point instead. Evaluate
    # the moving points at the corners of each region for bilinear interpolation.
    masters = [cast(Sequence[tuple[float, float]], variation.coordinates) for variation in motion]

    @cache
    def collapse(first: int, axis: int, peak: float, relative: bool) -> list[int]:
        shift = masters[axis * 2 + (peak > 0)]
        coords = [
            (0 if relative else point[axis]) + abs(peak) * shift[i][axis]
            for i, point in enumerate(cast(Sequence[tuple[float, float]], base.coordinates))
        ]
        deltas = [0] * (len(coords) + 4)
        begin = 0
        for dash, end in zip(band, base.endPtsOfContours, strict=True):
            if dash >= first:
                for i in range(begin + 1, end + 1):
                    deltas[i] = round(coords[begin] - coords[i])
            begin = end + 1
        return deltas

    default = None
    zeros = [0] * (len(base.coordinates) + 4)
    for side in contacts:
        for first, axes, sign, dx, dy in _cuts(band, side):
            px = axes["CURX"][1] if "CURX" in axes else 0
            py = axes["CURY"][1] if "CURY" in axes else 0
            xs = zeros if dy else collapse(first, 0, px, dx)
            ys = zeros if dx else collapse(first, 1, py, dy)
            deltas = [(x * sign, y * sign) for x, y in zip(xs, ys, strict=True)]
            if axes:
                motion.append(TupleVariation(axes, deltas))
            else:
                default = deltas
    # Compute every delta from the open arrow before putting a collision
    # at the default axis location into the glyf outline itself.
    if default is not None:
        for i, (x, y) in enumerate(cast(Sequence[tuple[float, float]], base.coordinates)):
            dx, dy = default[i]
            base.coordinates[i] = (x + dx, y + dy)


def install(
    video: Framebuffer, variations: dict[str, list[TupleVariation]]
) -> Callable[[int, int, int], list[Part]]:
    """Share the start of the shot and clip the remaining color bands."""
    top = video.top(0)
    palette = len(video.colors)
    video.colors.extend(TRAIL_COLORS)

    def make(
        name: str, band: range, origin: int, contacts: Sequence[Sequence[Contact]] = ()
    ) -> str:
        glyph = video.cpu.g(name, internal=False)
        base = _outline(top, 128, 128, band)
        motion = list(_motion(base, top, band))
        if contacts:
            _clip(base, motion, band, contacts)
        base.coordinates.translate((-origin, 0))
        video.outlines[glyph] = base
        variations[glyph] = motion
        return glyph

    @cache
    def prefix(x: int, origin: int) -> Part:
        mono = make(f"bow.start{x}", PREFIX, origin)
        return mono, [
            (make(f"bow.start{x}.{i}", range(i, i + 1), origin), palette + i) for i in PREFIX
        ]

    def arrow(x: int, y: int, origin: int) -> list[Part]:
        reach, height = shot(x, y)
        contacts = [[_contact(reach / 2, height, u, side) for u in range(256)] for side in (-1, 1)]
        parts = [prefix(x, origin)]
        for i, band in enumerate(BANDS):
            name = make(f"bow.trail{x}_{y}.{i}", band, origin, contacts)
            parts.append((name, [(name, palette + len(PREFIX) + i)]))
        return parts

    return arrow
