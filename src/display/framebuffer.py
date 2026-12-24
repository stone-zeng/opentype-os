"""Shared, column-major RGB framebuffer implemented by OpenType tables.

The CPU expands a region on first access. Both fonts use the same pixel
indices, address decoding and positioning. Only the color tables differ.
"""

from collections.abc import Callable
from types import ModuleType
from typing import Any

from fontTools.fontBuilder import FontBuilder
from fontTools.otlLib.builder import buildLookup, buildPairPosClassesSubtable, buildValue
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import newTable

from ..font import color
from ..font.ot import ot, record
from . import codepoints, editor
from .archery import Archery
from .axis import Axis
from .blitter import transfers
from .dma import BitmapDMA
from .paint import ColorGlyphs
from .qr import QRDisplay
from .radar import Radar
from .terminal import Terminal
from .video import Player

SIDE = 256
TILE = 16
PITCH = 50
COLORS = 1 << 8


def channels(index: int) -> tuple[int, int, int]:
    """Unpack a byte in RGB332 order."""
    return index >> 5, (index >> 2) & 7, index & 3


def rgb(index: int) -> color.RGBA:
    r, g, b = channels(index)
    return r / 7, g / 7, b / 3, 1.0


def foreground(index: int) -> bool:
    """Render the brighter half of the luma range in the text foreground."""
    r, g, b = channels(index)
    return (299 * r + 587 * g) * 3 + 114 * b * 7 >= 500 * 7 * 3


class Framebuffer:
    def __init__(self, cpu: ModuleType) -> None:
        self.cpu = cpu
        self.terminal = Terminal(cpu)
        self.mem = cpu.field("pixel", range(COLORS))
        self.block = cpu.field("scan", range(SIDE // TILE))
        self.group = cpu.g("vgroup")
        self.column = cpu.g("vcolumn")
        self.end = cpu.g("vend")
        self.advance = cpu.g("vstep", width=PITCH, internal=False)
        self.axis = Axis(cpu)
        self.dma = BitmapDMA(cpu, self.axis.level)
        self.qr = QRDisplay(cpu)
        self.radar = Radar(cpu)
        self.archery = Archery(cpu)
        self.player = Player(cpu)
        # Blitting finishes before the fill pass. Neither operation keeps
        # temporary bytes across service boundaries.
        self.scratch = (cpu.field("vskip", self.mem), cpu.field("vbound", range(SIDE)))
        self.colors = [rgb(i) for i in self.mem] + self.radar.meter_colors
        self.outlines = {}
        self.glyphs = ColorGlyphs(cpu, self.dma.colored)
        self.editor = editor.instructions(cpu) | self.axis.instructions()
        self.base = cpu.g("vbase")
        self.off, self.margin = cpu.g("voff"), cpu.g("vmargin")
        self.screen = [
            self.off,
            self.margin,
            self.qr.start,
            self.glyphs.start,
            *self.radar.starts,
            *self.archery.starts,
            *self.player.starts.values(),
        ]
        self.reset = cpu.g("vreset")
        self.test = cpu.g("vtest")
        self.clear = cpu.field("vclear", range(COLORS))
        self.span = cpu.field("vspan", range(COLORS))
        self.active, self.stop = cpu.g("vactive"), cpu.g("vstop")
        pcs = cpu.vals(cpu.dyn) + tuple(cpu.group("\\"))
        self.wait = {p: cpu.g("vio_" + p) for p in pcs}
        self.park = {v: cpu.g("vioB_" + p) for p, v in self.wait.items()}
        dot, bar, line = [cpu.g(name, internal=False) for name in ("vrect", "vbar", "vline")]
        self.rects = {
            dot: (0, PITCH),
            bar: (0, PITCH * TILE),
            line: (self.top(SIDE), self.top(0)),
        }
        self.layers = {v: [(dot, k)] for k, v in self.mem.items()}
        self.layers.update({v: [(bar, k)] for k, v in self.span.items()})
        for j in self.block:
            self.rects[cpu.g(f"strip{j}", internal=False)] = (
                self.top((j + 1) * TILE),
                self.top(j * TILE),
            )

        # A cold column costs one glyph. Opening it exposes sixteen bars.
        # Only a nonuniform bar needs sixteen independently positioned pixels.
        self.cols, self.whole, self.groups = {}, {}, {}
        self.tiles = {v: [self.mem[i]] * TILE for i, v in self.span.items()}

        def column(name, values, solid=False):
            cold = cpu.g("cold_" + name)
            ink = cpu.g(name, width=PITCH, internal=False)
            self.whole[cold] = ink
            self.layers[ink] = (
                [(line, values[0])] if solid else [(f"strip{j}", v) for j, v in enumerate(values)]
            )
            pages = [g for j, value in enumerate(values) for g in (self.block[j], self.span[value])]
            self.cols[cold] = [self.column, *pages, self.end]
            group = cpu.g("group_" + name)
            self.groups[group] = [self.group] + [cold] * TILE
            return group

        self.screens = {}
        for i, flag in self.clear.items():
            group = column(f"solid{i}", [i] * len(self.block), solid=True)
            self.screens[flag] = [self.margin] + [group] * (SIDE // TILE)
        self.screens[self.base] = self.screens[self.clear[0]]
        self.screens[self.test] = [self.margin] + [
            column(f"chart{x}", [self.sample(x, y) for y in self.block])
            for x in range(SIDE // TILE)
        ]
        # A transposed bitmap byte represents a column of eight 32 x 32 squares.
        self.wall = {
            byte: [column(f"wall{i}", [255 * ((i >> (7 - y // 2)) & 1) for y in self.block])] * 2
            for i, byte in self.dma.columns.items()
        }

        self.begin = cpu.g("vbegin")

    def top(self, y: int) -> int:
        return 350 + (SIDE // 2 - y) * PITCH

    def sample(self, x: int, y: int) -> int:
        return ((x & 7) << 5) | ((y & 7) << 2) | ((y >> 3) << 1) | (x >> 3)

    def allocate(self, service: str) -> None:
        """Power up on first VRAM access. Inline text uses only the terminal."""
        c = self.cpu
        video_ops = [v for n, v in c.IM.items() if chr(n) not in "JTneQbqh"]
        # Replace a QR image, color preview, game or video with a blank screen on
        # first pixel access. RESET discards the old payload at flush.
        inactive = [v for v in self.screen if v != self.margin]
        power_on = c.multi(
            {self.off: [self.base], **{v: [self.base, self.reset] for v in inactive[1:]}}, tag=None
        )
        c.a.add(
            [c.a.rule(inactive, power_on, back=[video_ops, c.pc_all, service])],
            c.vis(service, c.pc_all, c.IM, inactive),
        )
        c.multi(self.screens)
        c.multi(self.groups)

    def request(self) -> int:
        """Dispatch terminal and graphics instructions, suspending for buffer growth."""
        c = self.cpu
        # Non-consuming poll of the terminal input FIFO.
        ready = c.action(
            [
                c.chain([c.pc_all, c.vals(c.F)], [(1, c.put("f", 1))], ahead=[c.vals(c.inp)]),
                c.chain([c.pc_all, c.vals(c.F)], [(1, c.put("f", 0))]),
            ],
            [c.F, c.inp],
        )

        def coordinate(target: str) -> int:
            upper = c.word[1:]
            return c.action(
                [
                    c.apply(c.pc_all, [c.copy("a", target)], [c.reg[k][0] for k in upper]),
                    c.apply(c.pc_all, [c.const(c.pc_all, c.fault)]),
                ],
                [c.reg[k] for k in upper],
            )

        return c.action(
            [
                *[
                    c.apply(c.pc_all, [coordinate(k)], [c.IM[ord(op)]])
                    for op, k in zip("ABCD", c.aux, strict=True)
                ],
                c.apply(c.pc_all, [coordinate("x")], [c.IM[ord("X")]]),
                c.apply(c.pc_all, [coordinate("t")], [c.IM[ord("Y")]]),
                c.apply(c.pc_all, [self.dma.valid()], [c.IM[ord("H")]]),
                c.apply(c.pc_all, self.dma.print_bitmap, [c.IM[ord("T")]]),
                c.apply(c.pc_all, self.dma.load, [c.IM[ord("S")]]),
                c.apply(c.pc_all, self.dma.store, [c.IM[ord("v")]]),
                c.apply(c.pc_all, [ready], [c.IM[ord("?")]]),
                *[
                    c.apply(c.pc_all, ops, [c.IM[ord(op)]])
                    for op, ops in codepoints.instructions(c, self.dma).items()
                ],
                *[
                    c.apply(c.pc_all, ops, [c.IM[ord(op)]])
                    for op, ops in self.editor.items()
                    if op not in "ne"
                ],
                c.apply(c.pc_all, [c.sub(self.wait)]),
            ],
            [c.IM],
        )

    def service(self) -> None:
        """Retire one pending transfer per process between scheduler passes.

        An I/O wait PC encodes the calling address. Only the operand and
        affected lanes of a waiting background task need to be unparked.
        """
        c = self.cpu
        parked = c.vals(self.park)
        lanes = c.sequence(["f", "b", "x", "y", "t", "im", *c.word, *c.aux])

        def swap(pcs, src, dst):
            c.a.add(
                [
                    c.chain(
                        [pcs, *[c.vals(src[k]) for k in lanes]],
                        [(i + 1, c.move(src[k], dst[k])) for i, k in enumerate(lanes)],
                    )
                ],
                c.vis(pcs, *[src[k] for k in lanes]),
            )

        service = c.g("videoService")
        next_ip = c.sub({v: c.dyn.get(k + 2, c.done) for k, v in c.dyn.items()} | c.next_pc)
        instructions, blit_flush = self.instructions()
        dispatch = c.action(
            [c.apply(c.pc_all, ops, [c.IM[ord(key)]]) for key, ops in instructions.items()]
            + [c.apply(c.pc_all, [c.const(c.pc_all, c.fault)])],
            [c.IM],
        )
        c.multi({v: [service, k] for k, v in self.wait.items()})
        start = len(c.a.features["rlig"])
        self.allocate(service)
        c.a.add([c.chain([c.pc_all], [(0, dispatch)], back=[service])], c.vis(service, c.pc_all))
        self.qr.flush(c)
        blit_flush()
        self.flush()
        end = len(c.a.features["rlig"])
        remove = c.multi({service: []}, tag=None)
        finished = c.vis(c.pc_all, c.fault, c.overflow)
        c.a.add(
            [c.chain([service, finished], [(1, next_ip), (0, remove)])], c.vis(service, finished)
        )
        swap(parked, c.parked, c.reg)
        c.multi({self.park[v]: [service, k] for k, v in self.wait.items()})
        c.a.repeat(start, end, 1)
        # Only the background transfer still has a service marker. Use it
        # to restore the registers before parking the PC, avoiding a second
        # temporary glyph for each possible return address.
        swap(service, c.reg, c.parked)
        c.a.add(
            [c.chain([service, finished], [(1, next_ip), (1, c.sub(c.otherpc)), (0, remove)])],
            c.vis(service, finished),
        )

    def instructions(self) -> tuple[dict[str, list[int]], Callable[[], None]]:
        c = self.cpu
        chain, vals, vis = c.chain, c.vals, c.vis
        pc, x, y, low = c.pc_all, c.X, c.reg["t"], c.A
        mem, blocks = vals(self.mem), vals(self.block)
        col = c.field("vx", range(TILE))
        row = c.field("vy", range(SIDE))
        segment = c.field("vseg", range(TILE))
        # The two nibbles of X select a group, then a column. The two
        # nibbles of T select a vertical page, then a pixel in that page.
        # Mark filters skip all sibling content on each descent.
        active = self.active
        open_col = self.open_col = c.multi(self.cols, tag=None)
        self.candidate = c.field("vstart", self.block)
        opening = vis(blocks, self.candidate)
        open_tile = self.open_tile = c.table(
            [chain([opening, vals(self.span)], [(1, c.multi(self.tiles, tag=None))])],
            vis(opening, self.span, mem),
        )
        columns = [self.column, *self.cols]
        descend = c.table(
            [
                chain(
                    [col[i]] + [columns] * (i + 1),
                    [
                        (0, c.const(col, self.group)),
                        (1 + i, open_col),
                        (1 + i, c.const(self.column, active)),
                    ],
                )
                for i in col
            ],
            vis(col, columns),
        )
        groups = [self.group]

        def select_column(register, action, offset=0):
            return c.action(
                [
                    chain(
                        [pc, register[n]] + [groups] * ((n + offset) // TILE + 1),
                        [
                            (
                                2 + (n + offset) // TILE,
                                c.const(self.group, col[(n + offset) % TILE]),
                            ),
                            (2 + (n + offset) // TILE, action),
                        ],
                    )
                    for n in range(SIDE - offset)
                ],
                [register, groups],
            )

        def insert(marker):
            prefix = c.multi({k: [marker, k] for k in columns}, tag=None)
            return prefix, c.table(
                [
                    chain(
                        [col[i]] + [columns] * (i + 1),
                        [(0, c.const(col, self.group)), (1 + i, prefix)],
                    )
                    for i in col
                ],
                vis(col, columns),
            )

        choose_col = select_column(x, descend)
        begin = select_column(x, insert(self.begin)[1])
        stop = select_column(c.reg["aux1"], insert(self.stop)[1], 1)
        # Mark just the addressed byte so the bus skips all other pixels.
        data = c.field("vdata", range(COLORS))
        mark = c.move(self.mem, data)
        cell = c.table(
            [chain([segment[i]] + [mem] * (i + 1), [(1 + i, mark)]) for i in segment],
            vis(segment, mem),
        )
        inside = c.table(
            [
                chain(
                    [row[n]] + [blocks] * (n // TILE + 1),
                    [
                        (0, c.const(row, self.column)),
                        (1 + n // TILE, open_tile),
                        (1 + n // TILE, c.const(self.block, segment[n % TILE])),
                        (1 + n // TILE, cell),
                        (1 + n // TILE, c.const(segment, self.block[n // TILE])),
                    ],
                )
                for n in row
            ],
            vis(row, blocks),
        )
        choose_row = c.action(
            [chain([pc, y[n], active], [(2, c.const(active, row[n])), (2, inside)]) for n in row],
            [y, active],
        )
        address = [choose_col, choose_row]
        # Stores truncate the accumulator to one byte. Loads zero-extend it.
        write = [
            c.action(
                [chain([pc, low[i], vals(data)], [(2, c.const(data, self.mem[i]))]) for i in data],
                [low, data],
            ),
        ]
        read = [
            c.zero_high(),
            c.read_byte(data),
            c.action([chain([pc, vals(data)], [(1, c.move(data, self.mem))])], [data]),
        ]

        def check(ops):
            return c.action(
                [
                    c.apply(pc, address + ops, [vals(x)[:SIDE]]),
                    c.apply(pc, [c.const(pc, c.fault)]),
                ],
                [x],
            )

        redraw = c.action(
            [chain([pc, self.margin], [(1, c.const(self.margin, self.test))])], [self.margin]
        )
        wallpaper = c.action(
            [chain([pc, self.margin], [(1, c.const(self.margin, self.reset))])], [self.margin]
        )
        # Erase both output devices at the same service boundary. A later
        # VRAM access will power up a fresh, zero-filled framebuffer.
        screen = self.screen
        erase = c.action(
            [
                chain(
                    [pc, c.outmark, screen],
                    [(1, c.const(c.outmark, c.display)), (2, c.const(screen, self.off))],
                )
            ],
            [c.outmark, screen],
        )
        fetch = self.dma.fetch()
        blit, flush = transfers(self, select_column, insert, fetch)

        def game_instructions(*coordinates) -> list[int]:
            # Stage all coordinates ahead of RESET so replacing a previous
            # game removes its entire payload, including the old ring.
            pending = [c.g(f"game.pending{i}") for i in range(len(coordinates))]
            game_screen = c.multi({v: [*pending, self.reset] for v in screen}, tag=None)
            steps = [c.action([chain([pc, screen], [(1, game_screen)])], [screen])]
            for marker, (source, choices, select) in zip(pending, coordinates, strict=True):
                steps.append(
                    c.action(
                        [
                            chain(
                                [pc, [v for n, v in source.items() if select(n) == i], marker],
                                [(2, c.const(marker, choice))],
                            )
                            for i, choice in enumerate(choices)
                        ],
                        [source, marker],
                    )
                )
            return steps

        instructions = {
            "P": [check(write)],
            "R": [check(read)],
            "G": [redraw],
            "J": [erase],
            "Q": self.qr.capture(self),
            "h": self.player.instructions(self),
            "b": game_instructions((c.A, self.radar.starts, lambda n: n % len(self.radar.starts))),
            "q": game_instructions(
                (c.A, self.archery.starts, self.archery.fold),
                (c.reg["z"], self.archery.heights, self.archery.fold),
            ),
            "W": [self.glyphs.capture(self, [fetch, self.dma.transpose(), wallpaper])],
            "n": self.editor["n"],
            "e": self.editor["e"],
            "F": self.rectangle(begin, stop),
            **blit,
        }
        # Automatic editing previews show the selected master. Explicit
        # SHOW commands and inline text use the current axis value.
        fresh, mode = self.glyphs.fresh, c.reg["colored"]
        select = c.action(
            [
                c.chain(
                    [pc, mode[n], fresh[ord("!")], fresh[ord("V")], c.vals(fresh)],
                    [(4, c.setv(fresh, ord(value)))],
                )
                for n, value in ((2, "0"), (3, "G"))
            ],
            [fresh, mode],
        )
        instructions["Z"] = [*instructions["W"], select]
        return instructions, flush

    def rectangle(self, begin, stop) -> list[int]:
        """Select an inclusive X interval. A full repaint never expands the old image."""
        c = self.cpu
        pc, x, y, right, bottom = c.pc_all, c.X, *(c.reg[k] for k in c.aux[:3])
        fault = c.const(pc, c.fault)

        def ordered(lo, hi):
            # Both register pairs occur in increasing order in the frame.
            return c.action(
                [c.chain([pc], [], ahead=[lo[i], c.vals(hi)[i:]]) for i in range(SIDE)]
                + [c.apply(pc, [fault])],
                [lo, hi],
            )

        clear = c.action(
            [
                c.chain([pc, c.A[i], self.margin], [(2, c.const(self.margin, flag))])
                for i, flag in self.clear.items()
            ],
            [c.A, self.margin],
        )
        return [
            c.action(
                [
                    c.apply(pc, [clear], [x[0], y[0], right[255], bottom[255]]),
                    c.apply(pc, [ordered(x, right), ordered(y, bottom), stop, begin]),
                ],
                [x, y, right, bottom],
            )
        ]

    def paint(self) -> None:
        """Broadcast the rectangle across columns, then paint the selected bars."""
        c = self.cpu
        vals, vis, chain = c.vals, c.vis, c.chain
        columns = [self.column, *self.cols]
        # Preserve the source of each cold column at both ends of the
        # selected interval. Open columns already have addressable pages.
        cold = {k: c.g("fill_" + k) for k in self.cols}
        top, bottom = c.g("fillTop"), c.g("fillBottom")
        activate = c.multi(
            {k: [v, top, bottom, v] for k, v in cold.items()} | {self.column: [self.active]},
            tag=None,
        )
        c.a.add(
            [chain([columns], [(0, activate)], back=[vis(self.active, self.begin, cold)])],
            vis(columns, self.active, self.begin, self.stop, cold),
        )
        c.multi({self.stop: [], self.begin: []})

        def broadcast(target, source, result):
            # Each updated cell carries the byte to the next one. Unrelated
            # cells are invisible, so no scan back to the CPU is needed.
            c.a.add(
                [
                    chain(
                        [target], [(0, c.const(target, result[i]))], back=[[source[i], result[i]]]
                    )
                    for i in result
                ],
                vis(target, source, result),
            )

        candidate = self.candidate
        selected = c.field("vpaint", self.block)
        ignored, bounds = self.scratch
        pixels = vis(self.mem, ignored)
        headers = vis(self.block, candidate)
        skip = c.move(self.mem, ignored)
        middle = c.g("vmiddle")
        edge = c.field("vedge", self.block)
        expand = c.multi(self.tiles, tag=None)
        for start, reg, before, after in (
            (True, "aux0", self.active, middle),
            (False, "aux2", middle, self.column),
        ):
            broadcast(before, c.reg[reg], bounds)
            rules = []
            mark = c.move(self.block, candidate) if start else c.move(candidate, selected)
            src, dst = (self.block, candidate) if start else (candidate, selected)
            for n, glyph in bounds.items():
                j, i = divmod(n, TILE)
                interval = range(j, len(self.block)) if start else range(j + 1)
                cut = i != (0 if start else TILE - 1)
                actions = [(k + 1, c.move(src, edge) if cut and k == j else mark) for k in interval]
                rules.append(chain([glyph] + [headers] * len(self.block), actions))
            c.a.add(rules, vis(bounds, headers))

            # Expand boundary bars in stream order, never in a caller that
            # has to rewind to a preceding page marker afterwards.
            c.a.add(
                [c.a.rule(vals(self.span), expand, back=[vals(edge)])], vis(edge, self.span, pixels)
            )
            trim = []
            for i in range(TILE):
                omit = range(i) if start else range(i + 1, TILE)
                if omit:
                    protect = c.table(
                        [
                            chain(
                                [vals(edge)] + [pixels] * TILE,
                                [(0, c.move(edge, dst))] + [(k + 1, skip) for k in omit],
                            )
                        ],
                        vis(edge, pixels),
                    )
                    trim.append(chain([vals(edge)], [(0, protect)], back=[vals(bounds)[i::TILE]]))
            c.a.add(trim, vis(bounds, edge))
            c.sub(dict.fromkeys(vals(bounds), after), tag="rlig")

        c.sub({v: self.block[j] for j, v in candidate.items()}, tag="rlig")
        bar, point = c.g("vbarInk"), c.g("vdotInk")
        restore = c.move(selected, self.block)
        target = c.const(self.mem, point)
        c.a.add(
            [
                chain(
                    [vals(selected), vals(self.span)], [(0, restore), (1, c.const(self.span, bar))]
                ),
                chain(
                    [vals(selected)] + [pixels] * TILE,
                    [(0, restore)] + [(i + 1, target) for i in range(TILE)],
                ),
            ],
            vis(selected, self.span, pixels),
        )
        # Cold columns need no read/modify/write. Keep the untouched prefix
        # and suffix packed until the ink is known, so a wide rectangle
        # doesn't exceed the shaper's operation budget moving between bars.

        upper, lower = c.field("fillUpper", self.block), c.field("fillLower", self.block)
        head, tail = c.field("fillHead", range(TILE)), c.field("fillTail", range(TILE))
        prefix, suffix = c.field("fillPrefix", self.block), c.field("fillSuffix", self.block)

        broadcast(top, c.reg["aux0"], bounds)
        c.multi(
            {g: [prefix[n // TILE], head[n % TILE], upper[n // TILE]] for n, g in bounds.items()}
        )
        broadcast(bottom, c.reg["aux2"], bounds)
        c.multi(
            {g: [lower[n // TILE], tail[n % TILE], suffix[n // TILE]] for n, g in bounds.items()}
        )

        # The high nibbles select a template. Split the interior into runs
        # of at most four bars, so there are only 32 distinct run shapes.
        # Both boundary broadcasts have consumed bounds before pairs appear.
        pairs = bounds
        remove = c.multi({k: [] for k in upper.values()}, tag=None)
        combine = []
        for n in upper:
            pack = c.move(lower, pairs, lambda i, n=n: n * TILE + i)
            combine.append(chain([upper[n], vals(lower)], [(1, pack), (0, remove)]))
        c.a.add(combine, vis(upper, lower))
        first, last, same = c.g("fillFirst"), c.g("fillLast"), c.g("fillSame")
        layouts, chunks = {}, {}
        for n, glyph in pairs.items():
            lo, hi = divmod(n, TILE)
            if lo > hi:
                continue
            if lo == hi:
                layouts[glyph] = [same]
                continue
            interior = []
            for offset in range(0, TILE, 4):
                pages = tuple(i for i in range(offset, offset + 4) if lo < i < hi)
                if pages:
                    if pages not in chunks:
                        chunks[pages] = c.g(f"fillBars{pages[0]}_{pages[-1]}")
                    interior.append(chunks[pages])
            layouts[glyph] = [first, *interior, self.block[hi], last]
        c.multi(layouts)

        # The low nibbles trim just the first and last bars. A rectangle
        # contained in one bar has both cuts on the same run.
        runs = c.field("fillRun", range(1, TILE + 1))
        cuts = [c.a.rule(first, c.const(first, runs[TILE - i]), back=[head[i]]) for i in head]
        cuts += [c.a.rule(last, c.const(last, runs[i + 1]), ahead=[tail[i]]) for i in tail]
        cuts += [
            c.a.rule(same, c.const(same, runs[j - i + 1]), back=[head[i]], ahead=[tail[j]])
            for i in head
            for j in range(i, TILE)
        ]
        c.a.add(cuts, vis(head, tail, first, last, same))

        # One color transfer per run. Expand it at the destination cursor.
        # The layout expansion has consumed all boundary pairs.
        seed, ink = c.g("fillSeed"), pairs
        markers = vis(runs, chunks.values())
        c.multi({r: [r, seed] for r in markers})
        broadcast(seed, c.A, ink)
        launch = []
        for count, marker in runs.items():
            emit = {
                v: [self.span[i]] if count == TILE else [self.mem[i]] * count
                for i, v in ink.items()
            }
            launch.append(c.a.rule(vals(ink), c.multi(emit, tag=None), back=[marker]))
        for pages, marker in chunks.items():
            emit = {
                v: [q for k in pages for q in (self.block[k], self.span[i])] for i, v in ink.items()
            }
            launch.append(c.a.rule(vals(ink), c.multi(emit, tag=None), back=[marker]))
        c.a.add(launch, vis(markers, ink))
        c.multi({k: [] for k in markers})

        for marker, field in ((bar, self.span), (point, self.mem)):
            # The preceding launch consumed the ink; each broadcast below
            # also consumes it before the next one starts.
            broadcast(marker, c.A, ink)
            c.sub({v: field[i] for i, v in ink.items()}, tag="rlig")
        c.sub({v: self.mem[i] for i, v in ignored.items()}, tag="rlig")

        # Each cold column is [column, scan0, span0, ..., scan15, span15, end].
        # Splice intact bars around the fill. Only the two boundary colors
        # need to survive separately until their pixel count is known.
        # The warm-column paint has restored ignored pixels and consumed ink.
        # Reuse those fields for the two cold-column boundary colors.
        before, after = ignored, ink
        front = {self.span[i]: before[i] for i in self.span}
        back = {self.span[i]: after[i] for i in self.span}
        pieces = []
        for j in self.block:
            k = 2 * j + 2
            heads = {cold[g]: col[:k] + [front[col[k]]] for g, col in self.cols.items()}
            tails = {cold[g]: [back[col[k]]] + col[k + 1 :] for g, col in self.cols.items()}
            pieces.append(c.a.rule(vals(cold), c.multi(heads, tag=None), ahead=[prefix[j]]))
            pieces.append(c.a.rule(vals(cold), c.multi(tails, tag=None), back=[suffix[j]]))
        c.a.add(pieces, vis(cold, prefix, suffix))
        c.multi({k: [] for k in vis(prefix, suffix)})
        crop = []
        for n in range(TILE):
            emit = c.multi(
                {v: [self.mem[i]] * n for field in (before, after) for i, v in field.items()},
                tag=None,
            )
            crop.append(c.a.rule(vals(before), emit, ahead=[head[n]]))
            crop.append(c.a.rule(vals(after), emit, back=[tail[TILE - n - 1]]))
        c.a.add(crop, vis(before, after, head, tail))
        c.multi({k: [] for k in vis(head, tail)})

    def storage(self) -> list[str]:
        """All VRAM glyphs, from unopened groups down to individual pixels."""
        return self.cpu.vis(
            self.qr.start,
            self.radar.starts,
            self.archery.starts,
            self.archery.heights,
            self.player.starts,
            self.qr.payload,
            self.glyphs.preview,
            self.group,
            self.groups.keys(),
            self.column,
            self.cols.keys(),
            self.end,
            self.block,
            self.span,
            self.mem,
        )

    def flush(self) -> None:
        """Finish bulk updates before the other process can touch VRAM."""
        c = self.cpu
        # Exit diagnostics live in the other process's PC until render.
        # A clear acknowledges those errors without touching a live PC.
        errors = (c.fault, c.timeout, c.overflow)
        dismiss = {v: c.done for v in errors} | {c.otherpc[v]: c.inactive for v in errors}
        c.a.add(
            [c.a.rule(dismiss.keys(), c.sub(dismiss), ahead=[c.display])],
            c.vis(dismiss.keys(), c.display, c.outmark),
        )

        # Each deletion exposes the next cell to the same reset marker.
        # Rebuild the terminal from its boot layout, since one inline glyph
        # may occupy 16 or 29 physical cells but only one logical character.
        reset = c.vis(self.reset, self.test, self.clear, self.off, c.display)
        old = c.vis(
            self.storage(),
            c.terminal_output(self.dma),
            c.record_start,
            c.blank,
            c.more_output,
            c.limit,
        )
        drop = c.multi({g: [] for g in old}, tag=None)
        c.a.add([c.a.rule(old, drop, back=[reset])], c.vis(old, reset))
        c.multi(
            {
                self.reset: [],
                c.display: c.fresh_terminal(),
                **self.screens,
                **self.qr.publish(),
                **self.glyphs.publish(),
            }
        )
        columns = c.vals(self.dma.columns)
        first = {k: [self.dma.scratch, self.margin, *v] for k, v in self.wall.items()}
        c.a.add(
            [
                c.chain([columns] * 8, [(0, c.multi(first, tag=None))]),
            ],
            columns,
        )
        c.multi(self.wall)
        c.multi(self.groups)
        self.paint()

    def scanout(self) -> None:
        """Give every column one pitch of advance, including untouched columns."""
        self.qr.scanout(self)
        self.radar.scanout(self)
        self.archery.scanout(self)
        self.player.scanout(self)
        space = self.cpu.g("videoMargin", width=1200, internal=False)
        self.cpu.sub({self.end: self.advance, **self.whole, self.margin: space}, tag="rlig")

    def outline(self, name):
        """Use the same shapes for COLR layers and monochrome fallback ink."""
        pen = TTGlyphPen(None)
        if name in self.rects:
            parts = [name]
        else:
            parts = [rect for rect, value in self.layers[name] if foreground(value)]
        for part in parts:
            y0, y1 = self.rects[part]
            pen.moveTo((0, y0))
            pen.lineTo((0, y1))
            pen.lineTo((PITCH, y1))
            pen.lineTo((PITCH, y0))
            pen.closePath()
        return pen.glyph()

    def install_color(self, builder: FontBuilder) -> None:
        semantic = self.cpu.input_colors | self.cpu.output_colors
        semantic.update(
            {
                ink: semantic[source]
                for source, ink in self.terminal.inks.items()
                if source in semantic
            }
        )
        color.install(
            builder,
            semantic,
            extra_colors=self.colors,
            extra_layers=self.layers | self.glyphs.layers,
        )

    def position(self, font) -> None:
        # A solid bar needs only one pair adjustment. For unpacked pages,
        # use a single placement per pixel, with one common coverage for
        # the entire RGB332 palette.
        spans = tuple(self.span.values())
        bars = buildPairPosClassesSubtable(
            {
                ((marker,), spans): (None, buildValue({"YPlacement": self.top((j + 1) * TILE)}))
                for j, marker in self.block.items()
            },
            font.getReverseGlyphMap(),
        )
        lookup = [buildLookup([bars], table="GPOS")]
        pixel = record(ot.Coverage, glyphs=list(self.mem.values()))
        rules = []
        pixel_class = len(self.block) + 1
        for j in self.block:
            records = []
            for i in range(TILE):
                placement = self.top(j * TILE + i + 1)
                if not placement:
                    continue
                sub = record(
                    ot.SinglePos,
                    Format=1,
                    Coverage=pixel,
                    ValueFormat=2,
                    Value=buildValue({"YPlacement": placement}),
                )
                lookup.append(buildLookup([sub], table="GPOS"))
                records.append(
                    record(ot.PosLookupRecord, SequenceIndex=i + 1, LookupListIndex=len(lookup))
                )
            rule = record(ot.PosClassRule, Class=[pixel_class] * TILE, PosLookupRecord=records)
            rules.append(record(ot.PosClassSet, PosClassRule=[rule]))
        context = record(
            ot.ContextPos,
            Format=2,
            Coverage=record(ot.Coverage, glyphs=list(self.block.values())),
            ClassDef=record(
                ot.ClassDef,
                classDefs={k: i + 1 for i, k in self.block.items()}
                | dict.fromkeys(self.mem.values(), pixel_class),
            ),
            PosClassSet=[None, *rules],
        )
        lookup.insert(0, buildLookup([context], table="GPOS"))
        # Align every pixel, bar and unopened column with the first prompt.
        # Keep the original centered scanout when calt is switched off.
        # Place the QR marks before shifting all display ink together.
        qr_position = len(lookup)
        lookup.append(self.qr.position(font))
        shift = record(
            ot.SinglePos,
            Format=1,
            Coverage=record(
                ot.Coverage,
                glyphs=sorted(
                    self.layers.keys() | set(self.glyphs.tiles.values()), key=font.getGlyphID
                ),
            ),
            ValueFormat=2,
            Value=buildValue({"YPlacement": 650 - self.top(0)}),
        )
        lookup.append(buildLookup([shift], table="GPOS"))
        lookup.append(self.terminal.position(font))
        lookup.append(self.glyphs.position(font, self))
        gpos: Any = newTable("GPOS")
        lang = record(ot.LangSys, LookupOrder=None, ReqFeatureIndex=65535, FeatureIndex=[0, 1])
        script = record(ot.Script, DefaultLangSys=lang, LangSysRecord=[])
        gpos.table = record(
            ot.GPOS,
            Version=0x10000,
            ScriptList=record(
                ot.ScriptList,
                ScriptRecord=[
                    record(ot.ScriptRecord, ScriptTag=s, Script=script) for s in ("DFLT", "latn")
                ],
            ),
            FeatureList=record(
                ot.FeatureList,
                FeatureRecord=[
                    record(
                        ot.FeatureRecord,
                        FeatureTag=tag,
                        Feature=record(ot.Feature, FeatureParams=None, LookupListIndex=indices),
                    )
                    for tag, indices in (
                        ("calt", [len(lookup) - 3]),
                        (
                            "mark",
                            [0, 1, qr_position, len(lookup) - 2, len(lookup) - 1],
                        ),
                    )
                ],
            ),
            LookupList=record(ot.LookupList, Lookup=lookup),
        )
        font["GPOS"] = gpos
