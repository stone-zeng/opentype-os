"""Radar rings and fireworks, switched by the cursor's variation axes."""

from itertools import product
from math import ceil, cos, floor, pi, sin

from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib.tables.TupleVariation import TupleVariation


def rings():
    """Return the radar's grid and dashed rings in screen coordinates."""
    contours = []
    for x in range(2000, 11001, 1500):
        for y in range(2000, 10001, 1600):
            contours.append(
                ((x - 65, y - 65), (x + 65, y - 65), (x + 65, y + 65), (x - 65, y + 65))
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


def ink_glyph(ring_contours, burst_contours, top):
    """Make a default outline and record point deltas to its winning outline."""
    pen = TTGlyphPen(None)
    for contour in (*ring_contours, *burst_contours):
        pen.moveTo((contour[0][0], top - contour[0][1]))
        for x, y in contour[1:]:
            pen.lineTo((x, top - y))
        pen.closePath()
    glyph = pen.glyph()
    deltas = []
    start = 0
    for i, end in enumerate(glyph.endPtsOfContours):
        coords = glyph.coordinates[start : end + 1]
        anchor = coords[0]
        if i < len(ring_contours):
            deltas.extend((anchor[0] - x, anchor[1] - y) for x, y in coords)
        else:
            deltas.extend((x - anchor[0], y - anchor[1]) for x, y in coords)
            for j in range(start, end + 1):
                glyph.coordinates[j] = anchor
        start = end + 1
    return glyph, deltas


def normalize(value):
    return (value - 128) / (128 if value < 128 else 127)


def axis_bounds(center, radius):
    # Enclose endpoints for both floating-point and quantized axis locations.
    return (
        floor(normalize(max(0, center - radius)) * 16384),
        ceil(normalize(min(255, center + radius)) * 16384),
    )


def _axis_terms(tag, center, radius):
    """Represent a rectangular plateau as signed one-axis tent functions."""
    low, high = axis_bounds(center, radius)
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
    return [
        ({tag: ((low - 1) / 16384, low / 16384, high / 16384)}, 1),
        ({tag: (low / 16384, high / 16384, (high + 1) / 16384)}, 1),
    ]


def ink_variations(deltas, target, radius):
    """Apply the deltas inside one rectangular distance band."""
    result = []
    xterms = _axis_terms("CURX", target[0], radius)
    yterms = _axis_terms("CURY", target[1], radius)
    for (xregion, xsign), (yregion, ysign) in product(xterms, yterms):
        # Constant contributions are already in the default glyph outline.
        if not (xregion or yregion):
            continue
        sign = xsign * ysign
        variation_deltas = [(x * sign, y * sign) for x, y in deltas] + [(0, 0)] * 4
        result.append(TupleVariation(xregion | yregion, variation_deltas))
    return result
