"""Scan out the same indexed 8 × 8 bitmap on the terminal or display."""

from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from src.display.framebuffer import Framebuffer
    from src.display.terminal import Terminal
    from src.machine.native import NativeMachine

from fontTools.misc.roundTools import otRound
from fontTools.otlLib.builder import buildLookup, buildPairPosClassesSubtable, buildValue
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables._g_l_y_f import Glyph
from fontTools.ttLib.tables.otBase import BaseTable

from src.display.bitmap.axis import LEVELS
from src.display.bitmap.codec import ALPHABET, HEX
from src.display.bitmap.transfer import pattern
from src.font.outlines import ADVANCE, rectangle

TRANSPARENT = 256
FULL = TRANSPARENT + LEVELS
# Transparent and full pixels are shared by every direction. The remaining
# slots hold the intermediate thicknesses, in neighbor preference order.
EDGE_OFFSETS = {
    edge: FULL + i * (LEVELS - 1) for i, edge in enumerate(("left", "right", "top", "bottom"))
}
INLINE = 70
PREVIEW = 1600


def pixel_outline(size: int, level: int = LEVELS, edge: str | None = None) -> Glyph:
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


def align_pixels(
    cpu: NativeMachine,
    pos: dict[int, str],
    tint: dict[int, str],
    markers: list[str],
    protected: str,
) -> None:
    """Grow partial pixels from the first shared edge within the same bitmap."""
    # Positions alternate with ink. Skip seven cells to reach the adjacent
    # row. Headers stop vertical matches and column checks prevent wrapping.
    positions = cpu.vals(pos)
    pixels = cpu.vis(tint, protected)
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
        aligned = cpu.sub({p: tint[offset + n] for n, p in partial.items()})
        rules.append(cpu.a.rule(cpu.vals(partial), aligned, **contexts[edge]))
    cpu.a.add(rules, cpu.vis(markers, positions, pixels))
    cpu.sub({protected: full}, tag="rlig")


class ColorGlyphs:
    def __init__(self, cpu: NativeMachine, printed: dict[int, str]) -> None:
        self.printed = printed
        self.fresh = cpu.field("paint.fresh", printed)
        self.preview = cpu.field("paint.preview", printed)
        self.start = self.preview[ord("!")]
        self.layers = {}

    def capture(self, video: Framebuffer, mono: list[int]) -> int:
        """SHOW reads the file at RAM[0] or the serialized draft at RAM[2]."""
        snapshot = video.dma.color.preview(video.margin, video.reset, self.fresh)
        return video.cpu.action(
            [
                video.cpu.apply(
                    video.cpu.pc_all,
                    snapshot,
                    [video.cpu.Y[y]] + [video.cpu.vals(video.cpu.ram)] * y + pattern(video.cpu.ram),
                )
                for y in (0, 2)
            ]
            + [video.cpu.apply(video.cpu.pc_all, mono)],
            [video.cpu.Y, video.cpu.ram],
        )

    def publish(self) -> dict[str, list[str]]:
        return {v: [self.preview[k]] for k, v in self.fresh.items()}

    def scanout(self, video: Framebuffer) -> None:
        small, large = video.cpu.g("paint.small"), video.cpu.g("paint.large")
        markers = [small, large]
        raw = self.printed
        video.cpu.multi(
            {
                **{v: [raw[k]] for k, v in self.preview.items()},
                self.start: [video.margin, large],
                raw[ord("!")]: [small],
            }
        )
        variable = video.cpu.g("paint.variable")
        # These DMA fields are no longer live once terminal scanout begins.
        palette = [
            dict(enumerate(video.cpu.vals(video.dma.lanes[i])[: LEVELS + 1 if i == 1 else 16]))
            for i in range(6)
        ]
        video.cpu.a.add(
            [
                video.cpu.chain(
                    [markers] + [video.cpu.vals(raw)] * 6,
                    [
                        (
                            i + 1,
                            video.cpu.sub(
                                {raw[ord(ch)]: part[n] for n, ch in enumerate(HEX)}
                                | ({raw[ord("V")]: variable} if i == 0 else {})
                                | ({raw[ord("G")]: part[16]} if i == 1 else {})
                            ),
                        )
                        for i, part in enumerate(palette)
                    ],
                )
            ],
            video.cpu.vis(markers, raw),
        )

        # Decode six bits at a time. The low plane supplies a position
        # marker for each pixel. Only the last marker of each group is
        # visible to the next group, keeping the cursor moving forward.
        self.positions = {i: video.cpu.g(f"paint.pos{i}", internal=False) for i in range(64)}
        pos = {i: video.terminal.ink(v) for i, v in self.positions.items()}
        index = video.cpu.field("paint.slot", range(4))
        high = {i: video.dma.color.work[ord(ch)] for i, ch in enumerate(ALPHABET)}
        ends = video.cpu.field("paint.group", range(11))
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
                groups.append(
                    video.cpu.a.rule(
                        video.cpu.vals(raw), video.cpu.multi(expand, tag=None), back=[previous]
                    )
                )
                previous = pos[i * 6 + len(bits) - 1] if field is index else ends[i]
        video.cpu.a.add(groups, video.cpu.vis(markers, raw, pos, ends))

        # Each position sees just its own set high bit, bounded by the
        # final group marker. The cursor stays in the low plane.
        low = {0: index[0], 1: index[1]}
        selected = video.cpu.field("paint.selected", low)
        select = video.cpu.move(low, selected)
        raise_bit = video.cpu.move(selected, index, lambda n: n + 2)
        combine = []
        for k, marker in pos.items():
            check = video.cpu.table(
                [video.cpu.a.rule(video.cpu.vals(selected), raise_bit, ahead=[high[k]])],
                video.cpu.vis(selected, high[k], ends[10]),
            )
            combine.append(
                video.cpu.chain([marker, video.cpu.vals(low)], [(1, select), (1, check)])
            )
        video.cpu.a.add(combine, video.cpu.vis(pos, low))
        video.cpu.sub({v: index[n] for n, v in selected.items()}, tag="rlig")

        # A true mixture has pixels exclusive to each master. In that
        # case shared pixels remain full, but do not attract their partial
        # neighbors. Stop both probes at the next glyph header.
        mixed = video.cpu.g("paint.mixed")
        protected = video.cpu.g("paint.protected")
        check_second = video.cpu.table(
            [video.cpu.a.rule(variable, video.cpu.const(variable, mixed), ahead=[index[2]])],
            video.cpu.vis(variable, palette[0], index[2]),
        )
        video.cpu.a.add(
            [video.cpu.a.rule(variable, check_second, ahead=[index[1]])],
            video.cpu.vis(variable, palette[0], index[1]),
        )
        video.cpu.a.add(
            [video.cpu.a.rule(index[3], video.cpu.const(index[3], protected), back=[mixed])],
            video.cpu.vis(mixed, variable, palette[0], index[3]),
        )

        # Terminal ink is already a mark. Reuse it as the intermediate
        # color until we know which of the two output sizes to draw.
        self.dots = {
            i: video.cpu.g(f"paint.dot{i}", internal=False)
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
                video.cpu.a.rule(
                    video.cpu.vals(index), video.cpu.sub(mapping), back=[marker, [mixed, variable]]
                )
            )
        video.cpu.a.add(master_rules, video.cpu.vis(mixed, variable, palette[0], palette[1], index))
        upper = video.cpu.field("paint.upper", range(16))
        for i in range(3):
            hi, lo = palette[2 * i : 2 * i + 2]
            pixel = index[i + 1]
            first = video.cpu.table(
                [
                    video.cpu.a.rule(pixel, video.cpu.const(pixel, upper[n]), back=[v])
                    for n, v in hi.items()
                ],
                video.cpu.vis(pixel, hi),
            )
            second = video.cpu.table(
                [
                    video.cpu.a.rule(
                        video.cpu.vals(upper),
                        video.cpu.move(upper, tint, lambda n, k=k: 16 * n + k),
                        back=[v],
                    )
                    for k, v in lo.items()
                    if k < 16
                ],
                video.cpu.vis(upper, lo),
            )
            video.cpu.a.add([video.cpu.apply(pixel, [first, second])], [pixel])
        video.cpu.sub({index[0]: tint[TRANSPARENT]}, tag="rlig")

        align_pixels(video.cpu, pos, tint, markers, protected)

        self.advance = video.cpu.g("paint.advance", width=ADVANCE, internal=False)
        wide = video.cpu.g("paint.width", width=8 * PREVIEW, internal=False)
        self.tiles = {i: video.cpu.g(f"paint.tile{i}", internal=False) for i in tint}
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

        video.cpu.a.add(
            [
                video.cpu.a.rule(
                    video.cpu.vals(tint),
                    video.cpu.move(tint, self.tiles),
                    back=[video.cpu.vis(large, self.tiles)],
                ),
                video.cpu.a.rule(
                    ends[10],
                    video.cpu.multi({ends[10]: [wide, video.tail]}, tag=None),
                    back=[video.cpu.vals(self.tiles)],
                ),
            ],
            video.cpu.vis(markers, tint, ends[10]),
        )
        video.cpu.multi(
            {
                **{v: [] for v in video.cpu.vis(markers, *palette, variable, mixed, high, ends)},
                **{v: [self.positions[k]] for k, v in pos.items()},
                **{v: [self.dots[k]] for k, v in tint.items()},
                ends[10]: [self.advance],
            }
        )

    def terminal_data(self, terminal: Terminal, slot: str) -> dict[str, list[str]]:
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

    def position(self, font: TTFont, video: Framebuffer) -> BaseTable:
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
        return cast(
            BaseTable,
            buildLookup(
                [buildPairPosClassesSubtable(pairs, font.getReverseGlyphMap())], table="GPOS"
            ),
        )
