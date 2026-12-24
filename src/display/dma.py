"""GSUB transfers of 8 × 8 bitmaps between disk, RAM and display."""

from string import hexdigits
from types import ModuleType

from . import paint_codec, paint_dma


class BitmapDMA:
    def __init__(self, cpu: ModuleType, level: dict[int, str]) -> None:
        self.cpu = cpu
        self.hex = cpu.field("dmaHex", map(ord, hexdigits))
        self.printed = cpu.field("printBitmap", self.hex)
        self.colored = cpu.field("paint.print", map(ord, "!" + paint_codec.ALPHABET))
        self.bits = cpu.field("dmaBit", range(2))
        self.columns = cpu.field("dmaColumn", range(256))
        self.scratch = cpu.g("dmaScratch")
        # The first six lanes hold palette digits. The rest also carry
        # six-bit symbols when transferring a colored bitmap.
        self.lanes = [
            cpu.field(f"typeDigit{i}", self.hex) if i < 6 else paint_codec.symbol_lane(cpu, i - 6)
            for i in range(16)
        ]
        self.lanes[0].update(cpu.field("typeDigit0", [ord("V")]))
        self.load, self.store, self.print_bitmap = self.file_transfers()
        self.color = paint_dma.ColorDMA(cpu, self.lanes, level)
        load, inline = self.color.file_transfers(self.colored)
        self.store.extend(self.color.upload())
        self.load.extend(load)
        self.print_bitmap.extend(inline)

    def valid(self) -> int:
        """Set F for a complete NUL-terminated hex bitmap in RAM at Y."""
        c = self.cpu
        digits = [c.ram[n] for n in self.hex]
        return c.action(
            [
                c.chain(
                    [c.pc_all, c.vals(c.F), c.Y[y]],
                    [(1, c.put("f", 1))],
                    ahead=[c.vals(c.ram)] * y + [digits] * 16 + [c.ram[0]],
                )
                for y in range(c.RAM - 16)
            ]
            + [c.chain([c.pc_all, c.vals(c.F)], [(1, c.put("f", 0))])],
            [c.F, c.Y, c.ram],
        )

    def file_transfers(self) -> tuple[list[int], list[int], list[int]]:
        """Transfer bitmaps between bank B, RAM and the terminal.

        Only the guest knows the filename and directory. An invalid payload
        clears F and leaves the cell available for the guest's fallback.
        """
        c = self.cpu
        pc = c.pc_all
        guard = c.output_guard()
        cells = c.field("typeCell", range(16))
        expand = c.multi({c.blank: list(cells.values())}, tag=None)
        # Tag the bytes by position so each output piece can read its own
        # source directly, without shuttling back and forth across the text.
        sources = [{n: lane[n] for n in self.hex} for lane in self.lanes]
        read = []
        for i, source in enumerate(sources):
            rules = []
            for n, digit in source.items():
                paint = c.const(cells[i], self.printed[n])
                # A transfer may read RAM before or after the pool.
                rules.append(c.a.rule(cells[i], paint, back=[digit]))
                rules.append(c.a.rule(cells[i], paint, ahead=[digit]))
            read.append(c.table(rules, c.vis(cells[i], source)))

        select, restore = [], []
        self.tag_digits = [
            c.sub({slot[n]: src[n] for slot in c.slots.values() for n in src}) for src in sources
        ]
        self.untag_digits = {}
        for bank, slot in c.slots.items():
            digits = [slot[n] for n in self.hex]
            mark = c.chain(
                [pc, c.vals(c.F), c.B[bank]] + [c.vals(slot)] * c.BASE + [digits] * 16,
                [(1, c.put("f", 1)), *enumerate(self.tag_digits, 3 + c.BASE)],
                ahead=[c.disk_end],
            )
            select.append(c.action([mark], [c.F, c.B, slot, c.disk_end]))
            self.untag_digits[bank] = c.sub({v: slot[n] for src in sources for n, v in src.items()})
            restore.append(
                c.chain(
                    list(map(c.vals, sources)),
                    [(i, self.untag_digits[bank]) for i in cells],
                    back=[c.B[bank]],
                )
            )

        # The terminal follows both register banks. Growing one output
        # cell here leaves the scheduler's register positions unchanged.
        reserve = c.action([c.chain([pc, c.F[1], c.blank], [(2, expand)])], [c.F, c.blank])
        paint_cells = c.chain(list(cells.values()), list(enumerate(read)))
        paint = c.table([paint_cells], c.vals(cells))
        restore_digits = c.table(restore, c.vis(c.B, *sources))
        load = c.action(
            [
                c.chain(
                    [pc, c.F[1]] + [c.vals(c.ram)] * 16,
                    [(2 + i, c.const(c.ram, cell)) for i, cell in cells.items()]
                    + [(2, paint)]
                    + [(2 + i, c.move(self.printed, c.ram)) for i in cells],
                )
            ],
            [c.F, c.ram],
        )
        finish = c.action([c.chain([pc, c.vals(sources[0])], [(1, restore_digits)])], [sources[0]])
        inline = c.action([c.chain([pc, cells[0]], [(1, paint)])], [cells[0]])
        start = [c.setreg("f", 0), *select]
        store = self.upload(cells, sources, paint)
        return [*start, load, finish], store, [guard, *start, reserve, inline, finish]

    def upload(self, cells, sources, paint) -> list[int]:
        """Reverse the transfer from RAM at Y to an allocated writable bank."""
        c = self.cpu
        digits = [c.ram[n] for n in self.hex]
        select = c.action(
            [
                c.chain(
                    [c.pc_all, c.vals(c.F), c.vals(c.B)[1:], c.Y[y]]
                    + [c.vals(c.ram)] * y
                    + [digits] * 16,
                    [(1, c.put("f", 1))]
                    + [(4 + y + i, c.move(c.ram, src)) for i, src in enumerate(sources)],
                    ahead=[c.ram[0]],
                )
                for y in range(c.RAM - 16)
            ]
            + [c.chain([c.pc_all, c.vals(c.F)], [(1, c.put("f", 0))])],
            [c.F, c.B, c.Y, c.ram],
        )
        write = []
        mark = [c.const(c.vis(*c.slots.values()), cell) for cell in cells.values()]
        for bank, slot in c.slots.items():
            data = 3 + c.BASE
            transfer = c.chain(
                [c.pc_all, c.F[1], c.B[bank]] + [c.vals(slot)] * (c.BASE + 16),
                [(data + i, k) for i, k in enumerate(mark)]
                + [(data, paint)]
                + [(data + i, c.move(self.printed, slot)) for i in cells],
            )
            write.append(c.action([transfer], [c.F, c.B, slot, c.disk_end]))
        untag = c.sub({v: c.ram[n] for src in sources for n, v in src.items()})
        restore = c.action(
            [c.chain([c.pc_all, *map(c.vals, sources)], [(1 + i, untag) for i in cells])],
            sources,
        )
        # A direct DMA store from a user process can also target an
        # unnamed bank. The resident shell has already reserved its body.
        reserve = c.action(
            [c.apply(c.vals(c.dyn), [c.setreg("length", 16), *c.allocate()], [c.F[1]])],
            [c.F],
        )
        return [select, reserve, *write, restore]

    def fetch(self) -> int:
        """Decode 16 hex digits at Y into row-major bits, leftmost bit first."""
        c = self.cpu
        pc = c.pc_all
        source = self.hex
        digits = [c.ram[n] for n in source]
        mark = c.move(c.ram, source)
        # Validate the entire span before tagging it. Counting from the active
        # PC selects its private RAM and never spills into the other process.
        select = c.action(
            [
                c.chain(
                    [pc, c.Y[y]] + [c.vals(c.ram)] * y + [digits] * 16,
                    [(2 + y + i, mark) for i in range(16)],
                )
                for y in range(c.RAM - 16 + 1)
            ]
            + [c.apply(pc, [c.const(pc, c.fault)])],
            [c.Y, c.ram],
        )
        # Work backwards so the last tagged digit always sees the scratch
        # marker next. Restore the original ASCII byte, including its case.
        restore = c.move(source, c.ram)
        decode = []
        for value in range(16):
            glyphs = [g for n, g in source.items() if int(chr(n), 16) == value]
            bits = [self.bits[(value >> i) & 1] for i in reversed(range(4))]
            prepend = c.multi({self.scratch: [self.scratch, *bits]}, tag=None)
            decode.append(c.chain([glyphs, self.scratch], [(0, restore), (1, prepend)]))
        nibble = c.table(decode, c.vis(source, self.scratch))
        drop = c.multi({self.scratch: []}, tag=None)
        finish = c.action([c.chain([pc, self.scratch], [(1, drop)])], [self.scratch])

        # Split the expansion into halves and remove the marker inside the
        # second half to stay within HarfBuzz's 64-entry contextual limit.
        def transfer(start: int) -> int:
            steps = [(i, nibble) for i in range(start, start - 8, -1)]
            if start == 8:
                steps.append((0, finish))
            return c.action([c.chain([pc] + [c.vals(source)] * start, steps)], [source])

        return c.action([c.apply(pc, [select, transfer(16), transfer(8)])], [])

    def transpose(self) -> int:
        """Pack the rows into eight bytes with the top pixel in bit 7."""
        c = self.cpu
        bits, columns = c.vals(self.bits), c.vals(self.columns)
        seed = c.move(self.bits, self.columns)
        first = c.action(
            [c.chain([c.pc_all] + [bits] * 8, [(i, seed) for i in range(1, 9)])],
            [self.bits],
        )
        # Consume each row from the right. The next bit for each column
        # stays exactly eight positions to its right, even as bits disappear.
        cells = c.vis(self.bits, self.columns)
        drop = c.multi({bit: [] for bit in bits}, tag=None)
        rules = []
        for value, bit in self.bits.items():
            shift = c.move(self.columns, self.columns, lambda n, v=value: (n << 1 | v) & 255)
            rules.append(c.chain([columns] + [cells] * 7 + [bit], [(0, shift), (8, drop)]))
        append = c.table(rules, cells)
        row = c.action(
            [c.chain([c.pc_all] + [columns] * 8, [(i, append) for i in range(8, 0, -1)])],
            [self.columns],
        )
        return c.action([c.apply(c.pc_all, [first] + [row] * 7)], [])
