"""Convert video frames to layered TrueType outlines and TIME variations."""

from collections import defaultdict
from itertools import groupby

from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib.tables.TupleVariation import TupleVariation

TIME_MAX = 1000
_F2DOT14 = 1 << 14


def pixel_layers(rows):
    """Merge equal horizontal runs on consecutive rows into rectangles."""
    layers = defaultdict(list)
    active = {}
    for y, row in enumerate(rows):
        runs = []
        x = 0
        for color, group in groupby(row):
            end = x + sum(1 for _ in group)
            runs.append((color, x, end))
            x = end
        current = set(runs)
        for run in sorted(active.keys() - current):
            color, left, right = run
            layers[color].append([(left, active[run]), (right, active[run]), (right, y), (left, y)])
            del active[run]
        for run in runs:
            active.setdefault(run, y)
    for (color, left, right), start in active.items():
        layers[color].append([(left, start), (right, start), (right, len(rows)), (left, len(rows))])
    return dict(layers)


def time_windows(samples):
    """Map frames or VM replay checkpoints to inclusive normalized TIME ranges."""
    if not 1 <= len(samples) <= TIME_MAX + 1:
        raise ValueError("timeline must fit the integer TIME axis")
    start = 0
    for sample, run in groupby(samples):
        end = start + sum(1 for _ in run)
        left = round(start * _F2DOT14 / len(samples))
        right = round(end * _F2DOT14 / len(samples))
        yield left, right - 1 if end < len(samples) else right, sample
        start = end


def encode_layer(frames, top):
    """Encode contours as a glyph and stepwise TIME variations.

    Slots are grouped by segment type, so missing or changed contours can be
    collapsed to a point without changing TrueType point topology. Boundaries
    transition in one F2Dot14 unit, the narrowest representable axis interval.
    """
    if not frames:
        raise ValueError("at least one frame is required")

    grouped = []
    counts = defaultdict(int)
    for frame in frames:
        groups = defaultdict(list)
        for contour in frame:
            if len(contour) < 2 or len(contour[0]) != 2:
                raise ValueError("contours need a starting point and at least one segment")
            signature = tuple(len(segment) for segment in contour[1:])
            if any(length not in (2, 4) for length in signature):
                raise ValueError("segments must be lines or quadratic curves")
            groups[signature].append(contour)
        for signature, contours in groups.items():
            counts[signature] = max(counts[signature], len(contours))
        grouped.append(groups)

    slots = [
        (signature, index) for signature in sorted(counts) for index in range(counts[signature])
    ]

    def coordinates(groups):
        result = []
        for signature, index in slots:
            contours = groups.get(signature, ())
            if index < len(contours):
                for segment in contours[index]:
                    result.extend(
                        (round(segment[j] * 100), round(top - segment[j + 1] * 100))
                        for j in range(0, len(segment), 2)
                    )
            else:
                result.extend([(0, top)] * (1 + sum(length // 2 for length in signature)))
        return result

    masters = [coordinates(groups) for groups in grouped]
    base = masters[0]
    # Preserve each slot's closing point even when the first frame is blank.
    pen = TTGlyphPen(None, outputImpliedClosingLine=True)
    points = iter(base)
    for signature, _ in slots:
        pen.moveTo(next(points))
        for length in signature:
            if length == 2:
                pen.lineTo(next(points))
            else:
                pen.qCurveTo(next(points), next(points))
        pen.closePath()
    glyph = pen.glyph()

    variations = []
    for left, last, master in time_windows(masters):
        if master == base:
            continue
        deltas = [(x - bx, y - by) for (x, y), (bx, by) in zip(master, base, strict=True)]
        deltas += [(0, 0)] * 4
        # Two complementary tents add to a plateau over the frame interval.
        start, end = left / _F2DOT14, last / _F2DOT14
        rise = ((left - 1) / _F2DOT14, start, end)
        fall = (start, end, min(1, (last + 1) / _F2DOT14))
        variations.append(TupleVariation({"TIME": rise}, deltas))
        variations.append(TupleVariation({"TIME": fall}, deltas))
    return glyph, variations
