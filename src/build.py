"""Build the OpenType OS font and its native GSUB machine."""

from importlib import reload
from pathlib import Path
from shutil import copyfile

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib.tables._g_l_y_f import Glyph

from . import ROOT
from .debugger import history
from .display.framebuffer import Framebuffer
from .font import color, outlines
from .machine import native

OUTPUT = ROOT / "build" / "opentype-os.ttf"
COLOR_OUTPUT = OUTPUT.with_name("opentype-os-colr.ttf")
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
    video = Framebuffer(native)
    native.run(video)
    assembler = native.a
    components = outlines.load()
    command_chars = "".join(
        text
        for name, (text, _, _, _) in assembler.glyphs.items()
        if native.input_colors.get(name) == color.Color.COMMAND
    )
    components.update(outlines.load(outlines.BOLD_SOURCE, bold=True, chars=command_chars))
    for name in components:
        assembler.glyph(name, width=outlines.ADVANCE, internal=False)
    font = FontBuilder(1000, isTTF=True)
    font.setupGlyphOrder(list(assembler.glyphs))
    font.setupCharacterMap(native.cmap)
    glyphs: dict[str, Glyph] = dict(components)
    metrics: dict[str, tuple[int, int]] = {
        name: (outlines.ADVANCE, getattr(glyph, "xMin", 0)) for name, glyph in components.items()
    }
    for index, row in enumerate(native.bitmap_parts):
        for value, name in row.items():
            glyph = outlines.bitmap(index, value)
            if value:
                glyph.recalcBounds(glyphs)
            glyphs[name] = glyph
            metrics[name] = (assembler.glyphs[name][1], getattr(glyph, "xMin", 0))
    inks = video.terminal.inks
    ink_names = set(inks.values())
    for name, (text, width, x, y) in assembler.glyphs.items():
        if name in glyphs or name in ink_names:
            continue
        if name == "missingGlyph":
            # Use the .notdef outline at a nonzero GID to avoid font fallback.
            glyphs[name] = glyphs[".notdef"]
            metrics[name] = metrics[".notdef"]
            continue
        if name in video.outlines:
            glyph = video.outlines[name]
            glyph.recalcBounds(glyphs)
            glyphs[name] = glyph
            metrics[name] = (width, glyph.xMin)
            continue
        if name in video.rects or name in video.layers:
            glyphs[name] = video.outline(name)
            metrics[name] = (width, 0)
            continue
        if x or y:
            raise ValueError(f"Unexpected glyph offset for {name}")
        glyph = (
            notdef()
            if name == ".notdef"
            else outlines.draw(
                text, components, bold=native.input_colors.get(name) == color.Color.COMMAND
            )
        )
        if name == ".notdef" or text.strip():
            glyph.recalcBounds(glyphs)
        glyphs[name] = glyph
        metrics[name] = (width, getattr(glyph, "xMin", 0))
    for source, name in inks.items():
        # Share outlines with the one-line display but never advance the pen.
        glyphs[name] = glyphs[source]
        metrics[name] = (0, metrics[source][1])
    font.setupGlyf(glyphs)
    font.setupHorizontalMetrics(metrics)
    font.setupHorizontalHeader(ascent=1005, descent=-295)

    def setup_names(family: str, ps_name: str) -> None:
        font.setupNameTable(
            {
                "copyright": (
                    "Copyright 2026 Xiangdong Zeng; "
                    "Copyright 2026 The Geist Project Authors "
                    "(https://github.com/vercel/geist-font)"
                ),
                "licenseDescription": "Licensed under the SIL Open Font License, Version 1.1.",
                "licenseInfoURL": "https://openfontlicense.org",
                "familyName": family,
                "styleName": "Regular",
                "uniqueFontIdentifier": f"{family} Regular 0.1.0",
                "fullName": f"{family} Regular",
                "psName": ps_name,
                "version": "Version 0.1.0",
            }
        )
        history.setup_axes(font, native.USER_STEPS)
        font.setupGvar(video.radar.variations | video.archery.variations | video.player.variations)

    setup_names("OpenType OS", "OpenTypeOS-Regular")
    font.setupOS2(
        sTypoAscender=1005,
        sTypoDescender=-295,
        sTypoLineGap=0,
        usWinAscent=1088,
        usWinDescent=394,
    )
    font.setupPost(isFixedPitch=1)
    font.setupMaxp()
    assembler.install(font.font)
    history.install(font.font)
    video.position(font.font)
    if sum(len(lookup.SubTable) for lookup in assembler.lookups) >= 16384:
        raise ValueError("GSUB exceeds the HarfBuzz subtable reference limit")
    font.font["head"].fontRevision = 0.1  # type: ignore
    font.font["head"].created = TIMESTAMP  # type: ignore
    font.font["head"].modified = TIMESTAMP
    font.font.recalcTimestamp = False
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    copyfile(OUTPUT.parent.parent / "OFL.txt", OUTPUT.parent / "OFL.txt")

    def save(path: Path) -> None:
        for flavor, output in ((None, path), ("woff2", path.with_suffix(".woff2"))):
            font.font.flavor = flavor
            font.save(output)
            print(f"Built {output}")

    save(OUTPUT)
    setup_names("OpenType OS Color", "OpenTypeOSColor-Regular")
    video.install_color(font)
    save(COLOR_OUTPUT)


if __name__ == "__main__":
    build()
