"""GSUB transfers from a process's RAM into an 8 × 8 monochrome bitmap."""

from string import hexdigits
from types import ModuleType


class BitmapDMA:
    def __init__(self, cpu: ModuleType) -> None:
        self.cpu = cpu
        self.bits = cpu.field("dmaBit", range(2))
        self.columns = cpu.field("dmaColumn", range(256))
        self.scratch = cpu.g("dmaScratch")

    def fetch(self) -> int:
        """Decode 16 hex digits at Y into row-major bits, leftmost bit first."""
        c = self.cpu
        pc = c.pc_all
        source = c.field("dmaHex", map(ord, hexdigits))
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
