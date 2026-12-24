"""Foreground pixels used to interpolate two hand-drawn bitmap masters."""

from fontTools.misc.roundTools import otRound
from fontTools.pens.ttGlyphPen import TTGlyphPen

LEVELS = 16


def pixel_outline(size: int, level: int = LEVELS, edge: str | None = None):
    """Fill from a shared edge, or scale about the cell center."""
    # Round the thickness once so opposite edges mirror each other even at
    # the inline pitch of 70 units. TrueType's positive Y points upward.
    thickness = otRound(size * level / LEVELS)
    match edge:
        case "left":
            x0, y0, x1, y1 = 0, 0, thickness, size
        case "right":
            x0, y0, x1, y1 = size - thickness, 0, size, size
        case "top":
            x0, y0, x1, y1 = 0, size - thickness, size, size
        case "bottom":
            x0, y0, x1, y1 = 0, 0, size, thickness
        case None:
            inset = size * (LEVELS - level) / (2 * LEVELS)
            x0 = y0 = inset
            x1 = y1 = size - inset
        case _:
            raise ValueError(f"Unknown pixel edge {edge!r}")
    pen = TTGlyphPen(None)
    pen.moveTo((x0, y0))
    pen.lineTo((x0, y1))
    pen.lineTo((x1, y1))
    pen.lineTo((x1, y0))
    pen.closePath()
    return pen.glyph()
