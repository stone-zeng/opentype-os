"""Build shared outline primitives and terminal glyphs."""

from collections.abc import Iterable
from pathlib import Path

from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables._g_l_y_f import Glyph

from src import ROOT

SOURCE = ROOT / "assets" / "fonts" / "GeistMono-Regular.ttf"
BOLD_SOURCE = SOURCE.with_name("GeistMono-Bold.ttf")
ADVANCE = 600


def rectangle(pen: TTGlyphPen, x0: float, y0: float, x1: float, y1: float) -> None:
    pen.moveTo((x0, y0))
    pen.lineTo((x0, y1))
    pen.lineTo((x1, y1))
    pen.lineTo((x1, y0))
    pen.closePath()


def notdef() -> Glyph:
    """Draw a visible missing-character box using non-overlapping strokes."""
    pen = TTGlyphPen(None)
    for x0, y0, x1, y1 in (
        (53, 0, 547, 80),
        (53, 620, 547, 700),
        (53, 80, 133, 620),
        (467, 80, 547, 620),
    ):
        rectangle(pen, x0, y0, x1, y1)
    return pen.glyph()


def bitmap(index: int, value: int) -> Glyph:
    """One half-row of an 8 × 8 terminal character, high bit on the left."""
    pen = TTGlyphPen(None)
    pitch = 70
    row, half = divmod(index, 2)
    x = (ADVANCE - 8 * pitch) // 2 + half * 4 * pitch
    y = (8 - row) * pitch
    # Merge adjacent pixels into runs to avoid seams within a fragment.
    i = 0
    while i < 4:
        if not value & (8 >> i):
            i += 1
            continue
        left = x + i * pitch
        while i < 4 and value & (8 >> i):
            i += 1
        right = x + i * pitch
        rectangle(pen, left, y, right, y + pitch)
    return pen.glyph()


def component_name(char: str, *, bold: bool = False) -> str:
    """Reuse terminal glyphs as components to conserve 16-bit glyph IDs."""
    return f"command_{ord(char)}" if bold else f"literal{ord(char)}"


def load(
    source_path: Path = SOURCE, *, bold: bool = False, chars: Iterable[str] | None = None
) -> dict[str, Glyph]:
    """Decompose the requested source glyphs into independent outlines."""
    with TTFont(source_path) as font:
        if font["head"].unitsPerEm != 1000:  # pyright: ignore[reportAttributeAccessIssue]
            raise ValueError("Geist Mono must use 1000 units per em")
        cmap = font.getBestCmap()
        if cmap is None:
            raise ValueError("Geist Mono has no Unicode character map")
        source = font.getGlyphSet()
        result: dict[str, Glyph] = {}
        characters = sorted(set(chars)) if chars is not None else map(chr, range(32, 127))
        for char in characters:
            name = cmap.get(ord(char))
            if name is None or font["hmtx"][name][0] != ADVANCE:
                raise ValueError(f"Missing or non-monospaced Geist Mono character {char!r}")
            recorded = DecomposingRecordingPen(source)
            source[name].draw(recorded)
            pen = TTGlyphPen(None)
            recorded.replay(pen)
            glyph = pen.glyph()
            glyph.recalcBounds(result)
            result[component_name(char, bold=bold)] = glyph
        return result


def draw(text: str, components: dict[str, Glyph], *, bold: bool = False) -> Glyph:
    """Compose a run from the reusable character outlines."""
    pen = TTGlyphPen(components)
    for i, char in enumerate(text):
        if char != " ":
            pen.addComponent(component_name(char, bold=bold), (1, 0, 0, 1, i * ADVANCE, 0))
    return pen.glyph()
