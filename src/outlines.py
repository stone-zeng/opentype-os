"""Build reusable Geist Mono outlines for the terminal glyphs."""

from pathlib import Path

from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables._g_l_y_f import Glyph

SOURCE = Path(__file__).resolve().parent.parent / "assets" / "GeistMono-Regular.ttf"
ADVANCE = 600


def component_name(char: str) -> str:
    """Name a glyph containing a single reusable character outline."""
    return f"outline{ord(char)}"


def load() -> dict[str, Glyph]:
    """Decompose the source font's printable ASCII glyphs into independent outlines."""
    with TTFont(SOURCE) as font:
        if font["head"].unitsPerEm != 1000:  # pyright: ignore[reportAttributeAccessIssue]
            raise ValueError("Geist Mono must use 1000 units per em")
        cmap = font.getBestCmap()
        if cmap is None:
            raise ValueError("Geist Mono has no Unicode character map")
        source = font.getGlyphSet()
        result: dict[str, Glyph] = {}
        for codepoint in range(32, 127):
            char = chr(codepoint)
            name = cmap.get(codepoint)
            if name is None or font["hmtx"][name][0] != ADVANCE:
                raise ValueError(f"Missing or non-monospaced Geist Mono character {char!r}")
            recorded = DecomposingRecordingPen(source)
            source[name].draw(recorded)
            pen = TTGlyphPen(None)
            recorded.replay(pen)
            glyph = pen.glyph()
            glyph.recalcBounds(result)
            result[component_name(char)] = glyph
        return result


def draw(text: str, components: dict[str, Glyph]) -> Glyph:
    """Compose a run from the reusable character outlines."""
    pen = TTGlyphPen(components)
    for i, char in enumerate(text):
        if char != " ":
            pen.addComponent(component_name(char), (1, 0, 0, 1, i * ADVANCE, 0))
    return pen.glyph()
