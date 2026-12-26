"""Load built fonts and shape text using the same HarfBuzz setup in every suite."""

from collections.abc import Callable, Mapping, Sequence
from functools import cache
from io import BytesIO
from pathlib import Path
from typing import Protocol, cast

import uharfbuzz as hb
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont

from src import ROOT
from src.font.ot import Assembler

BUILD = ROOT / "build"
MONO_FONT = BUILD / "opentype-os.ttf"
COLOR_FONT = BUILD / "opentype-os-colr.ttf"

type GlyphRecord = tuple[int, int, int, int, int, int]
type Machine = tuple[TTFont, TTFont, HBFont, HBFont]


class HBFace(Protocol):
    """The HarfBuzz face interface used by the test helpers."""


class HBGlyphInfo(Protocol):
    codepoint: int
    cluster: int


class HBGlyphPosition(Protocol):
    x_advance: int
    y_advance: int
    x_offset: int
    y_offset: int


class HBBuffer(Protocol):
    glyph_infos: Sequence[HBGlyphInfo]
    glyph_positions: Sequence[HBGlyphPosition]

    def add_str(self, text: str) -> None: ...

    def guess_segment_properties(self) -> None: ...


class HBFont(Protocol):
    face: HBFace

    def set_variations(self, variations: Mapping[str, float]) -> None: ...


class ColorLayer(Protocol):
    name: str
    colorID: int


class ColorTable(Protocol):
    version: int
    ColorLayers: Mapping[str, Sequence[ColorLayer]]
    table: object

    def _decompileColorLayersV0(self, table: object) -> Mapping[str, Sequence[ColorLayer]]: ...


HBFaceType = cast(Callable[[bytes], HBFace], hb.__dict__["Face"])
HBFontType = cast(Callable[[HBFace], HBFont], hb.__dict__["Font"])
HBBufferType = cast(Callable[[], HBBuffer], hb.__dict__["Buffer"])
hb_shape = cast(Callable[[HBFont, HBBuffer, object], None], hb.__dict__["shape"])


@cache
def font_data(path: Path) -> bytes:
    return path.read_bytes()


@cache
def color_layers(tt: TTFont) -> Mapping[str, Sequence[ColorLayer]]:
    """Return the COLR v0 layers, including fallback layers in COLRv1 fonts."""
    colr = cast(ColorTable, tt["COLR"])
    return colr.ColorLayers if colr.version == 0 else colr._decompileColorLayersV0(colr.table)


def shape_buffer(font: HBFont, text: str, features: Mapping[str, bool] | None = None) -> HBBuffer:
    buffer = HBBufferType()
    buffer.add_str(text)
    buffer.guess_segment_properties()
    hb_shape(font, buffer, features)
    return buffer


class GSUBFont:
    """Shape an isolated assembler program with its glyph order and advances."""

    def __init__(self, assembler: Assembler, cmap: dict[str, str] | None = None) -> None:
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
        self.font = HBFontType(HBFaceType(data.getvalue()))

    def shape_text(self, text: str) -> tuple[list[str], HBBuffer]:
        buffer = shape_buffer(self.font, text)
        return [self.names[info.codepoint] for info in buffer.glyph_infos], buffer

    def shape(self, glyphs: Sequence[str]) -> list[str]:
        return self.shape_text("".join(self.chars[g] for g in glyphs))[0]


def glyph_run(
    font: HBFont, text: str, features: Mapping[str, bool] | None = None
) -> list[GlyphRecord]:
    """Compare all glyph IDs, clusters, advances and offsets across containers."""
    buffer = shape_buffer(font, text, features)
    return [
        (info.codepoint, info.cluster, pos.x_advance, pos.y_advance, pos.x_offset, pos.y_offset)
        for info, pos in zip(buffer.glyph_infos, buffer.glyph_positions, strict=True)
    ]


def instance(machine: Machine, **axes: float) -> Machine:
    """Vary new fonts while keeping the session's shared faces and defaults intact."""
    tt, color_tt, mono, color = machine
    fonts = HBFontType(mono.face), HBFontType(color.face)
    for font in fonts:
        font.set_variations(axes)
    return tt, color_tt, *fonts


def at(machine: Machine, x: float, y: float, **replay: float) -> Machine:
    return instance(machine, CURX=x, CURY=y, **replay)
