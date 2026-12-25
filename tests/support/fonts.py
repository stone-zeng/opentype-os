"""Load built fonts and shape text using the same HarfBuzz setup in every suite."""

from functools import cache
from pathlib import Path

import uharfbuzz as hb

from src import ROOT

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
