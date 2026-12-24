"""Shared COLRv0 gradient layers and variable radar meter tracks."""

from fontTools.pens.ttGlyphPen import TTGlyphPen

from ..font.color import rgba
from .qr.scanout import rectangle
from .radar_ink import ink_variations

START = 3700
END = 12100
RADII = (4, 12, 28, 50, 80)
STEP = (END - START) // len(RADII)
SEGMENTS = 80
COLORS_START = 256


def _gradient():
    stops = [rgba(value) for value in ("165DB0", "00A8C6", "1F9D55", "E8B223", "F27126")]
    colors = []
    for i in range(SEGMENTS):
        position = i * (len(stops) - 1) / (SEGMENTS - 1)
        left = min(int(position), len(stops) - 2)
        fraction = position - left
        colors.append(
            tuple(a + (b - a) * fraction for a, b in zip(stops[left], stops[left + 1], strict=True))
        )
    return [*colors, rgba("DCE4EC")]


METER_COLORS = _gradient()


def shared_layers(video):
    """Make overlapping strips shared by every game's colored meter."""
    layers = []
    top = video.top(0)
    for index in range(SEGMENTS):
        glyph = video.cpu.g(f"radar.gradient{index}", internal=False)
        left = max(START, START + index * (END - START) // SEGMENTS - 60)
        pen = TTGlyphPen(None)
        rectangle(pen, left, top - 11750, END, top - 11250)
        video.outlines[glyph] = pen.glyph()
        layers.append((glyph, COLORS_START + index))
    return layers


def install(video, index, target, gradient, variations):
    """Move the fill's right edge and the empty track's left edge in sync."""
    top = video.top(0)
    distance = max(abs(coord - 128) for coord in target)
    boundary = START + STEP * sum(distance <= radius for radius in RADII)

    def bar(name, left, right, padding=0):
        glyph = video.cpu.g(f"radar.{name}{index}", internal=False)
        pen = TTGlyphPen(None)
        rectangle(pen, left, top - 11750 - padding, right, top - 11250 + padding)
        outline = pen.glyph()
        video.outlines[glyph] = outline
        deltas = [(STEP if x == boundary else 0, 0) for x, _ in outline.coordinates]
        variations[glyph] = [
            variation for radius in RADII for variation in ink_variations(deltas, target, radius)
        ]
        return glyph

    signal = bar("signal", START, boundary)
    # Cover the unused colors, including antialiased pixels at the outer edges.
    track = bar("track", boundary, END + 40, padding=40)
    video.layers[signal] = [*gradient, (track, COLORS_START + SEGMENTS)]
    return signal
