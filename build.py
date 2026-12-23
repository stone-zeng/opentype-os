"""Build the plain-text OpenType OS font from its bitmap outlines."""

from pathlib import Path

from fontTools.agl import UV2AGL
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen

from pixels import ADVANCE, BITMAPS, draw

OUTPUT = Path(__file__).resolve().parent / "build" / "opentype-os.ttf"
# 2026-12-23 20:00 UTC+8 in the OpenType epoch.
TIMESTAMP = 3_880_872_000


def notdef():
    """Draw a visible missing-character box using non-overlapping strokes."""
    pen = TTGlyphPen(None)
    for x0, y0, x1, y1 in (
        (53, 0, 547, 80),
        (53, 620, 547, 700),
        (53, 80, 133, 620),
        (467, 80, 547, 620),
    ):
        pen.moveTo((x0, y0))
        pen.lineTo((x0, y1))
        pen.lineTo((x1, y1))
        pen.lineTo((x1, y0))
        pen.closePath()
    return pen.glyph()


def build():
    chars = [chr(codepoint) for codepoint in range(0x20, 0x7F)]
    if set(chars) != set(BITMAPS):
        raise ValueError("The bitmap repertoire must contain exactly printable ASCII")
    cmap = {ord(char): UV2AGL.get(ord(char), f"uni{ord(char):04X}") for char in chars}
    glyphs = {".notdef": notdef(), **{cmap[ord(char)]: draw(char) for char in chars}}

    font = FontBuilder(1000, isTTF=True)
    font.setupGlyphOrder(list(glyphs))
    font.setupCharacterMap(cmap)
    font.setupGlyf(glyphs)
    font.setupHorizontalMetrics(
        {name: (ADVANCE, getattr(glyph, "xMin", 0)) for name, glyph in glyphs.items()}
    )
    font.setupHorizontalHeader(ascent=800, descent=-200)
    font.setupNameTable(
        {
            "copyright": "Copyright 2026 Xiangdong Zeng",
            "licenseDescription": ("Licensed under the SIL Open Font License, Version 1.1."),
            "licenseInfoURL": "https://openfontlicense.org",
            "familyName": "OpenType OS",
            "styleName": "Regular",
            "uniqueFontIdentifier": "OpenType OS Regular 0.1.0",
            "fullName": "OpenType OS Regular",
            "psName": "OpenTypeOS-Regular",
            "version": "Version 0.1.0",
        }
    )
    font.setupOS2(
        sTypoAscender=800,
        sTypoDescender=-200,
        sTypoLineGap=0,
        usWinAscent=800,
        usWinDescent=200,
    )
    font.setupPost(isFixedPitch=1)
    font.setupMaxp()
    font.font["head"].fontRevision = 0.1  # type: ignore
    font.font["head"].created = TIMESTAMP  # type: ignore
    font.font["head"].modified = TIMESTAMP
    font.font.recalcTimestamp = False
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    font.save(OUTPUT)
    print(f"Built {OUTPUT}")


if __name__ == "__main__":
    build()
