"""Draw reusable browser text and controls relative to their GPOS cell."""

from typing import TYPE_CHECKING

from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen

from src.display.browser.art import MUTED, Drawing, face
from src.display.quantum_art import BLUE, TEAL
from src.display.types import GlyphMap
from src.font import outlines
from src.font.color import Color
from src.font.outlines import rectangle

if TYPE_CHECKING:
    from src.display.framebuffer import Framebuffer

COLUMNS, ROWS = 32, 10
PITCH, LEADING = 375, 950
ADDRESS, STEP, ADDRESS_X = 30, 276, 2530


def ellipsis(video: Framebuffer) -> str:
    """Draw the overflow indicator past the last full address character."""
    d = Drawing(video)
    for x in (30, 100, 170):
        d.dot(ADDRESS_X + ADDRESS * STEP + x, 1735, 25, MUTED)
    return d.save("more")[0]


def install(video: Framebuffer) -> tuple[dict[str, GlyphMap], dict[str, str]]:
    """Attach bold, scaled, underlined and highlighted outlines to zero-width marks."""
    c, text = video.cpu, video.browser.data
    background = c.g("web.highlight")
    pen = TTGlyphPen(None)
    rectangle(pen, 0, -132, PITCH, 470)
    video.outlines[background] = pen.glyph()
    fields = {"text": text}
    for key, bold, sx, sy, color in (
        ("text", False, 0.54, 0.56, Color.TEXT),
        ("b", True, 0.54, 0.56, Color.TEXT),
        ("h1", True, 0.62, 0.84, Color.NUMBER),
        ("h2", True, 0.59, 0.71, Color.COMMAND),
        ("a", False, 0.54, 0.56, Color.NUMBER),
        ("mark", False, 0.54, 0.56, 0),
        ("address", False, 0.46, 0.48, Color.TEXT),
    ):
        if key != "text":
            fields[key] = c.field("web." + key, text)
        font = face(bold)
        dx = ((STEP if key == "address" else PITCH) - sx * outlines.ADVANCE) / 2
        for n, glyph in fields[key].items():
            pen = TTGlyphPen(None)
            char = font[outlines.component_name(chr(n), bold=bold)]
            char.draw(TransformPen(pen, (sx, 0, 0, sy, dx, 0)), font)
            if key == "a":
                rectangle(pen, -9, -146, PITCH + 9, -108)
            elif key == "mark":
                # The highlight and its text are a single ordered COLR glyph.
                # Monochrome gets a heavy rule instead of an opaque fill.
                rectangle(pen, 0, -171, PITCH, -106)
            video.outlines[glyph] = pen.glyph()
            video.layers[glyph] = (
                [(background, 252), (text[n], color)] if key == "mark" else [(glyph, color)]
            )
    # A button borrows bold ink, a code span borrows regular. The style
    # pass only needs these byte values until it emits the border pieces.
    for k, lane in zip(("code", "button"), video.transfer[5:7], strict=True):
        fields[k] = {n: lane[n] for n in text}

    controls = {}

    def save(key: str, pen: TTGlyphPen, color: int) -> None:
        glyph = controls[key] = c.g("web." + key)
        video.outlines[glyph] = pen.glyph()
        video.layers[glyph] = [(glyph, color)]

    pen = TTGlyphPen(None)
    rectangle(pen, 0, 150, COLUMNS * PITCH, 190)
    save("rule", pen, MUTED)
    pen = TTGlyphPen(None)
    rectangle(pen, 90, 95, 275, 280)
    save("bullet", pen, BLUE)
    for kind, color, weight in (
        ("code", Color.COMMAND, 58),
        ("button", BLUE, 45),
        ("input", TEAL, 38),
    ):
        for part in ("left", "mid", "right"):
            pen = TTGlyphPen(None)
            lo, hi = (150 if part == "left" else -10), (225 if part == "right" else PITCH + 10)
            rectangle(pen, lo, 493, hi, 493 + weight)
            rectangle(pen, lo, -165 - weight, hi, -165)
            if part == "left":
                rectangle(pen, lo, -165, lo + weight, 493)
                if kind == "input":
                    rectangle(pen, 302, -65, 334, 390)
            elif part == "right":
                rectangle(pen, hi - weight, -165, hi, 493)
            save(kind + "." + part, pen, color)
    return fields, controls
