"""Shared, column-major RGB framebuffer implemented by OpenType tables.

The CPU expands a region on first access. Both fonts use the same pixel
indices, address decoding and positioning. Only the color tables differ.
"""

from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.machine.native import NativeMachine
    from src.machine.native.core import GlyphField, GlyphInput

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib.tables._g_l_y_f import Glyph

from src.display.bitmap import ColorGlyphs, codepoints, editor
from src.display.bitmap.axis import Axis
from src.display.bitmap.dma import BitmapDMA
from src.display.blitter import transfers
from src.display.browser import Browser
from src.display.games import Games
from src.display.llm import LanguageModel
from src.display.ocr import DigitReader
from src.display.qr import QRDisplay
from src.display.quantum import QuantumDisplay
from src.display.terminal import Terminal
from src.display.video import Player
from src.font import color
from src.font.outlines import component_name
from src.machine.compiler import Compiler

SIDE = 256
TILE = 16
PITCH = 50
MARGIN = 1200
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
    def __init__(self, cpu: NativeMachine) -> None:
        self.cpu = cpu
        self.terminal = Terminal(cpu)
        self.llm = LanguageModel(cpu)
        self.mem = cpu.field("pixel", range(COLORS))
        self.block = cpu.field("scan", range(SIDE // TILE))
        self.group = cpu.g("vgroup")
        self.column = cpu.g("vcolumn")
        self.end = cpu.g("vend")
        self.advance = cpu.g("vstep", width=PITCH, internal=False)
        self.axis = Axis(cpu)
        self.dma = BitmapDMA(cpu, self.axis.level)
        self.ocr = DigitReader(cpu, self.dma)
        self.qr = QRDisplay(cpu)
        self.browser = Browser(cpu)
        self.quantum = QuantumDisplay(cpu)
        self.games = Games(cpu)
        self.player = Player(cpu)
        # Blitting finishes before the fill pass. Neither operation keeps
        # temporary bytes across service boundaries.
        self.scratch = (cpu.field("vskip", self.mem), cpu.field("vbound", range(SIDE)))
        # Blit snapshots are consumed during service, before QR scanout.
        # The first two lanes can then hold QR data and parity work bytes.
        self.transfer = cpu.shared_scratch_lanes()
        # After GSUB the transfer lanes are free. Use distinct IDs for
        # unshaped COLR layers and the plain palette components below.
        self.layer_ids = iter(cpu.vis(*self.transfer))
        self.colors: list[color.Fill] = [*map(rgb, self.mem), *self.games.colors]
        self.outlines = {}
        self.terminal.install_outlines(self.outlines)
        self.glyphs = ColorGlyphs(cpu, self.dma.colored)
        self.editor = editor.instructions(cpu) | self.axis.instructions()
        self.base = cpu.g("vbase")
        self.off, self.margin = cpu.g("voff"), cpu.g("vmargin")
        self.tail = cpu.g("video.tail", width=0, internal=False)
        self.tail_32 = cpu.g("video.tail.32", width=0, internal=False)
        self.tail_48 = cpu.g("video.tail.48", width=0, internal=False)
        self.screen = [
            self.off,
            self.margin,
            self.qr.start,
            self.browser.start,
            self.quantum.start,
            self.glyphs.start,
            *self.games.starts,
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

        def column(name: str, values: Sequence[int], solid: bool = False) -> str:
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
            self.screens[flag] = [self.margin] + [group] * (SIDE // TILE) + [self.tail]
        self.screens[self.base] = self.screens[self.clear[0]]
        self.screens[self.test] = (
            [self.margin]
            + [
                column(f"chart{x}", [self.sample(x, y) for y in self.block])
                for x in range(SIDE // TILE)
            ]
            + [self.tail]
        )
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
        video_ops = [v for n, v in self.cpu.IM.items() if chr(n) not in "JTneQgbqh!E"]
        # Only the shell's two browser calls bypass pixel allocation. The
        # same sub-opcodes in writable programs retain their device behavior.
        web = {self.browser.request_pc, self.browser.file_pc}
        callers = [pc for pc in self.cpu.pc_all if pc not in web]
        inactive = [v for v in self.screen if v != self.margin]
        power_on = self.cpu.multi(
            {self.off: [self.base], **{v: [self.base, self.reset] for v in inactive[1:]}}, tag=None
        )
        self.cpu.a.add(
            [self.cpu.a.rule(inactive, power_on, back=[video_ops, callers, service])],
            self.cpu.vis(service, self.cpu.pc_all, self.cpu.IM, inactive),
        )
        self.cpu.multi(self.screens)
        self.cpu.multi(self.groups)

    def request(self) -> int:
        """Dispatch terminal and graphics instructions, suspending for buffer growth."""
        # Non-consuming poll of the terminal input FIFO.
        ready = self.cpu.action(
            [
                self.cpu.chain(
                    [self.cpu.pc_all, self.cpu.vals(self.cpu.F)],
                    [(1, self.cpu.put("f", 1))],
                    ahead=[self.cpu.vals(self.cpu.inp)],
                ),
                self.cpu.chain(
                    [self.cpu.pc_all, self.cpu.vals(self.cpu.F)], [(1, self.cpu.put("f", 0))]
                ),
            ],
            [self.cpu.F, self.cpu.inp],
        )

        def coordinate(target: str) -> int:
            upper = self.cpu.word[1:]
            steps = [self.cpu.copy("a", target)]
            if target == "xlo":
                steps.append(self.cpu.setreg("xhi", 0))
            return self.cpu.action(
                [
                    self.cpu.apply(self.cpu.pc_all, steps, [self.cpu.reg[k][0] for k in upper]),
                    self.cpu.apply(
                        self.cpu.pc_all, [self.cpu.const(self.cpu.pc_all, self.cpu.fault)]
                    ),
                ],
                [self.cpu.reg[k] for k in upper],
            )

        return self.cpu.action(
            [
                *[
                    self.cpu.apply(self.cpu.pc_all, [coordinate(k)], [self.cpu.IM[ord(op)]])
                    for op, k in zip("ABCD", self.cpu.aux, strict=True)
                ],
                self.cpu.apply(self.cpu.pc_all, [coordinate("xlo")], [self.cpu.IM[ord("X")]]),
                self.cpu.apply(self.cpu.pc_all, [coordinate("t")], [self.cpu.IM[ord("Y")]]),
                self.cpu.apply(self.cpu.pc_all, [self.dma.valid()], [self.cpu.IM[ord("H")]]),
                self.cpu.apply(self.cpu.pc_all, self.dma.print_bitmap, [self.cpu.IM[ord("T")]]),
                self.cpu.apply(self.cpu.pc_all, self.dma.load, [self.cpu.IM[ord("S")]]),
                self.cpu.apply(self.cpu.pc_all, self.dma.store, [self.cpu.IM[ord("v")]]),
                self.cpu.apply(self.cpu.pc_all, [ready], [self.cpu.IM[ord("?")]]),
                self.cpu.apply(
                    self.cpu.rom_pc[self.cpu.shell.labels["chrome_probe"]],
                    self.browser.probe(self.cpu),
                    [self.cpu.IM[ord("t")]],
                ),
                self.cpu.apply(
                    self.cpu.rom_pc[self.cpu.shell.labels["llm_request"]],
                    self.llm.begin(),
                    [self.cpu.IM[ord("M")]],
                ),
                # All other callers of \O retain the Unicode ord operation.
                self.cpu.apply(
                    self.cpu.rom_pc[self.cpu.shell.labels["ocr_request"]],
                    self.ocr.begin(),
                    [self.cpu.IM[ord("O")]],
                ),
                *[
                    self.cpu.apply(self.cpu.pc_all, ops, [self.cpu.IM[ord(op)]])
                    for op, ops in codepoints.instructions(self.cpu, self.dma).items()
                ],
                *[
                    self.cpu.apply(self.cpu.pc_all, ops, [self.cpu.IM[ord(op)]])
                    for op, ops in self.editor.items()
                    if op not in "ne"
                ],
                self.cpu.apply(self.cpu.pc_all, [self.cpu.sub(self.wait)]),
            ],
            [self.cpu.IM],
        )

    def service(self) -> None:
        """Retire one pending transfer per process between scheduler passes.

        An I/O wait PC encodes the calling address. Only the operand and
        affected lanes of a waiting background task need to be unparked.
        """
        parked = self.cpu.vals(self.park)
        lanes = self.cpu.sequence(
            ["f", "b", "xhi", "xlo", "y", "t", "im", *self.cpu.word, *self.cpu.aux]
        )

        def swap(
            pcs: GlyphInput, src: Mapping[str, GlyphField], dst: Mapping[str, GlyphField]
        ) -> None:
            self.cpu.a.add(
                [
                    self.cpu.chain(
                        [self.cpu.vals(pcs), *[self.cpu.vals(src[k]) for k in lanes]],
                        [(i + 1, self.cpu.move(src[k], dst[k])) for i, k in enumerate(lanes)],
                    )
                ],
                self.cpu.vis(pcs, *[src[k] for k in lanes]),
            )

        service = self.cpu.g("videoService")
        next_ip = self.cpu.sub(
            {v: self.cpu.dyn.get(k + 2, self.cpu.done) for k, v in self.cpu.dyn.items()}
            | self.cpu.next_pc
        )
        instructions, blit_flush = self.instructions()
        web = self.browser.instructions(self)
        dispatch = self.cpu.action(
            [self.cpu.apply(pc, ops, [self.cpu.IM[ord(key)]]) for pc, key, ops in web]
            + [
                self.cpu.apply(self.cpu.pc_all, ops, [self.cpu.IM[ord(key)]])
                for key, ops in instructions.items()
            ]
            + [self.cpu.apply(self.cpu.pc_all, [self.cpu.const(self.cpu.pc_all, self.cpu.fault)])],
            [self.cpu.IM],
        )
        self.cpu.multi({v: [service, k] for k, v in self.wait.items()})
        start = len(self.cpu.a.features["rlig"])
        self.allocate(service)
        self.cpu.a.add(
            [self.cpu.chain([self.cpu.pc_all], [(0, dispatch)], back=[service])],
            self.cpu.vis(service, self.cpu.pc_all),
        )
        # Both streams can outgrow a single context. Only one has a live
        # cursor at a time, so share the second pass across all service ticks.
        self.cpu.a.add(
            [
                self.cpu.apply(
                    self.browser.request_pc, self.browser.finish, [self.browser.request]
                ),
                self.cpu.apply(self.cpu.pc_all, self.qr.finish, [self.qr.cursor]),
            ],
            self.cpu.vis(self.cpu.pc_all, self.qr.cursor, self.browser.request),
        )
        self.browser.flush(self, service)
        blit_flush()
        self.flush()
        end = len(self.cpu.a.features["rlig"])
        remove = self.cpu.multi({service: []}, tag=None)
        finished = self.cpu.vis(self.cpu.pc_all, self.cpu.fault, self.cpu.overflow)
        self.cpu.a.add(
            [self.cpu.chain([service, finished], [(1, next_ip), (0, remove)])],
            self.cpu.vis(service, finished),
        )
        swap(parked, self.cpu.parked, self.cpu.reg)
        self.cpu.multi({self.park[v]: [service, k] for k, v in self.wait.items()})
        self.cpu.a.repeat(start, end, 1)
        # Only the background transfer still has a service marker. Use it
        # to restore the registers before parking the PC, avoiding a second
        # temporary glyph for each possible return address.
        swap(service, self.cpu.reg, self.cpu.parked)
        self.cpu.a.add(
            [
                self.cpu.chain(
                    [service, finished],
                    [(1, next_ip), (1, self.cpu.sub(self.cpu.otherpc)), (0, remove)],
                )
            ],
            self.cpu.vis(service, finished),
        )

    def instructions(self) -> tuple[dict[str, list[int]], Callable[[], None]]:
        chain, vals, vis = self.cpu.chain, self.cpu.vals, self.cpu.vis
        pc, x, y, low = self.cpu.pc_all, self.cpu.X_LO, self.cpu.reg["t"], self.cpu.A
        mem, blocks = vals(self.mem), vals(self.block)
        col = self.cpu.field("vx", range(TILE))
        # The CPU restores its RAM bus before service. Row selection
        # consumes this temporary before the pixel value uses the same bus.
        row = self.cpu.ram_bus
        segment = self.cpu.field("vseg", range(TILE))
        # The two nibbles of X select a group, then a column. The two
        # nibbles of T select a vertical page, then a pixel in that page.
        # Mark filters skip all sibling content on each descent.
        active = self.active
        open_col = self.open_col = self.cpu.multi(self.cols, tag=None)
        self.candidate = self.cpu.field("vstart", self.block)
        opening = vis(blocks, self.candidate)
        open_tile = self.open_tile = self.cpu.table(
            [chain([opening, vals(self.span)], [(1, self.cpu.multi(self.tiles, tag=None))])],
            vis(opening, self.span, mem),
        )
        columns = [self.column, *self.cols]
        descend = self.cpu.table(
            [
                chain(
                    [col[i]] + [columns] * (i + 1),
                    [
                        (0, self.cpu.const(col, self.group)),
                        (1 + i, open_col),
                        (1 + i, self.cpu.const(self.column, active)),
                    ],
                )
                for i in col
            ],
            vis(col, columns),
        )
        groups = [self.group]

        def select_column(register: GlyphField, action: int, offset: int = 0) -> int:
            return self.cpu.action(
                [
                    chain(
                        [pc, register[n]] + [groups] * ((n + offset) // TILE + 1),
                        [
                            (
                                2 + (n + offset) // TILE,
                                self.cpu.const(self.group, col[(n + offset) % TILE]),
                            ),
                            (2 + (n + offset) // TILE, action),
                        ],
                    )
                    for n in range(SIDE - offset)
                ],
                [register, groups],
            )

        def insert(marker: str) -> tuple[int, int]:
            prefix = self.cpu.multi({k: [marker, k] for k in columns}, tag=None)
            return prefix, self.cpu.table(
                [
                    chain(
                        [col[i]] + [columns] * (i + 1),
                        [(0, self.cpu.const(col, self.group)), (1 + i, prefix)],
                    )
                    for i in col
                ],
                vis(col, columns),
            )

        choose_col = select_column(x, descend)
        begin = select_column(x, insert(self.begin)[1])
        stop = select_column(self.cpu.reg["aux1"], insert(self.stop)[1], 1)
        # Mark just the addressed byte so the bus skips all other pixels.
        data = self.cpu.ram_bus
        mark = self.cpu.move(self.mem, data)
        cell = self.cpu.table(
            [chain([segment[i]] + [mem] * (i + 1), [(1 + i, mark)]) for i in segment],
            vis(segment, mem),
        )
        inside = self.cpu.table(
            [
                chain(
                    [row[n]] + [blocks] * (n // TILE + 1),
                    [
                        (0, self.cpu.const(row, self.column)),
                        (1 + n // TILE, open_tile),
                        (1 + n // TILE, self.cpu.const(self.block, segment[n % TILE])),
                        (1 + n // TILE, cell),
                        (1 + n // TILE, self.cpu.const(segment, self.block[n // TILE])),
                    ],
                )
                for n in row
            ],
            vis(row, blocks),
        )
        choose_row = self.cpu.action(
            [
                chain([pc, y[n], active], [(2, self.cpu.const(active, row[n])), (2, inside)])
                for n in row
            ],
            [y, active],
        )
        address = [choose_col, choose_row]
        # Stores truncate the accumulator to one byte. Loads zero-extend it.
        write = [
            self.cpu.action(
                [
                    chain([pc, low[i], vals(data)], [(2, self.cpu.const(data, self.mem[i]))])
                    for i in data
                ],
                [low, data],
            ),
        ]
        read = [
            self.cpu.zero_high(),
            self.cpu.read_byte(data),
            self.cpu.action(
                [chain([pc, vals(data)], [(1, self.cpu.move(data, self.mem))])], [data]
            ),
        ]

        def check(ops: list[int]) -> int:
            return self.cpu.action(
                [
                    self.cpu.apply(pc, address + ops, [self.cpu.X_HI[0]]),
                    self.cpu.apply(pc, [self.cpu.const(pc, self.cpu.fault)]),
                ],
                [self.cpu.X_HI],
            )

        redraw = self.cpu.action(
            [chain([pc, self.margin], [(1, self.cpu.const(self.margin, self.test))])], [self.margin]
        )
        wallpaper = self.cpu.action(
            [chain([pc, self.margin], [(1, self.cpu.const(self.margin, self.reset))])],
            [self.margin],
        )
        # Erase both output devices at the same service boundary. A later
        # VRAM access will power up a fresh, zero-filled framebuffer.
        erase = self.cpu.action(
            [
                chain(
                    [pc, self.cpu.outmark, self.screen],
                    [
                        (1, self.cpu.const(self.cpu.outmark, self.cpu.display)),
                        (2, self.cpu.const(self.screen, self.off)),
                    ],
                )
            ],
            [self.cpu.outmark, self.screen],
        )
        fetch = self.dma.fetch()
        blit, flush = transfers(self, select_column, insert, fetch)

        instructions = {
            "E": Compiler(self.cpu).instructions(),
            "P": [check(write)],
            "R": [check(read)],
            "G": [redraw],
            "J": [erase],
            "Q": self.qr.capture(self),
            "g": self.quantum.capture(self),
            "h": self.player.instructions(self),
            **self.games.instructions(self),
            "W": [self.glyphs.capture(self, [fetch, self.dma.transpose(), wallpaper])],
            "n": self.editor["n"],
            "e": self.editor["e"],
            "F": self.rectangle(begin, stop),
            **blit,
        }
        # Automatic editing previews show the selected master. Explicit
        # SHOW commands and inline text use the current axis value.
        fresh, mode = self.glyphs.fresh, self.cpu.reg["colored"]
        select = self.cpu.action(
            [
                self.cpu.chain(
                    [pc, mode[n], fresh[ord("!")], fresh[ord("V")], self.cpu.vals(fresh)],
                    [(4, self.cpu.setv(fresh, ord(value)))],
                )
                for n, value in ((2, "0"), (3, "G"))
            ],
            [fresh, mode],
        )
        instructions["Z"] = [*instructions["W"], select]
        return instructions, flush

    def rectangle(self, begin: int, stop: int) -> list[int]:
        """Select an inclusive X interval. A full repaint never expands the old image."""
        pc, x, y, right, bottom = (
            self.cpu.pc_all,
            self.cpu.X_LO,
            *(self.cpu.reg[k] for k in self.cpu.aux[:3]),
        )
        fault = self.cpu.const(pc, self.cpu.fault)

        def ordered(lo: GlyphField, hi: GlyphField) -> int:
            # The most significant bit where the coordinates differ
            # decides their order. Equal endpoints need no substitution.
            rules = []
            for shift in reversed(range(8)):
                mask = 1 << shift
                for bit in (0, mask):
                    left = [v for n, v in lo.items() if n & mask == bit]
                    right = [v for n, v in hi.items() if n & mask != bit]
                    rules.append(self.cpu.apply(pc, [fault] if bit else [], [left, right]))
            return self.cpu.action(rules, [lo, hi])

        clear = self.cpu.action(
            [
                self.cpu.chain(
                    [pc, self.cpu.A[i], self.margin], [(2, self.cpu.const(self.margin, flag))]
                )
                for i, flag in self.clear.items()
            ],
            [self.cpu.A, self.margin],
        )
        return [
            self.cpu.action(
                [
                    self.cpu.apply(pc, [fault], [self.cpu.vals(self.cpu.X_HI)[1:]]),
                    self.cpu.apply(
                        pc, [clear], [self.cpu.X_HI[0], x[0], y[0], right[255], bottom[255]]
                    ),
                    self.cpu.apply(pc, [ordered(x, right), ordered(y, bottom), stop, begin]),
                ],
                [self.cpu.X_HI, x, y, right, bottom],
            )
        ]

    def paint(self) -> None:
        """Broadcast the rectangle across columns, then paint the selected bars."""
        vals, vis, chain = self.cpu.vals, self.cpu.vis, self.cpu.chain
        columns = [self.column, *self.cols]
        # Preserve the source of each cold column at both ends of the
        # selected interval. Open columns already have addressable pages.
        cold = {k: self.cpu.g("fill_" + k) for k in self.cols}
        top, bottom = self.cpu.g("fillTop"), self.cpu.g("fillBottom")
        activate = self.cpu.multi(
            {k: [v, top, bottom, v] for k, v in cold.items()} | {self.column: [self.active]},
            tag=None,
        )
        self.cpu.a.add(
            [chain([columns], [(0, activate)], back=[vis(self.active, self.begin, cold)])],
            vis(columns, self.active, self.begin, self.stop, cold),
        )
        self.cpu.multi({self.stop: [], self.begin: []})

        def broadcast(target: str, source: GlyphField, result: GlyphField) -> None:
            # Each updated cell carries the byte to the next one. Unrelated
            # cells are invisible, so no scan back to the CPU is needed.
            self.cpu.a.add(
                [
                    chain(
                        [target],
                        [(0, self.cpu.const(target, result[i]))],
                        back=[[source[i], result[i]]],
                    )
                    for i in result
                ],
                vis(target, source, result),
            )

        candidate = self.candidate
        selected = self.cpu.field("vpaint", self.block)
        ignored, bounds = self.scratch
        pixels = vis(self.mem, ignored)
        headers = vis(self.block, candidate)
        skip = self.cpu.move(self.mem, ignored)
        middle = self.cpu.g("vmiddle")
        edge = self.cpu.field("vedge", self.block)
        expand = self.cpu.multi(self.tiles, tag=None)
        for start, reg, before, after in (
            (True, "aux0", self.active, middle),
            (False, "aux2", middle, self.column),
        ):
            broadcast(before, self.cpu.reg[reg], bounds)
            rules = []
            mark = (
                self.cpu.move(self.block, candidate)
                if start
                else self.cpu.move(candidate, selected)
            )
            src, dst = (self.block, candidate) if start else (candidate, selected)
            for n, glyph in bounds.items():
                j, i = divmod(n, TILE)
                interval = range(j, len(self.block)) if start else range(j + 1)
                cut = i != (0 if start else TILE - 1)
                actions = [
                    (k + 1, self.cpu.move(src, edge) if cut and k == j else mark) for k in interval
                ]
                rules.append(chain([glyph] + [headers] * len(self.block), actions))
            self.cpu.a.add(rules, vis(bounds, headers))

            # Expand boundary bars in stream order, never in a caller that
            # has to rewind to a preceding page marker afterwards.
            self.cpu.a.add(
                [self.cpu.a.rule(vals(self.span), expand, back=[vals(edge)])],
                vis(edge, self.span, pixels),
            )
            trim = []
            for i in range(TILE):
                omit = range(i) if start else range(i + 1, TILE)
                if omit:
                    protect = self.cpu.table(
                        [
                            chain(
                                [vals(edge)] + [pixels] * TILE,
                                [(0, self.cpu.move(edge, dst))] + [(k + 1, skip) for k in omit],
                            )
                        ],
                        vis(edge, pixels),
                    )
                    trim.append(chain([vals(edge)], [(0, protect)], back=[vals(bounds)[i::TILE]]))
            self.cpu.a.add(trim, vis(bounds, edge))
            self.cpu.sub(dict.fromkeys(vals(bounds), after), tag="rlig")

        self.cpu.sub({v: self.block[j] for j, v in candidate.items()}, tag="rlig")
        bar, point = self.cpu.g("vbarInk"), self.cpu.g("vdotInk")
        restore = self.cpu.move(selected, self.block)
        target = self.cpu.const(self.mem, point)
        self.cpu.a.add(
            [
                chain(
                    [vals(selected), vals(self.span)],
                    [(0, restore), (1, self.cpu.const(self.span, bar))],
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

        upper, lower = (
            self.cpu.field("fillUpper", self.block),
            self.cpu.field("fillLower", self.block),
        )
        head, tail = (
            self.cpu.field("fillHead", range(TILE)),
            self.cpu.field("fillTail", range(TILE)),
        )
        prefix, suffix = (
            self.cpu.field("fillPrefix", self.block),
            self.cpu.field("fillSuffix", self.block),
        )

        broadcast(top, self.cpu.reg["aux0"], bounds)
        self.cpu.multi(
            {g: [prefix[n // TILE], head[n % TILE], upper[n // TILE]] for n, g in bounds.items()}
        )
        broadcast(bottom, self.cpu.reg["aux2"], bounds)
        self.cpu.multi(
            {g: [lower[n // TILE], tail[n % TILE], suffix[n // TILE]] for n, g in bounds.items()}
        )

        # The high nibbles select a template. Split the interior into runs
        # of at most four bars, so there are only 32 distinct run shapes.
        # Both boundary broadcasts have consumed bounds before pairs appear.
        pairs = bounds
        remove = self.cpu.multi({k: [] for k in upper.values()}, tag=None)
        combine = []
        for n in upper:
            pack = self.cpu.move(lower, pairs, lambda i, n=n: n * TILE + i)
            combine.append(chain([upper[n], vals(lower)], [(1, pack), (0, remove)]))
        self.cpu.a.add(combine, vis(upper, lower))
        first, last, same = self.cpu.g("fillFirst"), self.cpu.g("fillLast"), self.cpu.g("fillSame")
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
                        chunks[pages] = self.cpu.g(f"fillBars{pages[0]}_{pages[-1]}")
                    interior.append(chunks[pages])
            layouts[glyph] = [first, *interior, self.block[hi], last]
        self.cpu.multi(layouts)

        # The low nibbles trim just the first and last bars. A rectangle
        # contained in one bar has both cuts on the same run.
        runs = self.cpu.field("fillRun", range(1, TILE + 1))
        cuts = [
            self.cpu.a.rule(first, self.cpu.const(first, runs[TILE - i]), back=[head[i]])
            for i in head
        ]
        cuts += [
            self.cpu.a.rule(last, self.cpu.const(last, runs[i + 1]), ahead=[tail[i]]) for i in tail
        ]
        cuts += [
            self.cpu.a.rule(
                same, self.cpu.const(same, runs[j - i + 1]), back=[head[i]], ahead=[tail[j]]
            )
            for i in head
            for j in range(i, TILE)
        ]
        self.cpu.a.add(cuts, vis(head, tail, first, last, same))

        # One color transfer per run. Expand it at the destination cursor.
        # The layout expansion has consumed all boundary pairs.
        seed, ink = self.cpu.g("fillSeed"), pairs
        markers = vis(runs, chunks.values())
        self.cpu.multi({r: [r, seed] for r in markers})
        broadcast(seed, self.cpu.A, ink)
        launch = []
        for count, marker in runs.items():
            emit = {
                v: [self.span[i]] if count == TILE else [self.mem[i]] * count
                for i, v in ink.items()
            }
            launch.append(self.cpu.a.rule(vals(ink), self.cpu.multi(emit, tag=None), back=[marker]))
        for pages, marker in chunks.items():
            emit = {
                v: [q for k in pages for q in (self.block[k], self.span[i])] for i, v in ink.items()
            }
            launch.append(self.cpu.a.rule(vals(ink), self.cpu.multi(emit, tag=None), back=[marker]))
        self.cpu.a.add(launch, vis(markers, ink))
        self.cpu.multi({k: [] for k in markers})

        for marker, field in ((bar, self.span), (point, self.mem)):
            # The preceding launch consumed the ink; each broadcast below
            # also consumes it before the next one starts.
            broadcast(marker, self.cpu.A, ink)
            self.cpu.sub({v: field[i] for i, v in ink.items()}, tag="rlig")
        self.cpu.sub({v: self.mem[i] for i, v in ignored.items()}, tag="rlig")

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
            heads = {cold[g]: [*col[:k], front[col[k]]] for g, col in self.cols.items()}
            tails = {cold[g]: [back[col[k]], *col[k + 1 :]] for g, col in self.cols.items()}
            pieces.append(
                self.cpu.a.rule(vals(cold), self.cpu.multi(heads, tag=None), ahead=[prefix[j]])
            )
            pieces.append(
                self.cpu.a.rule(vals(cold), self.cpu.multi(tails, tag=None), back=[suffix[j]])
            )
        self.cpu.a.add(pieces, vis(cold, prefix, suffix))
        self.cpu.multi({k: [] for k in vis(prefix, suffix)})
        crop = []
        for n in range(TILE):
            emit = self.cpu.multi(
                {v: [self.mem[i]] * n for field in (before, after) for i, v in field.items()},
                tag=None,
            )
            crop.append(self.cpu.a.rule(vals(before), emit, ahead=[head[n]]))
            crop.append(self.cpu.a.rule(vals(after), emit, back=[tail[TILE - n - 1]]))
        self.cpu.a.add(crop, vis(before, after, head, tail))
        self.cpu.multi({k: [] for k in vis(head, tail)})

    def storage(self) -> list[str]:
        """All VRAM glyphs, from unopened groups down to individual pixels."""
        return self.cpu.vis(
            self.qr.start,
            self.browser.storage,
            self.quantum.storage,
            self.games.storage,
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
            self.tail,
        )

    def flush(self) -> None:
        """Finish bulk updates before the other process can touch VRAM."""
        # Exit diagnostics live in the other process's PC until render.
        # A clear acknowledges those errors without touching a live PC.
        errors = (self.cpu.fault, self.cpu.timeout, self.cpu.overflow)
        dismiss = dict.fromkeys(errors, self.cpu.done) | {
            self.cpu.otherpc[v]: self.cpu.inactive for v in errors
        }
        self.cpu.a.add(
            [self.cpu.a.rule(dismiss.keys(), self.cpu.sub(dismiss), ahead=[self.cpu.display])],
            self.cpu.vis(dismiss.keys(), self.cpu.display, self.cpu.outmark),
        )

        # Each deletion exposes the next cell to the same reset marker.
        # Rebuild the terminal from its boot layout, since one inline glyph
        # may occupy 16 or 29 physical cells but only one logical character.
        reset = self.cpu.vis(self.reset, self.test, self.clear, self.off, self.cpu.display)
        old = self.cpu.vis(
            self.storage(),
            self.cpu.terminal_output(self.dma),
            self.cpu.record_start,
            self.cpu.blank,
            self.cpu.more_output,
            self.cpu.limit,
        )
        drop = self.cpu.multi({g: [] for g in old}, tag=None)
        self.cpu.a.add([self.cpu.a.rule(old, drop, back=[reset])], self.cpu.vis(old, reset))
        self.cpu.multi(
            {
                self.reset: [],
                self.cpu.display: self.cpu.fresh_terminal(),
                **self.screens,
                self.browser.end: [],
                **self.glyphs.publish(),
            }
        )
        columns = self.cpu.vals(self.dma.columns)
        first = {k: [self.dma.scratch, self.margin, *v] for k, v in self.wall.items()}
        last = {k: [*v, self.tail] for k, v in self.wall.items()}
        self.cpu.a.add(
            [
                self.cpu.chain(
                    [columns] * 8,
                    [
                        (7, self.cpu.multi(last, tag=None)),
                        (0, self.cpu.multi(first, tag=None)),
                    ],
                ),
            ],
            columns,
        )
        self.cpu.multi(self.wall)
        self.cpu.multi(self.groups)
        self.paint()

    def scanout(self) -> None:
        """Give every column one pitch of advance, including untouched columns."""
        self.qr.scanout(self)
        self.quantum.scanout(self)
        self.games.scanout(self)
        self.player.scanout(self)
        self.browser.scanout(self)
        space = self.space = self.cpu.g("videoMargin", width=MARGIN, internal=False)
        self.cpu.sub({self.end: self.advance, **self.whole, self.margin: space}, tag="rlig")
        self.terminal.finalize((self.tail, self.tail_32, self.tail_48))

    def outline(self, name: str) -> Glyph:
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

    def setup_palette_layers(
        self, glyphs: dict[str, Glyph], metrics: dict[str, tuple[int, int]]
    ) -> None:
        """Give palette-sensitive ink a plain outline for COLR v0 painting."""
        # Firefox on macOS falls back to the first palette when a layer is
        # itself a COLR base. After GSUB, transfer IDs are free to reference
        # the original outlines, including their gvar deltas, as components.
        self.palette_layers: dict[str, list[tuple[str, int]]] = {}

        def component(name: str) -> str:
            if not glyphs[name].numberOfContours:
                return component_name(" ")
            layer = next(self.layer_ids)
            assert glyphs[layer].numberOfContours == 0 and metrics[layer] == (0, 0)
            pen = TTGlyphPen(glyphs)
            pen.addComponent(name, (1, 0, 0, 1, 0, 0))
            glyphs[layer] = pen.glyph()
            metrics[layer] = (0, metrics[name][1])
            return layer

        for name, parts in self.layers.items():
            if len(parts) == 1:
                source, role = parts[0]
                if isinstance(role, color.Color) or isinstance(self.colors[role], color.ThemeColor):
                    self.palette_layers[name] = [(component(source), role)]
        # Regular terminal letters already have a plain Geist Mono component.
        roles = self.cpu.input_colors | {
            "prompt": color.Color.SEPARATOR,
            **{g: self.cpu.output_colors[g] for line in self.cpu.messages.values() for g in line},
        }
        for source, ink in self.terminal.inks.items():
            if source in roles:
                role = roles[source]
                char = self.cpu.a.glyphs[source][0]
                plain = (
                    component(ink)
                    if role == color.Color.COMMAND or len(char) != 1
                    else component_name(char)
                )
                self.palette_layers[ink] = [(plain, role)]
        for cursor in (self.terminal.cursor, self.terminal.cursor_after):
            self.palette_layers[cursor] = [(component(cursor), color.Color.CURSOR)]
        for semi in (self.terminal.semi, self.terminal.semi_empty):
            self.palette_layers[semi] = [(component_name(";"), color.Color.SEPARATOR)]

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
            extra_layers=self.layers | self.glyphs.layers | self.palette_layers,
        )
