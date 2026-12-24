"""Transfer validated colored bitmap files between disk and RAM or output."""

from types import ModuleType

from .paint_codec import ALPHABET, HEX


def pattern(field):
    """The last character of each bit plane carries only four bits."""
    return (
        [field[ord("!")]]
        + [[field[ord(ch)] for ch in HEX + "V"]]
        + [[field[ord(ch)] for ch in HEX]] * 5
        + ([[field[ord(ch)] for ch in ALPHABET]] * 10 + [[field[ord(ch)] for ch in ALPHABET[:16]]])
        * 2
    )


class ColorDMA:
    """Share the monochrome digit lanes and transfer a plane in one pass."""

    def __init__(self, c: ModuleType, lanes: list[dict[int, str]], level: dict[int, str]):
        self.level = level
        self.cpu = c
        self.work = c.field("paint.dma.work", map(ord, "!" + ALPHABET))
        self.pending = c.g("paint.dma.pending")
        self.target = c.g("paint.target")
        self.restore_ram = c.action(
            [
                c.chain(
                    [c.pc_all] + [c.vals(self.work)] * 29,
                    [(i + 1, c.move(self.work, c.ram)) for i in range(29)],
                )
            ],
            [self.work],
        )
        # A four-bit lane carries the final partial digit of each plane.
        self.lanes = [*lanes, c.field("paint.tail", map(ord, ALPHABET[:16]))]
        self.decode = {}
        for direction in ("back", "ahead"):
            self.decode[direction] = [
                c.table(
                    [
                        c.a.rule(
                            self.target, c.const(self.target, c.receive[n]), **{direction: [v]}
                        )
                        for n, v in lane.items()
                    ],
                    c.vis(self.target, lane),
                )
                for lane in self.lanes
            ]

    def plane(self, src, dst, first, blank, destination, restore):
        """Read the selected source lanes, write one plane and untag the source."""
        c = self.cpu
        decode = self.decode["back" if src < dst else "ahead"]
        lanes = self.lanes[first:]
        steps = [(src + i, c.move(self.work, lane)) for i, lane in enumerate(lanes)]
        for i, op in enumerate(decode[first:]):
            steps.extend(
                [
                    (dst + i, c.const(blank, self.target)),
                    (dst + i, op),
                    (dst + i, c.move(c.receive, destination)),
                ]
            )
        if restore is not None:
            steps.extend((src + i, c.move(lane, restore)) for i, lane in enumerate(lanes))
        return steps

    def copy(self, destination):
        """Copy the palette and first plane, then reuse the lanes for the second."""
        c = self.cpu
        rules = []
        # Stamp only the newly emitted V header. Earlier output and the
        # stored masters keep their own bytes when the user changes the axis.
        if destination is not c.ram:
            tag = c.table(
                [
                    c.a.rule(
                        c.vals(destination),
                        c.const(destination, self.target),
                        back=[destination[ord("V")]],
                    )
                ],
                c.vals(destination),
            )
            stamp = c.table(
                [
                    c.a.rule(
                        self.target,
                        c.const(self.target, destination[ord((HEX + "G")[n])]),
                        back=[mark],
                    )
                    for n, mark in self.level.items()
                ],
                c.vis(self.target, self.level),
            )
        # A and B have RAM on opposite sides of the disk.
        for source_first in (True, False):
            source = [c.vals(self.work)] * 29
            dest = [self.pending] * 29
            args = source + dest if source_first else dest + source
            src, dst = (1, 30) if source_first else (30, 1)
            steps = [(dst, c.const(self.pending, destination[ord("!")]))]
            for start, first in ((1, 0), (18, 6)):
                steps += self.plane(
                    src + start, dst + start, first, self.pending, destination, self.work
                )
            if destination is not c.ram:
                steps.extend([(dst + 2, tag), (dst + 2, stamp)])
            rules.append(c.chain([c.pc_all, *args], steps))
        return c.action(rules, [self.work, self.pending])

    def file_transfers(self, printed: dict[int, str]) -> tuple[list[int], list[int]]:
        """Return fallback load and inline-output actions for a colored bitmap.

        The caller runs these after the monochrome transfer and its output guard.
        A successful monochrome transfer (F=1) is left untouched.
        """
        c, work, pending = self.cpu, self.work, self.pending
        pc = c.pc_all
        mark = c.sub({slot[n]: work[n] for slot in c.slots.values() for n in work})

        select = []
        for bank, slot in c.slots.items():
            select.append(
                c.action(
                    [
                        c.chain(
                            [pc, c.F[0], c.B[bank]] + [c.vals(slot)] * c.BASE + pattern(slot),
                            [(1, c.put("f", 1))] + [(3 + c.BASE + i, mark) for i in range(29)],
                            ahead=[c.disk_end],
                        )
                    ],
                    [c.F, c.B, slot, c.disk_end],
                )
            )

        restore = c.action(
            [
                c.chain(
                    [pc, c.B[bank]] + [c.vals(work)] * 29,
                    [(i + 2, c.move(work, slot)) for i in range(29)],
                )
                for bank, slot in c.slots.items()
            ],
            [c.B, work],
        )

        prepare_load = c.action(
            [
                c.chain(
                    [pc, c.F[1]] + [c.vals(c.ram)] * 30,
                    [(2 + i, c.const(c.ram, pending)) for i in range(29)]
                    + [(31, c.setv(c.ram, 0))],
                )
            ],
            [c.F, c.ram],
        )
        expand = c.multi({c.blank: [pending] * 29}, tag=None)
        prepare_inline = c.action([c.chain([pc, c.F[1], c.blank], [(2, expand)])], [c.F, c.blank])

        def transfer(prepare, destination):
            copy = self.copy(destination)
            run = c.action([c.apply(pc, [prepare, copy, restore], [c.F[1]])], [c.F])
            fallback = c.action([c.apply(pc, [*select, run], [c.F[0]])], [c.F])
            return [fallback]

        return transfer(prepare_load, c.ram), transfer(prepare_inline, printed)

    def preview(self, margin: str, reset: str, fresh: dict[int, str]) -> list[int]:
        """Snapshot a validated color payload at RAM[Y] into the video stream."""
        c, work, pending = self.cpu, self.work, self.pending
        pc = c.pc_all
        tag = c.move(c.ram, work)
        select = c.action(
            [
                c.chain(
                    [pc, c.Y[y]] + [c.vals(c.ram)] * (y + 29),
                    [(2 + y + i, tag) for i in range(29)],
                )
                for y in (0, 2)
            ],
            [c.Y, c.ram],
        )
        expand = c.multi({margin: [*([pending] * 29), reset]}, tag=None)
        reserve = c.action([c.chain([pc, margin], [(1, expand)])], [margin])
        return [select, reserve, self.copy(fresh), self.restore_ram]

    def upload(self) -> list[int]:
        """Copy a validated color payload from RAM[Y] to the selected disk bank."""
        c, work = self.cpu, self.work
        pc = c.pc_all
        mark = c.move(c.ram, work)
        select = c.action(
            [
                c.chain(
                    [pc, c.F[0], [c.B[n] for n in c.slots], c.Y[y]]
                    + [c.vals(c.ram)] * y
                    + pattern(c.ram),
                    [(1, c.put("f", 1))] + [(4 + y + i, mark) for i in range(29)],
                    ahead=[c.ram[0]],
                )
                for y in range(c.RAM - 29)
            ],
            [c.F, c.B, c.Y, c.ram],
        )
        reserve = c.action(
            [c.apply(c.vals(c.dyn), [c.setreg("length", 29), *c.allocate()], [c.F[1]])],
            [c.F],
        )
        # Tagging an entire file and then revisiting it twice exhausts
        # the shaper budget on a full disk. Instead write directly to
        # each bank in two trips. Restoring the first 18 source bytes
        # exposes the last 11 to the second pass.
        restore = {}
        for first in (0, 6):
            lanes = self.lanes[first:]
            restore[first] = c.action(
                [
                    c.chain(
                        [pc, *map(c.vals, lanes)],
                        [(i + 1, c.move(lane, c.ram)) for i, lane in enumerate(lanes)],
                    )
                ],
                lanes,
            )
        writes = []
        for bank, slot in c.slots.items():
            passes = []
            for start, count, first in ((0, 18, 0), (18, 11, 6)):
                rules = []
                for before in (True, False):
                    # Include the full nearer region and only the required
                    # prefix of the farther one to stay within 64 inputs.
                    source = [c.vals(work)] * (29 - start if before else count)
                    dest = [c.vals(slot)] * (c.BASE + (start + count if before else 29))
                    args = source + dest if before else dest + source
                    src = 1 if before else 1 + len(dest)
                    dst = c.BASE + start + 1 + (len(source) if before else 0)
                    prefix = int(start == 0)
                    steps = self.plane(
                        src + prefix, dst + prefix, first, slot, slot, None if before else c.ram
                    )
                    if prefix:
                        steps.insert(0, (src, c.move(work, c.ram)))
                        steps.insert(1 + len(self.lanes), (dst, c.setv(slot, ord("!"))))
                    rules.append(c.chain([pc, *args], steps))
                passes.extend([c.action(rules, [work, slot]), restore[first]])
            writes.append(c.apply(pc, passes, [c.F[1], c.B[bank]]))
        write = c.action(writes, [c.F, c.B])
        fallback = c.action(
            [c.apply(pc, [select, reserve, write, self.restore_ram], [c.F[0]])], [c.F]
        )
        return [fallback]
