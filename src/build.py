"""Build the OpenType OS font and its native GSUB machine."""

from importlib import reload
from pathlib import Path

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib.tables._g_l_y_f import Glyph

from . import color, native, pixels

OUTPUT = Path(__file__).resolve().parent.parent / "build" / "opentype-os.ttf"
# 2026-12-23 20:00 UTC+8 in the OpenType epoch.
TIMESTAMP = 3_880_872_000


def notdef() -> Glyph:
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


def build() -> None:
    # The generator stores its state in the module. Start afresh when the
    # builder is called more than once in the same Python process.
    if native.a.lookups:
        reload(native)
    native.run()
    assembler = native.a
    font = FontBuilder(1000, isTTF=True)
    font.setupGlyphOrder(list(assembler.glyphs))
    font.setupCharacterMap(native.cmap)
    glyphs: dict[str, Glyph] = {}
    metrics: dict[str, tuple[int, int]] = {}
    for name, (text, width, x, y) in assembler.glyphs.items():
        if x or y:
            raise ValueError(f"Unexpected glyph offset for {name}")
        glyph = notdef() if name == ".notdef" else pixels.draw(text)
        if name == ".notdef" or text.strip():
            glyph.recalcBounds(glyphs)
        glyphs[name] = glyph
        metrics[name] = (width, getattr(glyph, "xMin", 0))
    font.setupGlyf(glyphs)
    font.setupHorizontalMetrics(metrics)
    font.setupHorizontalHeader(ascent=800, descent=-200)
    font.setupNameTable(
        {
            "copyright": "Copyright 2026 Xiangdong Zeng",
            "licenseDescription": "Licensed under the SIL Open Font License, Version 1.1.",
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
    assembler.install(font.font)
    color.install(font)
    if sum(len(lookup.SubTable) for lookup in assembler.lookups) >= 16384:
        raise ValueError("GSUB exceeds the HarfBuzz subtable reference limit")
    font.font["head"].fontRevision = 0.1  # type: ignore
    font.font["head"].created = TIMESTAMP  # type: ignore
    font.font["head"].modified = TIMESTAMP
    font.font.recalcTimestamp = False
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    font.save(OUTPUT)
    print(f"Built {OUTPUT}")


if __name__ == "__main__":
    build()
