"""Load built fonts and shape text using the same HarfBuzz setup in every suite."""

from functools import cache
from io import BytesIO
from pathlib import Path

import uharfbuzz as hb
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen

from src import ROOT
from src.font.ot import Assembler

BUILD = ROOT / "build"
MONO_FONT = BUILD / "opentype-os.ttf"
COLOR_FONT = BUILD / "opentype-os-colr.ttf"


@cache
def font_data(path: Path) -> bytes:
    return path.read_bytes()


@cache
def color_layers(tt):
    """Return the COLR v0 layers, including fallback layers in COLRv1 fonts."""
    colr = tt["COLR"]
    return colr.ColorLayers if colr.version == 0 else colr._decompileColorLayersV0(colr.table)


def shape_buffer(font: hb.Font, text: str, features=None) -> hb.Buffer:
    buffer = hb.Buffer()
    buffer.add_str(text)
    buffer.guess_segment_properties()
    hb.shape(font, buffer, features)
    return buffer


class GSUBFont:
    """Shape an isolated assembler program with its glyph order and advances."""

    def __init__(self, assembler: Assembler, cmap: dict[str, str] | None = None):
        self.names = list(assembler.glyphs)
        if cmap is None:
            # Map internal glyphs to private-use characters for direct tests of each pass.
            cmap = {chr(0xF0000 + i): name for i, name in enumerate(self.names[1:])}
        self.chars = {name: char for char, name in cmap.items()}
        builder = FontBuilder(1000, isTTF=True)
        builder.setupGlyphOrder(self.names)
        builder.setupCharacterMap({ord(char): name for char, name in cmap.items()})
        builder.setupGlyf({name: TTGlyphPen(None).glyph() for name in self.names})
        builder.setupHorizontalMetrics({g: (data[1], 0) for g, data in assembler.glyphs.items()})
        builder.setupHorizontalHeader(ascent=800, descent=-200)
        builder.setupNameTable({"familyName": "GSUB test", "styleName": "Regular"})
        builder.setupOS2()
        builder.setupPost()
        builder.setupMaxp()
        assembler.install(builder.font)
        data = BytesIO()
        builder.font.save(data)
        self.font = hb.Font(hb.Face(data.getvalue()))

    def shape_text(self, text: str) -> tuple[list[str], hb.Buffer]:
        buffer = shape_buffer(self.font, text)
        return [self.names[info.codepoint] for info in buffer.glyph_infos], buffer

    def shape(self, glyphs) -> list[str]:
        return self.shape_text("".join(self.chars[g] for g in glyphs))[0]


def glyph_run(font: hb.Font, text: str, features=None):
    """Compare all glyph IDs, clusters, advances and offsets across containers."""
    buffer = shape_buffer(font, text, features)
    return [
        (info.codepoint, info.cluster, pos.x_advance, pos.y_advance, pos.x_offset, pos.y_offset)
        for info, pos in zip(buffer.glyph_infos, buffer.glyph_positions, strict=True)
    ]


def instance(machine, **axes):
    """Vary new fonts while keeping the session's shared faces and defaults intact."""
    tt, color_tt, mono, color = machine
    fonts = hb.Font(mono.face), hb.Font(color.face)
    for font in fonts:
        font.set_variations(axes)
    return tt, color_tt, *fonts


def at(machine, x, y, **replay):
    return instance(machine, CURX=x, CURY=y, **replay)
