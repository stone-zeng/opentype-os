"""One composite glyph renders all 16 cells on a shared Geist Mono dot grid."""

from collections.abc import Sequence

import freetype as ft
import numpy as np
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont

from ...font import outlines
from ...font.truetype.assembler import FontProgram
from ..compact import ASCII_COUNT, BOS_INDEX, CONTEXT_SIZE, MAX_OUTPUT, CompactDecoder
from ..gsub.encoder import check_state_glyphs, install_state_programs
from .decoder import emit_decoder, write_table

WIDTH, HEIGHT = 6, 12
BASELINE = 9
PIXELS = WIDTH * HEIGHT
ADVANCE = MAX_OUTPUT * outlines.ADVANCE
OFFLINE = "[LLM OFFLINE]"


def build_atlas() -> np.ndarray:
    """Rasterize printable ASCII once at 10 ppem, aligned on the terminal baseline."""
    face = ft.Face(str(outlines.SOURCE))
    face.set_pixel_sizes(0, 10)
    atlas = np.zeros((ASCII_COUNT, HEIGHT, WIDTH), dtype=np.uint8)
    for i, cell in enumerate(atlas):
        # Use the source font's own instructions. The auto-hinter also scans
        # GSUB through a second, potentially different copy of HarfBuzz.
        face.load_char(i + 32, ft.FT_LOAD_RENDER | ft.FT_LOAD_NO_AUTOHINT)
        glyph = face.glyph
        bitmap = glyph.bitmap
        data = np.array(bitmap.buffer, dtype=np.uint8).reshape(bitmap.rows, bitmap.pitch)
        top, left = BASELINE - glyph.bitmap_top, glyph.bitmap_left
        for y, x in np.argwhere(data[:, : bitmap.width] >= 100):
            if 0 <= y + top < HEIGHT and 0 <= x + left < WIDTH:
                cell[y + top, x + left] = 1
    return atlas


def _canvas(fallback):
    """Keep four addressable points even in a pixel that starts with zero height."""
    pen = TTGlyphPen(None)
    pitch = outlines.ADVANCE // WIDTH
    for cell in range(MAX_OUTPUT):
        for row in range(HEIGHT):
            for column in range(WIDTH):
                x = cell * outlines.ADVANCE + column * pitch
                y = (BASELINE - 1 - row) * pitch
                outlines.rectangle(pen, x, y, x + pitch, y + pitch)
    glyph = pen.glyph()
    points = glyph.coordinates
    # Collapse AFTER the pen has closed every rectangle to prevent point removal.
    for i, lit in enumerate(fallback.flat):
        if not lit:
            points[4 * i + 1] = points[4 * i]
            points[4 * i + 2] = points[4 * i + 3]
    return glyph


def _compile(model, atlas, fallback):
    program = FontProgram()
    # Keep frequently accessed registers and all bitmap entries byte-addressable.
    ys = program.reserve("baselines", HEIGHT + 1)
    image = program.reserve("image")
    point = program.reserve("point")
    emit_decoder(program, model)
    pixels = program.reserve("bitmaps", atlas.size)
    # The image holds addresses of scaled Y coordinates. A zero pixel's top
    # coincides exactly with its bottom, including at fractional pixel sizes.
    indices = ys + np.arange(1, HEIGHT + 1)[:, None] - atlas
    with program.function("atlas") as f:
        write_table(f, pixels, indices)
        f.op("SVTCA")
        # Read the top of the opening bracket before drawing. MPPEM rounds
        # fractional sizes, whereas GC has the actual scaled coordinates.
        top = np.flatnonzero(fallback[:, 0, :])
        if top.size:
            cell, column = divmod(int(top[0]), WIDTH)
            f.push(4 * (cell * PIXELS + column) + 1).op("GC")
        else:
            # A different source font might leave the top row empty.
            f.push(0).op("GC").push(BASELINE * 64 // (BASELINE - 1)).op("MUL")
        f.store(ys)
        for row in range(HEIGHT):
            f.push(row * WIDTH * 4).op("GC").store(ys + 1 + row)
    with program.function("draw_cell", inputs=2) as f:
        f.store(point)
        f.push(BOS_INDEX + 1).op("SUB").push(PIXELS * 64).op("MUL").push(pixels).op("ADD").store(
            image
        )
        for i in range(PIXELS):
            for corner in (1, 2):
                f.load(point).push(4 * i + corner).op("ADD")
                f.load(image).push(i).op("ADD", "RS", "RS", "SCFS")
    with program.function("decode", inputs=CONTEXT_SIZE) as f:
        f.call("generate").call("atlas")
        start = program.storage["history"].start + CONTEXT_SIZE + 1
        for cell in range(MAX_OUTPUT):
            f.load(start + cell).push(4 * PIXELS * cell).call("draw_cell")
    return program


def install_decoder(
    font: TTFont,
    states: Sequence[str],
    model: CompactDecoder,
    *,
    template: str = "llmCanvas",
) -> FontProgram:
    """Bind the encoder's output to a shared decoder and an existing empty template slot."""
    if font["head"].unitsPerEm != 1000:
        raise ValueError("the terminal canvas requires 1000 units per em")
    if (
        template == ".notdef"
        or template not in font["glyf"]
        or font["glyf"][template].numberOfContours
    ):
        raise ValueError("reserve an empty canvas glyph before installing the decoder")
    check_state_glyphs(font, states, template)
    atlas = build_atlas()
    fallback = atlas[[ord(c) - 32 for c in OFFLINE.ljust(MAX_OUTPUT)]]
    program = _compile(model, atlas, fallback)
    entry = program.functions["decode"]
    program.install(font)
    font["glyf"][template] = _canvas(fallback)
    install_state_programs(font, states, template, decoder_function=entry.index)
    classes = font["GDEF"].table.GlyphClassDef if "GDEF" in font else None
    for name in states:
        font["hmtx"][name] = (ADVANCE, 0)
        # The state IDs also serve as scratch digits during shaping. Their
        # final use is a spacing glyph, never a mark with a zeroed advance.
        if classes is not None:
            classes.classDefs.pop(name, None)
    return program
