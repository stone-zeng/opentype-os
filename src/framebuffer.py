"""Shared, column-major RGB framebuffer implemented by OpenType tables.

The CPU expands a region on first access. Both fonts use the same pixel
indices, address decoding and positioning. Only the color tables differ.
"""

from types import ModuleType
from typing import Any

from fontTools.fontBuilder import FontBuilder
from fontTools.otlLib.builder import buildLookup, buildMultipleSubstSubtable, buildValue
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import newTable

from . import color
from .ot import ot, record

SIDE = 256
TILE = 16
PITCH = 50
COLORS = 1 << 14


def channels(index: int) -> tuple[int, int, int]:
    """Unpack a 14-bit RGB554 value before quantizing it for either font."""
    return index >> 9, (index >> 4) & 31, index & 15


def rgb(index: int) -> color.RGBA:
    r, g, b = channels(index)
    return r / 31, g / 31, b / 15, 1.0


def foreground(index: int) -> bool:
    """Render the brighter half of the luma range in the text foreground."""
    r, g, b = channels(index)
    return (299 * r + 587 * g) * 15 + 114 * b * 31 >= 500 * 31 * 15


class Framebuffer:
    def __init__(self, cpu: ModuleType) -> None:
        self.cpu = cpu
        self.mem = cpu.field("pixel", range(COLORS))
        self.block = cpu.field("scan", range(SIDE // TILE))
        self.group = cpu.g("vgroup")
        self.column = cpu.g("vcolumn")
        self.end = cpu.g("vend")
        self.advance = cpu.g("vstep", width=PITCH, internal=False)
        self.base = cpu.g("vbase")
        self.cold = cpu.g("vcold")
        self.empty = cpu.field("emptyBlock", self.block)
        pcs = cpu.vals(cpu.dyn) + tuple(cpu.group("\\"))
        self.wait = {p: cpu.g("vio_" + p) for p in pcs}
        self.park = {v: cpu.g("vioB_" + p) for p, v in self.wait.items()}
        self.cols = {self.cold: [self.column, *self.empty.values(), self.end]}
        self.tiles = {v: [self.block[k]] + [self.mem[0]] * TILE for k, v in self.empty.items()}
        self.dot = cpu.g("vrect", internal=False)
        self.off, self.test = cpu.g("voff"), cpu.g("vtest")
        self.rects = {self.dot: (0, PITCH)}
        self.layers = {v: [(self.dot, k)] for k, v in self.mem.items()}
        self.pattern = []
        # Each 2 x 2 square in the initial chart has a distinct RGB554 value.
        for i in range(0, SIDE, 2):
            self.rects[cpu.g(f"pair{i}", internal=False)] = (self.top(i + 2), self.top(i))
        for j, v in self.empty.items():
            self.rects[cpu.g(f"strip{j}", internal=False)] = (
                self.top((j + 1) * TILE),
                self.top(j * TILE),
            )
            self.layers[v] = [(f"strip{j}", 0)]
        self.whole = {self.cold: cpu.g("blackColumn", width=PITCH, internal=False)}
        self.rects[cpu.g("blackFill", internal=False)] = (self.top(SIDE), self.top(0))
        self.layers[self.whole[self.cold]] = [("blackFill", 0)]
        self.chart = []
        for x in range(SIDE // 2):
            cold = cpu.g(f"testCol{x}")
            self.chart.extend((cold, cold))
            self.whole[cold] = cpu.g(f"chart{x}", width=PITCH, internal=False)
            self.layers[self.whole[cold]] = []
            self.cols[cold] = [self.column]
            for j in self.block:
                page = cpu.g(f"testPage{x}_{j}")
                self.cols[cold].append(page)
                self.pattern.append(page)
                colors = [self.sample(x, j * TILE // 2 + i) for i in range(TILE // 2)]
                self.layers[page] = [(f"pair{j * TILE + i * 2}", n) for i, n in enumerate(colors)]
                self.layers[self.whole[cold]].extend(self.layers[page])
                self.tiles[page] = [self.block[j]] + [self.mem[n] for n in colors for _ in range(2)]
            self.cols[cold].append(self.end)
        self.margin = cpu.g("vmargin")
        self.groups = {}

        def columns(items, prefix):
            result = [self.margin]
            for i in range(0, len(items), TILE):
                group = cpu.g(f"{prefix}{i}")
                result.append(group)
                self.groups[group] = [self.group, *items[i : i + TILE]]
            return result

        self.screens = {
            self.base: columns([self.cold] * SIDE, "monoBlock"),
            self.test: columns(self.chart, "chartBlock"),
        }

    def top(self, y: int) -> int:
        return 350 + (SIDE // 2 - y) * PITCH

    def sample(self, x: int, y: int) -> int:
        return ((x & 31) << 9) | ((y & 31) << 4) | ((y >> 5) << 2) | (x >> 5)

    def allocate(self) -> None:
        """Power up on first access, leaving plain terminal output unchanged."""
        c = self.cpu
        wait = c.vis(self.wait, self.park)
        c.a.add(
            [c.a.rule(self.off, c.const(self.off, self.base), back=[wait])], c.vis(wait, self.off)
        )
        c.multi(self.screens)

    def request(self) -> int:
        """Set a coordinate, select the initial chart, or suspend at a memory op."""
        c = self.cpu
        test = c.action(
            [c.chain([c.pc_all, self.off], [(1, c.const(self.off, self.test))])], [self.off]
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
                c.apply(c.pc_all, [test], [c.IM[ord("G")]]),
                c.apply(c.pc_all, [coordinate("x")], [c.IM[ord("X")]]),
                c.apply(c.pc_all, [coordinate("t")], [c.IM[ord("Y")]]),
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
        self.allocate()
        wait, parked = c.vals(self.wait), c.vals(self.park)
        lanes = c.sequence(["x", "t", "im", *c.word])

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

        resume = c.sub({v: k for k, v in self.wait.items()})
        next_ip = c.sub({v: c.dyn.get(k + 2, c.done) for k, v in c.dyn.items()} | c.next_pc)
        instructions = self.instructions()
        dispatch = c.action(
            [c.apply(c.pc_all, ops, [c.IM[ord(key)]]) for key, ops in instructions.items()]
            + [c.apply(c.pc_all, [c.const(c.pc_all, c.fault)])],
            [c.IM],
        )
        c.a.add([c.apply(wait, [resume, dispatch, next_ip])])
        swap(parked, c.parked, c.reg)
        unpark = c.sub({self.park[v]: k for k, v in self.wait.items()})
        parked_after = {
            p: c.g("vioDone_" + p)
            for p in [*c.dyn.values(), c.fault, c.done, *(c.next_pc[k] for k in c.group("\\"))]
        }
        c.a.add([c.apply(parked, [unpark, dispatch, next_ip, c.sub(parked_after)])])
        swap(c.vals(parked_after), c.reg, c.parked)
        c.sub({v: c.otherpc[k] for k, v in parked_after.items()}, tag="rlig")

    def instructions(self) -> dict[str, list[int]]:
        c = self.cpu
        chain, vals, vis = c.chain, c.vals, c.vis
        pc, x, y, low, high = c.pc_all, c.X, c.reg["t"], c.A, c.reg["z"]
        mem, blocks = vals(self.mem), vis(self.block, self.empty, self.pattern)
        col = c.field("vx", range(TILE))
        row = c.field("vy", range(SIDE))
        segment = c.field("vseg", range(TILE))
        # The two nibbles of X select a group, then a column. The two
        # nibbles of T select a vertical page, then a pixel in that page.
        # Mark filters skip all sibling content on each descent.
        active = c.g("vactive")
        open_col = c.multi(self.cols, tag=None)
        pages = list(self.tiles.items())
        open_tile = [
            c.multi(dict(pages[i : i + 1024]), tag=None) for i in range(0, len(pages), 1024)
        ]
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
        groups = [self.group, *self.groups]
        open_group = c.multi(self.groups, tag=None)
        choose_col = c.action(
            [
                chain(
                    [pc, x[n]] + [groups] * (n // TILE + 1),
                    [
                        (2 + n // TILE, open_group),
                        (2 + n // TILE, c.const(self.group, col[n % TILE])),
                        (2 + n // TILE, descend),
                    ],
                )
                for n in range(SIDE)
            ],
            [x, groups],
        )
        # Only the addressed pixel splits into bytes while it is on the
        # bus. This costs 320 shared glyphs instead of 16,384 selected
        # copies. Each MultipleSubst chunk has its own 16-bit offsets.
        data = c.field("vdata", range(256))
        page = c.field("vhigh", range(COLORS // 256))
        mark = c.a.add(
            [
                buildMultipleSubstSubtable(
                    {self.mem[n]: [data[n & 255], page[n >> 8]] for n in range(start, start + 4096)}
                )
                for start in range(0, COLORS, 4096)
            ],
            tag=None,
        )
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
                        *((1 + n // TILE, k) for k in open_tile),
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
        # Both transfers end by replacing the low byte with the final
        # pixel and consuming the high byte. Keep the page intact on reads.
        consume = c.multi({v: [] for v in page.values()}, tag=None)
        combine = [c.move(data, self.mem, lambda lo, i=i: lo + 256 * i) for i in page]
        write = [
            c.action(
                [chain([pc, low[i], vals(data)], [(2, c.setv(data, i))]) for i in data],
                [low, data],
            ),
            c.action(
                [
                    chain(
                        [pc, vals(high)[i :: len(page)], vals(data), vals(page)],
                        [(2, combine[i]), (3, consume)],
                    )
                    for i in page
                ],
                [high, data, page],
            ),
        ]
        read = [
            c.zero_high(),
            c.read_byte(data),
            c.action(
                [
                    chain(
                        [pc, vals(high), vals(data), page[i]],
                        [(1, c.put("z", i)), (2, combine[i]), (3, consume)],
                    )
                    for i in page
                ],
                [high, data, page],
            ),
        ]

        def check(ops):
            return c.action(
                [
                    c.apply(pc, address + ops, [vals(x)[:SIDE]]),
                    c.apply(pc, [c.const(pc, c.fault)]),
                ],
                [x],
            )

        return {"P": [check(write)], "R": [check(read)]}

    def scanout(self) -> None:
        """Give every column one pitch of advance, including untouched columns."""
        self.cpu.multi(self.groups)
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
        color.install(
            builder,
            self.cpu.input_colors | self.cpu.output_colors,
            extra_colors=[rgb(i) for i in self.mem],
            extra_layers=self.layers,
        )

    def position(self, font) -> None:
        # Only expanded pages need GPOS. Express y as four base-4 digits
        # so just 13 SinglePos lookups cover the entire pixel repertoire.
        # Repeating a 16k-glyph coverage 256 times fails HB validation.
        lookup = []
        pixel = record(ot.Coverage, glyphs=list(self.mem.values()))
        rules = []
        shifts = {}
        for j in self.block:
            records = []
            for i in range(TILE):
                y = j * TILE + i
                for scale in (1, 4, 16, 64):
                    delta = -PITCH * (y // scale % 4) * scale
                    if scale == 1:
                        delta += self.top(1)
                    if delta == 0:
                        continue
                    if delta not in shifts:
                        adjustment = buildValue({"YPlacement": delta})
                        sub = record(
                            ot.SinglePos, Format=1, Coverage=pixel, ValueFormat=2, Value=adjustment
                        )
                        lookup.append(buildLookup([sub], table="GPOS"))
                        shifts[delta] = len(lookup)
                    records.append(
                        record(
                            ot.PosLookupRecord, SequenceIndex=i + 1, LookupListIndex=shifts[delta]
                        )
                    )
            rule = record(ot.PosClassRule, Class=[0] * TILE, PosLookupRecord=records)
            rules.append(record(ot.PosClassSet, PosClassRule=[rule]))
        context = record(
            ot.ContextPos,
            Format=2,
            Coverage=record(ot.Coverage, glyphs=list(self.block.values())),
            ClassDef=record(ot.ClassDef, classDefs={k: i + 1 for i, k in self.block.items()}),
            PosClassSet=[None, *rules],
        )
        lookup.insert(0, buildLookup([context], table="GPOS"))
        gpos: Any = newTable("GPOS")
        lang = record(ot.LangSys, LookupOrder=None, ReqFeatureIndex=65535, FeatureIndex=[0])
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
                        FeatureTag="mark",
                        Feature=record(ot.Feature, FeatureParams=None, LookupListIndex=[0]),
                    )
                ],
            ),
            LookupList=record(ot.LookupList, Lookup=lookup),
        )
        font["GPOS"] = gpos
