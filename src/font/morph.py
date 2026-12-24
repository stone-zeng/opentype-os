"""Foreground squares used to interpolate two hand-drawn bitmap masters."""

from fontTools.pens.ttGlyphPen import TTGlyphPen

LEVELS = 16


def square(size: int, level: int = LEVELS):
    """Keep every instance centered in the same pixel cell."""
    inset = size * (LEVELS - level) / (2 * LEVELS)
    far = size - inset
    pen = TTGlyphPen(None)
    pen.moveTo((inset, inset))
    pen.lineTo((inset, far))
    pen.lineTo((far, far))
    pen.lineTo((far, inset))
    pen.closePath()
    return pen.glyph()
