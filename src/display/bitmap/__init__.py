"""Scan out the same indexed 8 × 8 bitmap on the terminal or display."""

from types import ModuleType

from fontTools.misc.roundTools import otRound
from fontTools.otlLib.builder import buildLookup, buildPairPosClassesSubtable, buildValue
from fontTools.pens.ttGlyphPen import TTGlyphPen

from ...font.outlines import ADVANCE, rectangle
from .axis import LEVELS
from .codec import ALPHABET, HEX
from .transfer import pattern

TRANSPARENT = 256
FULL = TRANSPARENT + LEVELS
# Transparent and full pixels are shared by every direction. The remaining
# slots hold the intermediate thicknesses, in neighbor preference order.
EDGE_OFFSETS = {
    edge: FULL + i * (LEVELS - 1) for i, edge in enumerate(("left", "right", "top", "bottom"))
}
INLINE = 70
PREVIEW = 1600


def pixel_outline(size: int, level: int = LEVELS, edge: str | None = None):
    """Fill from a shared edge, or scale about the cell center."""
    # Round the thickness once so opposite edges mirror each other even at
    # the inline pitch of 70 units. TrueType's positive Y points upward.
    thickness = otRound(size * level / LEVELS)
    match edge:
        case "left":
            x0, y0, x1, y1 = 0, 0, thickness, size
        case "right":
            x0, y0, x1, y1 = size - thickness, 0, size, size
        case "top":
            x0, y0, x1, y1 = 0, size - thickness, size, size
        case "bottom":
            x0, y0, x1, y1 = 0, 0, size, thickness
        case None:
            inset = size * (LEVELS - level) / (2 * LEVELS)
            x0 = y0 = inset
            x1 = y1 = size - inset
        case _:
            raise ValueError(f"Unknown pixel edge {edge!r}")
    pen = TTGlyphPen(None)
    rectangle(pen, x0, y0, x1, y1)
    return pen.glyph()


def align_pixels(c, pos, tint, markers, protected):
    """Grow partial pixels from the first shared edge within the same bitmap."""
    # Positions alternate with ink. Skip seven cells to reach the adjacent
    # row. Headers stop vertical matches and column checks prevent wrapping.
    positions = c.vals(pos)
    pixels = c.vis(tint, protected)
    full = tint[FULL]
    vertical = [positions, pixels] * 7 + [positions, full]
    contexts = {
        "left": {"back": [[p for k, p in pos.items() if k % 8], full]},
        "right": {"back": [[p for k, p in pos.items() if k % 8 != 7]], "ahead": [positions, full]},
        "top": {"back": vertical},
        "bottom": {"ahead": vertical},
    }
    partial = {n: tint[TRANSPARENT + n] for n in range(1, LEVELS)}
    rules = []
    for edge, offset in EDGE_OFFSETS.items():
        aligned = c.sub({p: tint[offset + n] for n, p in partial.items()})
        rules.append(c.a.rule(c.vals(partial), aligned, **contexts[edge]))
    c.a.add(rules, c.vis(markers, positions, pixels))
    c.sub({protected: full}, tag="rlig")


class ColorGlyphs:
    def __init__(self, c: ModuleType, printed: dict[int, str]):
        self.printed = printed
        self.fresh = c.field("paint.fresh", printed)
        self.preview = c.field("paint.preview", printed)
        self.start = self.preview[ord("!")]
        self.layers = {}

    def capture(self, video, mono: list[int]) -> int:
        """SHOW reads the file at RAM[0] or the serialized draft at RAM[2]."""
        c = video.cpu
        snapshot = video.dma.color.preview(video.margin, video.reset, self.fresh)
        return c.action(
            [
                c.apply(c.pc_all, snapshot, [c.Y[y]] + [c.vals(c.ram)] * y + pattern(c.ram))
                for y in (0, 2)
            ]
            + [c.apply(c.pc_all, mono)],
            [c.Y, c.ram],
        )

    def publish(self):
        return {v: [self.preview[k]] for k, v in self.fresh.items()}

    def scanout(self, video) -> None:
        c = video.cpu
        small, large = c.g("paint.small"), c.g("paint.large")
        markers = [small, large]
        raw = self.printed
        c.multi(
            {
                **{v: [raw[k]] for k, v in self.preview.items()},
                self.start: [video.margin, large],
                raw[ord("!")]: [small],
            }
        )
        variable = c.g("paint.variable")
        # These DMA fields are no longer live once terminal scanout begins.
        palette = [
            dict(enumerate(c.vals(video.dma.lanes[i])[: LEVELS + 1 if i == 1 else 16]))
            for i in range(6)
        ]
        c.a.add(
            [
                c.chain(
                    [markers] + [c.vals(raw)] * 6,
                    [
                        (
                            i + 1,
                            c.sub(
                                {raw[ord(ch)]: part[n] for n, ch in enumerate(HEX)}
                                | ({raw[ord("V")]: variable} if i == 0 else {})
                                | ({raw[ord("G")]: part[16]} if i == 1 else {})
                            ),
                        )
                        for i, part in enumerate(palette)
                    ],
                )
            ],
            c.vis(markers, raw),
        )

        # Decode six bits at a time. The low plane supplies a position
        # marker for each pixel. Only the last marker of each group is
        # visible to the next group, keeping the cursor moving forward.
        self.positions = {i: c.g(f"paint.pos{i}", internal=False) for i in range(64)}
        pos = {i: video.terminal.ink(v) for i, v in self.positions.items()}
        index = c.field("paint.slot", range(4))
        high = {i: video.dma.color.work[ord(ch)] for i, ch in enumerate(ALPHABET)}
        ends = c.field("paint.group", range(11))
        previous = markers
        groups = []
        for field in (index, high):
            for i in range(11):
                bits = (5, 4, 3, 2, 1, 0) if i % 2 == 0 else (1, 0, 5, 4, 3, 2)
                if i == 10:
                    bits = (3, 2, 1, 0)
                expand = {}
                for n, ch in enumerate(ALPHABET[: 1 << len(bits)]):
                    run = []
                    for j, bit in enumerate(bits):
                        at = i * 6 + j
                        if field is index:
                            run.extend((pos[at], index[(n >> bit) & 1]))
                        elif (n >> bit) & 1:
                            run.append(high[at])
                    if field is high:
                        run.append(ends[i])
                    expand[raw[ord(ch)]] = run
                groups.append(c.a.rule(c.vals(raw), c.multi(expand, tag=None), back=[previous]))
                previous = pos[i * 6 + len(bits) - 1] if field is index else ends[i]
        c.a.add(groups, c.vis(markers, raw, pos, ends))

        # Each position sees just its own set high bit, bounded by the
        # final group marker. The cursor stays in the low plane.
        low = {0: index[0], 1: index[1]}
        selected = c.field("paint.selected", low)
        select = c.move(low, selected)
        raise_bit = c.move(selected, index, lambda n: n + 2)
        combine = []
        for k, marker in pos.items():
            check = c.table(
                [c.a.rule(c.vals(selected), raise_bit, ahead=[high[k]])],
                c.vis(selected, high[k], ends[10]),
            )
            combine.append(c.chain([marker, c.vals(low)], [(1, select), (1, check)]))
        c.a.add(combine, c.vis(pos, low))
        c.sub({v: index[n] for n, v in selected.items()}, tag="rlig")

        # A true mixture has pixels exclusive to each master. In that
        # case shared pixels remain full, but do not attract their partial
        # neighbors. Stop both probes at the next glyph header.
        mixed = c.g("paint.mixed")
        protected = c.g("paint.protected")
        check_second = c.table(
            [c.a.rule(variable, c.const(variable, mixed), ahead=[index[2]])],
            c.vis(variable, palette[0], index[2]),
        )
        c.a.add(
            [c.a.rule(variable, check_second, ahead=[index[1]])],
            c.vis(variable, palette[0], index[1]),
        )
        c.a.add(
            [c.a.rule(index[3], c.const(index[3], protected), back=[mixed])],
            c.vis(mixed, variable, palette[0], index[3]),
        )

        # Terminal ink is already a mark. Reuse it as the intermediate
        # color until we know which of the two output sizes to draw.
        self.dots = {
            i: c.g(f"paint.dot{i}", internal=False)
            for i in range(FULL + len(EDGE_OFFSETS) * (LEVELS - 1) + 1)
        }
        tint = {i: video.terminal.ink(v) for i, v in self.dots.items()}
        # A V header carries the snapshotted interpolation level in the
        # next byte. Each master-only pixel selects a centered square; a
        # pixel present in both masters stays full size.
        master_rules = []
        for level, marker in palette[1].items():
            mapping = {
                index[0]: tint[TRANSPARENT],
                index[1]: tint[TRANSPARENT + LEVELS - level],
                index[2]: tint[TRANSPARENT + level],
                index[3]: tint[FULL],
            }
            master_rules.append(
                c.a.rule(c.vals(index), c.sub(mapping), back=[marker, [mixed, variable]])
            )
        c.a.add(master_rules, c.vis(mixed, variable, palette[0], palette[1], index))
        upper = c.field("paint.upper", range(16))
        for i in range(3):
            hi, lo = palette[2 * i : 2 * i + 2]
            pixel = index[i + 1]
            first = c.table(
                [c.a.rule(pixel, c.const(pixel, upper[n]), back=[v]) for n, v in hi.items()],
                c.vis(pixel, hi),
            )
            second = c.table(
                [
                    c.a.rule(
                        c.vals(upper), c.move(upper, tint, lambda n, k=k: 16 * n + k), back=[v]
                    )
                    for k, v in lo.items()
                    if k < 16
                ],
                c.vis(upper, lo),
            )
            c.a.add([c.apply(pixel, [first, second])], [pixel])
        c.sub({index[0]: tint[TRANSPARENT]}, tag="rlig")

        align_pixels(c, pos, tint, markers, protected)

        self.advance = c.g("paint.advance", width=ADVANCE, internal=False)
        wide = c.g("paint.width", width=8 * PREVIEW, internal=False)
        self.tiles = {i: c.g(f"paint.tile{i}", internal=False) for i in tint}
        for size, output, layers in (
            (INLINE, self.dots, self.layers),
            (PREVIEW, self.tiles, video.layers),
        ):
            outline = pixel_outline(size)
            for n in range(TRANSPARENT):
                video.outlines[output[n]] = outline
                layers[output[n]] = [(output[0], n)]
            for level in range(1, LEVELS + 1):
                video.outlines[output[TRANSPARENT + level]] = pixel_outline(size, level)
            for edge, offset in EDGE_OFFSETS.items():
                for level in range(1, LEVELS):
                    video.outlines[output[offset + level]] = pixel_outline(size, level, edge)

        c.a.add(
            [
                c.a.rule(c.vals(tint), c.move(tint, self.tiles), back=[c.vis(large, self.tiles)]),
                c.a.rule(ends[10], c.const(ends[10], wide), back=[c.vals(self.tiles)]),
            ],
            c.vis(markers, tint, ends[10]),
        )
        c.multi(
            {
                **{v: [] for v in c.vis(markers, *palette, variable, mixed, high, ends)},
                **{v: [self.positions[k]] for k, v in pos.items()},
                **{v: [self.dots[k]] for k, v in tint.items()},
                ends[10]: [self.advance],
            }
        )

    def terminal_data(self, terminal, slot):
        """All 64 pixels share one terminal cell, including transparent ones."""
        data = {self.advance: []}
        for i, p in self.positions.items():
            data[p] = ([slot] if i == 0 else []) + [terminal.ink(p)]
        for name in self.dots.values():
            ink = terminal.ink(name)
            data[name] = [ink]
            if name in self.layers:
                self.layers[ink] = self.layers[name]
        return data

    def position(self, font, video):
        """Apply pixel offsets after the terminal has attached its marks."""
        ink = video.terminal.inks
        dots = tuple(self.dots.values()) + tuple(ink[v] for v in self.dots.values())
        tiles = tuple(self.tiles.values())
        pairs = {}
        for i, p in self.positions.items():
            y, x = divmod(i, 8)
            for group, pitch, left, top in (
                (dots, INLINE, (ADVANCE - 8 * INLINE) // 2, 630),
                (tiles, PREVIEW, 0, video.top(0)),
            ):
                pairs[((p, ink[p]), group)] = (
                    None,
                    buildValue(
                        {"XPlacement": left + x * pitch, "YPlacement": top - (y + 1) * pitch}
                    ),
                )
        return buildLookup(
            [buildPairPosClassesSubtable(pairs, font.getReverseGlyphMap())], table="GPOS"
        )
