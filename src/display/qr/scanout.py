"""Turn a QR codeword stream into positioned monochrome and color ink."""

from typing import TYPE_CHECKING, cast

from fontTools.otlLib.builder import buildAnchor, buildLookup, buildMarkBasePosSubtable
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables.otBase import BaseTable

from src.display.qr.format import DATA, ECC, SIDE, layout
from src.display.types import GlyphMap
from src.font.outlines import rectangle

if TYPE_CHECKING:
    from src.display.framebuffer import Framebuffer
    from src.display.qr import QRDisplay

MODULE = 310
EXTENT = 12800
INSET = (EXTENT - SIDE * MODULE) // 2


def scanout(video: Framebuffer, data: GlyphMap, start: str) -> None:
    """Render the optional marker and its data and parity bytes as one QR symbol."""
    static, positions = layout()
    assert len(positions) == (DATA + ECC) * 8
    top = video.top(0)

    def origin(x: int, y: int) -> tuple[int, int]:
        return INSET + x * MODULE, top - INSET - (y + 1) * MODULE

    # Browsers can batch a large COLR backdrop separately and paint it over
    # small glyphs. Keep the quiet zone and the fixed cells clear of every
    # data cell, so that the result is independent of paint order.
    background = video.cpu.g("qr.background", internal=False)
    white = video.cpu.g("qr.white", internal=False)
    fixed = video.cpu.g("qr.fixed", internal=False)
    paper, ink = TTGlyphPen(None), TTGlyphPen(None)
    rectangle(paper, 0, top - EXTENT, EXTENT, top)
    rectangle(paper, EXTENT - INSET, top - EXTENT + INSET, INSET, top - INSET)
    dynamic = {(x, y) for x, y, _ in positions}
    for y in range(SIDE):
        for x in range(SIDE):
            if (x, y) in dynamic:
                continue
            x0, y0 = origin(x, y)
            pen = ink if (x, y) in static else paper
            rectangle(pen, x0, y0, x0 + MODULE, y0 + MODULE)
    video.outlines[background] = TTGlyphPen(None).glyph()
    video.outlines[white] = paper.glyph()
    video.outlines[fixed] = ink.glyph()
    video.layers[background] = [(white, 255)]
    video.layers[fixed] = [(fixed, 0)]

    # One base per codeword holds eight anchors. All codewords reuse the
    # same eight pairs of black and white marks. White is empty in mono.
    square = TTGlyphPen(None)
    rectangle(square, 0, 0, MODULE, MODULE)
    tile = square.glyph()
    marks = video.qr.marks = {}
    bases = video.qr.bases = {}
    colors = []
    for i in range(8):
        light, dark = video.cpu.g(f"qr.light_{i}"), video.cpu.g(f"qr.dark_{i}")
        video.outlines[light] = TTGlyphPen(None).glyph()
        video.outlines[dark] = tile
        video.layers[light] = [(dark, 255)]
        video.layers[dark] = [(dark, 0)]
        marks[light] = marks[dark] = (i, buildAnchor(0, 0))
        colors.append((light, dark))

    seed, tag = video.cpu.g("qr.seed"), video.cpu.g("qr.tag")
    indices = {}
    for byte in range(DATA + ECC):
        last = byte == DATA + ECC - 1
        base = video.cpu.g(f"qr.index_{byte}", width=EXTENT if last else 0, internal=False)
        indices[byte] = base
        bases[base] = {
            i: buildAnchor(*origin(x, y))
            for i, (x, y, _) in enumerate(positions[byte * 8 : byte * 8 + 8])
        }
    bits = [video.cpu.field(f"qr.bit{i}", range(2)) for i in range(8)]
    video.cpu.multi({start: [video.margin, background, fixed, seed]})

    # Expand only bytes belonging to this marker. The filter hides the bits,
    # allowing one forward lookup to walk the entire stream.
    expand = video.cpu.multi(
        {
            glyph: [tag, *(bits[i][(value >> (7 - i)) & 1] for i in range(8))]
            for value, glyph in data.items()
        },
        tag=None,
    )
    video.cpu.a.add(
        [video.cpu.a.rule(video.cpu.vals(data), expand, back=[[seed, tag]])],
        video.cpu.vis(seed, tag, data),
    )
    mark = [video.cpu.a.rule(tag, video.cpu.const(tag, indices[0]), back=[seed])]
    mark.extend(
        video.cpu.a.rule(tag, video.cpu.const(tag, indices[i]), back=[indices[i - 1]])
        for i in range(1, DATA + ECC)
    )
    video.cpu.a.add(mark, video.cpu.vis(seed, tag, indices))

    rules = []
    for byte, base in indices.items():
        paint = video.cpu.sub(
            {
                glyph: colors[i][value ^ positions[byte * 8 + i][2]]
                for i, field in enumerate(bits)
                for value, glyph in field.items()
            }
        )
        rules.append(
            video.cpu.chain(
                [base, *[video.cpu.vals(field) for field in bits]],
                [(i + 1, paint) for i in range(8)],
            )
        )
    video.cpu.a.add(rules, video.cpu.vis(indices, *bits))
    colors_all = [g for pair in colors for g in pair]
    last_base = indices[DATA + ECC - 1]
    append_tail = video.cpu.multi({g: [g, video.tail] for g in colors_all}, tag=None)
    video.cpu.a.add(
        [video.cpu.chain([last_base] + [colors_all] * 8, [(8, append_tail)])],
        video.cpu.vis(last_base, colors_all),
    )
    video.cpu.multi({seed: []})


def position(qr: QRDisplay, font: TTFont) -> BaseTable:
    subtable = buildMarkBasePosSubtable(qr.marks, qr.bases, font.getReverseGlyphMap())
    return cast(BaseTable, buildLookup([subtable], table="GPOS"))
