"""Shared game contours and two-axis hit variations."""

from collections.abc import Sequence
from itertools import product
from math import ceil, floor

from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib.tables._g_l_y_f import Glyph
from fontTools.ttLib.tables.TupleVariation import TupleVariation

from src.display.types import Delta, VariationTerms


def ink_glyph(
    normal_contours: Sequence[Sequence[tuple[float, float]]],
    hit_contours: Sequence[Sequence[tuple[float, float]]],
    top: float,
) -> tuple[Glyph, list[Delta]]:
    """Make a default outline and record point deltas to its winning outline."""
    pen = TTGlyphPen(None)
    for contour in (*normal_contours, *hit_contours):
        pen.moveTo((contour[0][0], top - contour[0][1]))
        for x, y in contour[1:]:
            pen.lineTo((x, top - y))
        pen.closePath()
    glyph = pen.glyph()
    deltas = []
    start = 0
    for i, end in enumerate(glyph.endPtsOfContours):
        coords = [glyph.coordinates[j] for j in range(start, end + 1)]
        anchor = coords[0]
        if i < len(normal_contours):
            deltas.extend((anchor[0] - x, anchor[1] - y) for x, y in coords)
        else:
            deltas.extend((x - anchor[0], y - anchor[1]) for x, y in coords)
            for j in range(start, end + 1):
                glyph.coordinates[j] = anchor
        start = end + 1
    return glyph, deltas


def normalize(value: float) -> float:
    return (value - 128) / (128 if value < 128 else 127)


def axis_bounds(center: int, radius: int) -> tuple[int, int]:
    # Enclose endpoints for both floating-point and quantized axis locations.
    return (
        floor(normalize(max(0, center - radius)) * 16384),
        ceil(normalize(min(255, center + radius)) * 16384),
    )


def axis_terms(tag: str, low: int, high: int) -> list[VariationTerms]:
    """Represent a plateau between two F2Dot14 bounds with signed tents."""
    if low <= 0 <= high:
        # The default is inside this axis interval. Subtract a unit plateau
        # on each side; two tents form each plateau and meet at unit height.
        terms = [({}, 1)]
        if low > -16384:
            terms.extend(
                [
                    ({tag: (-1, -1, (low - 1) / 16384)}, -1),
                    ({tag: (-1, (low - 1) / 16384, low / 16384)}, -1),
                ]
            )
        if high < 16384:
            terms.extend(
                [
                    ({tag: (high / 16384, (high + 1) / 16384, 1)}, -1),
                    ({tag: ((high + 1) / 16384, 1, 1)}, -1),
                ]
            )
        return terms
    # At an axis endpoint the peak is also the edge. Even a one-unit
    # overshoot can make a web font sanitizer drop all variation tables.
    left = max(-16384, low - 1) / 16384
    right = min(16384, high + 1) / 16384
    return [
        ({tag: (left, low / 16384, high / 16384)}, 1),
        ({tag: (low / 16384, high / 16384, right)}, 1),
    ]


def ink_variations(
    deltas: Sequence[Delta], target: tuple[int, int], radius: int
) -> list[TupleVariation]:
    """Apply the deltas inside one rectangular distance band."""
    result = []
    xterms = axis_terms("CURX", *axis_bounds(target[0], radius))
    yterms = axis_terms("CURY", *axis_bounds(target[1], radius))
    for (xregion, xsign), (yregion, ysign) in product(xterms, yterms):
        # Constant contributions are already in the default glyph outline.
        if not (xregion or yregion):
            continue
        sign = xsign * ysign
        variation_deltas = [(x * sign, y * sign) for x, y in deltas] + [(0, 0)] * 4
        result.append(TupleVariation(xregion | yregion, variation_deltas))
    return result
