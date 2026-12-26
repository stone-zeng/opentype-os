"""GSUB transfers of 8 × 8 bitmaps between disk, RAM and display."""

from string import hexdigits
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.machine.native import NativeMachine

from src.display.bitmap import codec, transfer


class BitmapDMA:
    def __init__(self, cpu: NativeMachine, level: dict[int, str]) -> None:
        self.cpu = cpu
        self.hex = cpu.field("dmaHex", map(ord, hexdigits))
        self.printed = cpu.field("printBitmap", self.hex)
        self.colored = cpu.field("paint.print", map(ord, "!" + codec.ALPHABET))
        self.bits = cpu.field("dmaBit", range(2))
        self.columns = cpu.field("dmaColumn", range(256))
        self.scratch = cpu.g("dmaScratch")
        # The first six lanes hold palette digits. The rest also carry
        # six-bit symbols when transferring a colored bitmap.
        self.lanes = [
            cpu.field(f"typeDigit{i}", self.hex) if i < 6 else codec.symbol_lane(cpu, i - 6)
            for i in range(16)
        ]
        self.lanes[0].update(cpu.field("typeDigit0", [ord("V")]))
        self.load, self.store, self.print_bitmap = self.file_transfers()
        self.color = transfer.ColorDMA(cpu, self.lanes, level)
        load, inline = self.color.file_transfers(self.colored)
        self.store.extend(self.color.upload())
        self.load.extend(load)
        self.print_bitmap.extend(inline)

    def valid(self) -> int:
        """Set F for a complete NUL-terminated hex bitmap in RAM at Y."""
        digits = [self.cpu.ram[n] for n in self.hex]
        return self.cpu.action(
            [
                self.cpu.chain(
                    [self.cpu.pc_all, self.cpu.vals(self.cpu.F), self.cpu.Y[y]],
                    [(1, self.cpu.put("f", 1))],
                    ahead=[self.cpu.vals(self.cpu.ram)] * y + [digits] * 16 + [self.cpu.ram[0]],
                )
                for y in range(self.cpu.RAM - 16)
            ]
            + [
                self.cpu.chain(
                    [self.cpu.pc_all, self.cpu.vals(self.cpu.F)], [(1, self.cpu.put("f", 0))]
                )
            ],
            [self.cpu.F, self.cpu.Y, self.cpu.ram],
        )

    def file_transfers(self) -> tuple[list[int], list[int], list[int]]:
        """Transfer bitmaps between bank B, RAM and the terminal.

        Only the guest knows the filename and directory. An invalid payload
        clears F and leaves the cell available for the guest's fallback.
        """
        pc = self.cpu.pc_all
        guard = self.cpu.output_guard()
        cells = self.cpu.field("typeCell", range(16))
        expand = self.cpu.multi({self.cpu.blank: list(cells.values())}, tag=None)
        # Tag the bytes by position so each output piece can read its own
        # source directly, without shuttling back and forth across the text.
        sources = [{n: lane[n] for n in self.hex} for lane in self.lanes]
        read = []
        for i, source in enumerate(sources):
            rules = []
            for n, digit in source.items():
                paint = self.cpu.const(cells[i], self.printed[n])
                # A transfer may read RAM before or after the pool.
                rules.append(self.cpu.a.rule(cells[i], paint, back=[digit]))
                rules.append(self.cpu.a.rule(cells[i], paint, ahead=[digit]))
            read.append(self.cpu.table(rules, self.cpu.vis(cells[i], source)))

        select, restore = [], []
        self.tag_digits = [
            self.cpu.sub({slot[n]: src[n] for slot in self.cpu.slots.values() for n in src})
            for src in sources
        ]
        self.untag_digits = {}
        for bank, slot in self.cpu.slots.items():
            digits = [slot[n] for n in self.hex]
            mark = self.cpu.chain(
                [pc, self.cpu.vals(self.cpu.F), self.cpu.B[bank]]
                + [self.cpu.vals(slot)] * self.cpu.BASE
                + [digits] * 16,
                [(1, self.cpu.put("f", 1)), *enumerate(self.tag_digits, 3 + self.cpu.BASE)],
                ahead=[self.cpu.disk_end],
            )
            select.append(
                self.cpu.action([mark], [self.cpu.F, self.cpu.B, slot, self.cpu.disk_end])
            )
            self.untag_digits[bank] = self.cpu.sub(
                {v: slot[n] for src in sources for n, v in src.items()}
            )
            restore.append(
                self.cpu.chain(
                    list(map(self.cpu.vals, sources)),
                    [(i, self.untag_digits[bank]) for i in cells],
                    back=[self.cpu.B[bank]],
                )
            )

        # The terminal follows both register banks. Growing one output
        # cell here leaves the scheduler's register positions unchanged.
        reserve = self.cpu.action(
            [self.cpu.chain([pc, self.cpu.F[1], self.cpu.blank], [(2, expand)])],
            [self.cpu.F, self.cpu.blank],
        )
        paint_cells = self.cpu.chain(list(cells.values()), list(enumerate(read)))
        paint = self.cpu.table([paint_cells], self.cpu.vals(cells))
        restore_digits = self.cpu.table(restore, self.cpu.vis(self.cpu.B, *sources))
        load = self.cpu.action(
            [
                self.cpu.chain(
                    [pc, self.cpu.F[1]] + [self.cpu.vals(self.cpu.ram)] * 16,
                    [(2 + i, self.cpu.const(self.cpu.ram, cell)) for i, cell in cells.items()]
                    + [(2, paint)]
                    + [(2 + i, self.cpu.move(self.printed, self.cpu.ram)) for i in cells],
                )
            ],
            [self.cpu.F, self.cpu.ram],
        )
        finish = self.cpu.action(
            [self.cpu.chain([pc, self.cpu.vals(sources[0])], [(1, restore_digits)])], [sources[0]]
        )
        inline = self.cpu.action([self.cpu.chain([pc, cells[0]], [(1, paint)])], [cells[0]])
        start = [self.cpu.setreg("f", 0), *select]
        store = self.upload(cells, sources, paint)
        return [*start, load, finish], store, [guard, *start, reserve, inline, finish]

    def upload(self, cells: dict[int, str], sources: list[dict[int, str]], paint: int) -> list[int]:
        """Reverse the transfer from RAM at Y to an allocated writable bank."""
        digits = [self.cpu.ram[n] for n in self.hex]
        select = self.cpu.action(
            [
                self.cpu.chain(
                    [
                        self.cpu.pc_all,
                        self.cpu.vals(self.cpu.F),
                        self.cpu.vals(self.cpu.B)[1:],
                        self.cpu.Y[y],
                    ]
                    + [self.cpu.vals(self.cpu.ram)] * y
                    + [digits] * 16,
                    [(1, self.cpu.put("f", 1))]
                    + [
                        (4 + y + i, self.cpu.move(self.cpu.ram, src))
                        for i, src in enumerate(sources)
                    ],
                    ahead=[self.cpu.ram[0]],
                )
                for y in range(self.cpu.RAM - 16)
            ]
            + [
                self.cpu.chain(
                    [self.cpu.pc_all, self.cpu.vals(self.cpu.F)], [(1, self.cpu.put("f", 0))]
                )
            ],
            [self.cpu.F, self.cpu.B, self.cpu.Y, self.cpu.ram],
        )
        write = []
        mark = [
            self.cpu.const(self.cpu.vis(*self.cpu.slots.values()), cell) for cell in cells.values()
        ]
        for bank, slot in self.cpu.slots.items():
            data = 3 + self.cpu.BASE
            transfer = self.cpu.chain(
                [self.cpu.pc_all, self.cpu.F[1], self.cpu.B[bank]]
                + [self.cpu.vals(slot)] * (self.cpu.BASE + 16),
                [(data + i, k) for i, k in enumerate(mark)]
                + [(data, paint)]
                + [(data + i, self.cpu.move(self.printed, slot)) for i in cells],
            )
            write.append(
                self.cpu.action([transfer], [self.cpu.F, self.cpu.B, slot, self.cpu.disk_end])
            )
        untag = self.cpu.sub({v: self.cpu.ram[n] for src in sources for n, v in src.items()})
        restore = self.cpu.action(
            [
                self.cpu.chain(
                    [self.cpu.pc_all, *map(self.cpu.vals, sources)], [(1 + i, untag) for i in cells]
                )
            ],
            sources,
        )
        # A direct DMA store from a user process can also target an
        # unnamed bank. The resident shell has already reserved its body.
        reserve = self.cpu.action(
            [
                self.cpu.apply(
                    self.cpu.vals(self.cpu.dyn),
                    [self.cpu.setreg("length", 16), *self.cpu.allocate()],
                    [self.cpu.F[1]],
                )
            ],
            [self.cpu.F],
        )
        return [select, reserve, *write, restore]

    def fetch(self) -> int:
        """Decode 16 hex digits at Y into row-major bits, leftmost bit first."""
        pc = self.cpu.pc_all
        source = self.hex
        digits = [self.cpu.ram[n] for n in source]
        mark = self.cpu.move(self.cpu.ram, source)
        # Validate the entire span before tagging it. Counting from the active
        # PC selects its private RAM and never spills into the other process.
        select = self.cpu.action(
            [
                self.cpu.chain(
                    [pc, self.cpu.Y[y]] + [self.cpu.vals(self.cpu.ram)] * y + [digits] * 16,
                    [(2 + y + i, mark) for i in range(16)],
                )
                for y in range(self.cpu.RAM - 16 + 1)
            ]
            + [self.cpu.apply(pc, [self.cpu.const(pc, self.cpu.fault)])],
            [self.cpu.Y, self.cpu.ram],
        )
        # Work backwards so the last tagged digit always sees the scratch
        # marker next. Restore the original ASCII byte, including its case.
        restore = self.cpu.move(source, self.cpu.ram)
        decode = []
        for value in range(16):
            glyphs = [g for n, g in source.items() if int(chr(n), 16) == value]
            bits = [self.bits[(value >> i) & 1] for i in reversed(range(4))]
            prepend = self.cpu.multi({self.scratch: [self.scratch, *bits]}, tag=None)
            decode.append(self.cpu.chain([glyphs, self.scratch], [(0, restore), (1, prepend)]))
        nibble = self.cpu.table(decode, self.cpu.vis(source, self.scratch))
        drop = self.cpu.multi({self.scratch: []}, tag=None)
        finish = self.cpu.action([self.cpu.chain([pc, self.scratch], [(1, drop)])], [self.scratch])

        # Split the expansion into halves and remove the marker inside the
        # second half to stay within HarfBuzz's 64-entry contextual limit.
        def transfer(start: int) -> int:
            steps = [(i, nibble) for i in range(start, start - 8, -1)]
            if start == 8:
                steps.append((0, finish))
            return self.cpu.action(
                [self.cpu.chain([pc] + [self.cpu.vals(source)] * start, steps)], [source]
            )

        return self.cpu.action([self.cpu.apply(pc, [select, transfer(16), transfer(8)])], [])

    def transpose(self) -> int:
        """Pack the rows into eight bytes with the top pixel in bit 7."""
        bits, columns = self.cpu.vals(self.bits), self.cpu.vals(self.columns)
        seed = self.cpu.move(self.bits, self.columns)
        first = self.cpu.action(
            [self.cpu.chain([self.cpu.pc_all] + [bits] * 8, [(i, seed) for i in range(1, 9)])],
            [self.bits],
        )
        # Consume each row from the right. The next bit for each column
        # stays exactly eight positions to its right, even as bits disappear.
        cells = self.cpu.vis(self.bits, self.columns)
        drop = self.cpu.multi({bit: [] for bit in bits}, tag=None)
        rules = []
        for value, bit in self.bits.items():
            shift = self.cpu.move(self.columns, self.columns, lambda n, v=value: (n << 1 | v) & 255)
            rules.append(self.cpu.chain([columns] + [cells] * 7 + [bit], [(0, shift), (8, drop)]))
        append = self.cpu.table(rules, cells)
        row = self.cpu.action(
            [
                self.cpu.chain(
                    [self.cpu.pc_all] + [columns] * 8, [(i, append) for i in range(8, 0, -1)]
                )
            ],
            [self.columns],
        )
        return self.cpu.action([self.cpu.apply(self.cpu.pc_all, [first] + [row] * 7)], [])
