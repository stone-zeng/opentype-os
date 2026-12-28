"""Transfer validated colored bitmap files between disk and RAM or output."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.machine.native import NativeMachine

from src.display.bitmap.codec import ALPHABET, HEX


def pattern(field: dict[int, str]) -> list[str | list[str]]:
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

    def __init__(
        self, c: NativeMachine, lanes: list[dict[int, str]], level: dict[int, str]
    ) -> None:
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

    def plane(
        self,
        src: int,
        dst: int,
        first: int,
        blank: str | dict[int, str],
        destination: dict[int, str],
        restore: dict[int, str] | None,
        stop: int | None = None,
    ) -> list[tuple[int, int]]:
        """Read the selected source lanes, write one plane and untag the source."""
        decode = self.decode["back" if src < dst else "ahead"]
        lanes = self.lanes[first:stop]
        steps = [(src + i, self.cpu.move(self.work, lane)) for i, lane in enumerate(lanes)]
        for i, op in enumerate(decode[first:stop]):
            steps.extend(
                [
                    (dst + i, self.cpu.const(blank, self.target)),
                    (dst + i, op),
                    (dst + i, self.cpu.move(self.cpu.receive, destination)),
                ]
            )
        if restore is not None:
            steps.extend((src + i, self.cpu.move(lane, restore)) for i, lane in enumerate(lanes))
        return steps

    def copy(self, destination: dict[int, str]) -> int:
        """Copy the palette and first plane, then reuse the lanes for the second."""
        rules = []
        tag = stamp = None
        # Stamp only the newly emitted V header. Earlier output and the
        # stored masters keep their own bytes when the user changes the axis.
        if destination is not self.cpu.ram:
            tag = self.cpu.table(
                [
                    self.cpu.a.rule(
                        self.cpu.vals(destination),
                        self.cpu.const(destination, self.target),
                        back=[destination[ord("V")]],
                    )
                ],
                self.cpu.vals(destination),
            )
            stamp = self.cpu.table(
                [
                    self.cpu.a.rule(
                        self.target,
                        self.cpu.const(self.target, destination[ord((HEX + "G")[n])]),
                        back=[mark],
                    )
                    for n, mark in self.level.items()
                ],
                self.cpu.vis(self.target, self.level),
            )
        # A and B have RAM on opposite sides of the disk.
        for source_first in (True, False):
            source = [self.cpu.vals(self.work)] * 29
            dest = [self.pending] * 29
            args = source + dest if source_first else dest + source
            src, dst = (1, 30) if source_first else (30, 1)
            steps = [(dst, self.cpu.const(self.pending, destination[ord("!")]))]
            for start, first in ((1, 0), (18, 6)):
                steps += self.plane(
                    src + start, dst + start, first, self.pending, destination, self.work
                )
            if tag is not None and stamp is not None:
                steps.extend([(dst + 2, tag), (dst + 2, stamp)])
            rules.append(self.cpu.chain([self.cpu.pc_all, *args], steps))
        return self.cpu.action(rules, [self.work, self.pending])

    def file_transfers(self, printed: dict[int, str]) -> tuple[list[int], list[int]]:
        """Return fallback load and inline-output actions for a colored bitmap.

        The caller runs these after the monochrome transfer and its output guard.
        A successful monochrome transfer (F=1) is left untouched.
        """
        work, pending = self.work, self.pending
        pc = self.cpu.pc_all
        mark = self.cpu.sub({slot[n]: work[n] for slot in self.cpu.slots.values() for n in work})

        select = []
        for bank, slot in self.cpu.slots.items():
            select.append(
                self.cpu.action(
                    [
                        self.cpu.chain(
                            [pc, self.cpu.F[0], self.cpu.B[bank]]
                            + [self.cpu.vals(slot)] * self.cpu.BASE
                            + pattern(slot),
                            [(1, self.cpu.put("f", 1))]
                            + [(3 + self.cpu.BASE + i, mark) for i in range(29)],
                            ahead=[self.cpu.disk_end],
                        )
                    ],
                    [self.cpu.F, self.cpu.B, slot, self.cpu.disk_end],
                )
            )

        restore = self.cpu.action(
            [
                self.cpu.chain(
                    [pc, self.cpu.B[bank]] + [self.cpu.vals(work)] * 29,
                    [(i + 2, self.cpu.move(work, slot)) for i in range(29)],
                )
                for bank, slot in self.cpu.slots.items()
            ],
            [self.cpu.B, work],
        )

        prepare_load = self.cpu.action(
            [
                self.cpu.chain(
                    [pc, self.cpu.F[1]] + [self.cpu.vals(self.cpu.ram)] * 30,
                    [(2 + i, self.cpu.const(self.cpu.ram, pending)) for i in range(29)]
                    + [(31, self.cpu.setv(self.cpu.ram, 0))],
                )
            ],
            [self.cpu.F, self.cpu.ram],
        )
        expand = self.cpu.multi({self.cpu.blank: [pending] * 29}, tag=None)
        prepare_inline = self.cpu.action(
            [self.cpu.chain([pc, self.cpu.F[1], self.cpu.blank], [(2, expand)])],
            [self.cpu.F, self.cpu.blank],
        )

        def transfer(prepare: int, destination: dict[int, str]) -> list[int]:
            copy = self.copy(destination)
            run = self.cpu.action(
                [self.cpu.apply(pc, [prepare, copy, restore], [self.cpu.F[1]])], [self.cpu.F]
            )
            fallback = self.cpu.action(
                [self.cpu.apply(pc, [*select, run], [self.cpu.F[0]])], [self.cpu.F]
            )
            return [fallback]

        return transfer(prepare_load, self.cpu.ram), transfer(prepare_inline, printed)

    def preview(self, margin: str, reset: str, fresh: dict[int, str]) -> list[int]:
        """Snapshot a validated color payload at RAM[Y] into the video stream."""
        work, pending = self.work, self.pending
        pc = self.cpu.pc_all
        tag = self.cpu.move(self.cpu.ram, work)
        select = self.cpu.action(
            [
                self.cpu.chain(
                    [pc, self.cpu.Y[y]] + [self.cpu.vals(self.cpu.ram)] * (y + 29),
                    [(2 + y + i, tag) for i in range(29)],
                )
                for y in (0, 2)
            ],
            [self.cpu.Y, self.cpu.ram],
        )
        expand = self.cpu.multi({margin: [*([pending] * 29), reset]}, tag=None)
        reserve = self.cpu.action([self.cpu.chain([pc, margin], [(1, expand)])], [margin])
        return [select, reserve, self.copy(fresh), self.restore_ram]

    def upload(self) -> list[int]:
        """Copy a validated color payload from RAM[Y] to the selected disk bank."""
        work = self.work
        pc = self.cpu.pc_all
        mark = self.cpu.move(self.cpu.ram, work)
        select = self.cpu.action(
            [
                self.cpu.chain(
                    [pc, self.cpu.F[0], [self.cpu.B[n] for n in self.cpu.slots], self.cpu.Y[y]]
                    + [self.cpu.vals(self.cpu.ram)] * y
                    + pattern(self.cpu.ram),
                    [(1, self.cpu.put("f", 1))] + [(4 + y + i, mark) for i in range(29)],
                    ahead=[self.cpu.ram[0]],
                )
                for y in range(self.cpu.RAM - 29)
            ],
            [self.cpu.F, self.cpu.B, self.cpu.Y, self.cpu.ram],
        )
        reserve = self.cpu.action(
            [
                self.cpu.apply(
                    self.cpu.vals(self.cpu.dyn),
                    [self.cpu.setreg("length", 29), *self.cpu.allocate()],
                    [self.cpu.F[1]],
                )
            ],
            [self.cpu.F],
        )
        # Tagging an entire file and then revisiting it twice exhausts
        # the shaper budget on a full disk. Instead write directly to
        # each bank in two trips. Restoring the first 18 source bytes
        # exposes the last 11 to the second pass.
        restore = {}
        for first in (0, 6):
            lanes = self.lanes[first:]
            restore[first] = self.cpu.action(
                [
                    self.cpu.chain(
                        [pc, *map(self.cpu.vals, lanes)],
                        [
                            (i + 1, self.cpu.move(lane, self.cpu.ram))
                            for i, lane in enumerate(lanes)
                        ],
                    )
                ],
                lanes,
            )
        writes = []
        for bank, slot in self.cpu.slots.items():
            passes = []
            for start, count, first in ((0, 18, 0), (18, 11, 6)):
                rules = []
                for before in (True, False):
                    # Include the full nearer region and only the required
                    # prefix of the farther one to stay within 64 inputs.
                    source = [self.cpu.vals(work)] * (29 - start if before else count)
                    dest = [self.cpu.vals(slot)] * (
                        self.cpu.BASE + (start + count if before else 29)
                    )
                    args = source + dest if before else dest + source
                    src = 1 if before else 1 + len(dest)
                    dst = self.cpu.BASE + start + 1 + (len(source) if before else 0)
                    prefix = int(start == 0)
                    steps = self.plane(
                        src + prefix,
                        dst + prefix,
                        first,
                        slot,
                        slot,
                        None if before else self.cpu.ram,
                    )
                    if prefix:
                        steps.insert(0, (src, self.cpu.move(work, self.cpu.ram)))
                        steps.insert(1 + len(self.lanes), (dst, self.cpu.setv(slot, ord("!"))))
                    rules.append(self.cpu.chain([pc, *args], steps))
                passes.extend([self.cpu.action(rules, [work, slot]), restore[first]])
            writes.append(self.cpu.apply(pc, passes, [self.cpu.F[1], self.cpu.B[bank]]))
        write = self.cpu.action(writes, [self.cpu.F, self.cpu.B])
        fallback = self.cpu.action(
            [self.cpu.apply(pc, [select, reserve, write, self.restore_ram], [self.cpu.F[0]])],
            [self.cpu.F],
        )
        return [fallback]
