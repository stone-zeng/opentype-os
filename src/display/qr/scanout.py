"""Turn a QR codeword stream into positioned monochrome and color ink."""

from fontTools.pens.ttGlyphPen import TTGlyphPen

from .format import DATA, ECC, SIDE, layout

MODULE = 310
EXTENT = 12800
INSET = (EXTENT - SIDE * MODULE) // 2


def scanout(video, data: dict[int, str], start: str) -> None:
    """Render the optional marker and its data and parity bytes as one QR symbol."""
    c = video.cpu
    static, positions = layout()
    assert len(positions) == (DATA + ECC) * 8
    outlines = video.qr_outlines = {}
    top = video.top(0)

    def rectangle(pen, x0, y0, x1, y1):
        pen.moveTo((x0, y0))
        pen.lineTo((x0, y1))
        pen.lineTo((x1, y1))
        pen.lineTo((x1, y0))
        pen.closePath()

    def modules(points):
        pen = TTGlyphPen(None)
        for x, y in points:
            x0 = INSET + x * MODULE
            y1 = top - INSET - y * MODULE
            rectangle(pen, x0, y1 - MODULE, x0 + MODULE, y1)
        return pen.glyph()

    background = c.g("qr.background", internal=False)
    white = c.g("qr.white", internal=False)
    fixed = c.g("qr.fixed", internal=False)
    spacer = c.g("qr.advance", width=EXTENT, internal=False)
    outlines[background] = TTGlyphPen(None).glyph()
    pen = TTGlyphPen(None)
    rectangle(pen, 0, top - EXTENT, EXTENT, top)
    outlines[white] = pen.glyph()
    outlines[fixed] = modules(static)
    # Framebuffer.install_color adds the semantic palette offset itself.
    video.layers[background] = [(white, 255)]
    video.layers[fixed] = [(fixed, 0)]

    ink = []
    for i, (x, y, _) in enumerate(positions):
        glyph = c.g(f"qr.module_{i}", internal=False)
        outlines[glyph] = modules([(x, y)])
        video.layers[glyph] = [(glyph, 0)]
        ink.append(glyph)

    seed, tag, blank = (c.g("qr.seed"), c.g("qr.tag"), c.g("qr.blank"))
    end_blank = c.g("qr.end_blank")
    indices = c.field("qr.index", range(DATA + ECC))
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

    # The byte's eight input classes are disjoint, so a single mapping can
    # paint all eight in one contextual application per byte.
    rules = []
    for byte in range(DATA + ECC):
        mapping = {}
        for bit in range(8):
            index = byte * 8 + bit
            flip = positions[index][2]
            for value in range(2):
                is_dark = bool(value) ^ flip
                empty = end_blank if index == len(positions) - 1 else blank
                mapping[bits[bit][value]] = ink[index] if is_dark else empty
        paint = c.sub(mapping)
        rules.append(
            c.chain(
                [indices[byte], *[c.vals(field) for field in bits]],
                [(i + 1, paint) for i in range(8)],
            )
        )
    c.a.add(rules, c.vis(indices, *bits))
    # Emit the advance after the final module, regardless of its color.
    c.multi({ink[-1]: [ink[-1], spacer], end_blank: [spacer]})
    c.multi({glyph: [] for glyph in [seed, blank, *indices.values()]})
