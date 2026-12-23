"""Build reusable Geist Mono outlines for the terminal glyphs."""

from collections.abc import Iterable
from pathlib import Path

from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables._g_l_y_f import Glyph

SOURCE = Path(__file__).resolve().parent.parent / "assets" / "GeistMono-Regular.ttf"
BOLD_SOURCE = SOURCE.with_name("GeistMono-Bold.ttf")
ADVANCE = 600


def component_name(char: str, *, bold: bool = False) -> str:
    """Name a glyph containing a single reusable character outline."""
    return f"outline{'_bold' if bold else ''}{ord(char)}"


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
