"""Turn a QR codeword stream into positioned monochrome and color ink."""

from fontTools.otlLib.builder import buildAnchor, buildLookup, buildMarkBasePosSubtable
from fontTools.pens.ttGlyphPen import TTGlyphPen

from .format import DATA, ECC, SIDE, layout

MODULE = 310
EXTENT = 12800
INSET = (EXTENT - SIDE * MODULE) // 2


def rectangle(pen, x0, y0, x1, y1):
    pen.moveTo((x0, y0))
    pen.lineTo((x0, y1))
    pen.lineTo((x1, y1))
    pen.lineTo((x1, y0))
    pen.closePath()


def scanout(video, data: dict[int, str], start: str) -> None:
    """Render the optional marker and its data and parity bytes as one QR symbol."""
    c = video.cpu
    static, positions = layout()
    assert len(positions) == (DATA + ECC) * 8
    outlines = video.qr_outlines = {}
    top = video.top(0)

    def origin(x, y):
        return INSET + x * MODULE, top - INSET - (y + 1) * MODULE

    # Browsers can batch a large COLR backdrop separately and paint it over
    # small glyphs. Keep the quiet zone and the fixed cells clear of every
    # data cell, so that the result is independent of paint order.
    background = c.g("qr.background", internal=False)
    white = c.g("qr.white", internal=False)
    fixed = c.g("qr.fixed", internal=False)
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
    outlines[background] = TTGlyphPen(None).glyph()
    outlines[white] = paper.glyph()
    outlines[fixed] = ink.glyph()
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
        light, dark = c.g(f"qr.light_{i}"), c.g(f"qr.dark_{i}")
        outlines[light] = TTGlyphPen(None).glyph()
        outlines[dark] = tile
        video.layers[light] = [(dark, 255)]
        video.layers[dark] = [(dark, 0)]
        marks[light] = marks[dark] = (i, buildAnchor(0, 0))
        colors.append((light, dark))

    seed, tag = c.g("qr.seed"), c.g("qr.tag")
    indices = {}
    for byte in range(DATA + ECC):
        last = byte == DATA + ECC - 1
        base = c.g(f"qr.index_{byte}", width=EXTENT if last else 0, internal=False)
        indices[byte] = base
        bases[base] = {
            i: buildAnchor(*origin(x, y))
            for i, (x, y, _) in enumerate(positions[byte * 8 : byte * 8 + 8])
        }
    bits = [c.field(f"qr.bit{i}", range(2)) for i in range(8)]
    c.multi({start: [video.margin, background, fixed, seed]})

    # Expand only bytes belonging to this marker. The filter hides the bits,
    # allowing one forward lookup to walk the entire stream.
    expand = c.multi(
        {
            glyph: [tag, *(bits[i][(value >> (7 - i)) & 1] for i in range(8))]
            for value, glyph in data.items()
        },
        tag=None,
    )
    c.a.add(
        [c.a.rule(c.vals(data), expand, back=[[seed, tag]])],
        c.vis(seed, tag, data),
    )
    mark = [c.a.rule(tag, c.const(tag, indices[0]), back=[seed])]
    mark.extend(
        c.a.rule(tag, c.const(tag, indices[i]), back=[indices[i - 1]]) for i in range(1, DATA + ECC)
    )
    c.a.add(mark, c.vis(seed, tag, indices))

    rules = []
    for byte, base in indices.items():
        paint = c.sub(
            {
                glyph: colors[i][value ^ positions[byte * 8 + i][2]]
                for i, field in enumerate(bits)
                for value, glyph in field.items()
            }
        )
        rules.append(
            c.chain(
                [base, *[c.vals(field) for field in bits]],
                [(i + 1, paint) for i in range(8)],
            )
        )
    c.a.add(rules, c.vis(indices, *bits))
    c.multi({seed: []})


def position(qr, font):
    subtable = buildMarkBasePosSubtable(qr.marks, qr.bases, font.getReverseGlyphMap())
    return buildLookup([subtable], table="GPOS")
