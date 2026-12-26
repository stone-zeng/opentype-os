"""Shared axis session and staged values for guest-controlled interpolation."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.machine.native import NativeMachine

from src.display.bitmap.codec import symbol_lane

LEVELS = 16


class Axis:
    def __init__(self, cpu: NativeMachine) -> None:
        self.c = cpu
        self.anchor = cpu.g("axis.session")
        chars = [0, *map(ord, "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz")]
        self.name = cpu.field("axis.name", chars)
        lane = symbol_lane(cpu, 0)
        self.stage = {n: lane[n] for n in chars[1:]}
        self.nibble = cpu.field("axis.nibble", range(16))
        self.default = cpu.field("axis.default", range(LEVELS + 1))
        self.level = cpu.field("axis.level", range(LEVELS + 1))
        self.initial = [
            self.anchor,
            *([self.name[0]] * 8),
            *([self.nibble[0]] * 32),
            self.default[0],
            self.level[0],
        ]

    def instructions(self) -> dict[str, list[int]]:
        c, pc = self.c, self.c.pc_all
        name, nib, stage = self.name, self.nibble, self.stage
        # Positions below include the PC at index zero.
        frame = (
            [self.anchor]
            + [c.vals(name)] * 8
            + [c.vals(nib)] * 32
            + [c.vals(self.default), c.vals(self.level)]
        )
        visible = [self.anchor, name, nib, self.default, self.level]
        active_name, pending_name = range(2, 6), range(6, 10)
        active_min, active_max = range(10, 18), range(18, 26)
        pending_min, pending_max = range(26, 34), range(34, 42)
        default, level = 42, 43

        def cell_copy(
            source: int, dest: int, src_field: dict[int, str], dst_field: dict[int, str]
        ) -> list[tuple[int, int]]:
            first = source < dest
            return [
                (source, c.move(src_field, c.send)),
                (dest, c.const(dst_field, c.empty)),
                (source if first else dest, c.write_link if first else c.read_link),
                (source, c.move(c.send, src_field)),
                (dest, c.move(c.receive, dst_field)),
            ]

        def frame_action(steps: list[tuple[int, int]]) -> int:
            return c.action([c.chain([pc, *frame], steps)], visible)

        # Stage four characters from RAM, requiring a complete token.
        valid = [c.ram[n] for n in stage]
        tag = c.move(c.ram, stage)
        select = c.action(
            [
                c.chain(
                    [pc, c.vals(c.F), c.Y[y]] + [c.vals(c.ram)] * (y + 1) + [valid] * 4,
                    [(1, c.put("f", 1)), (2, c.put("y", y + 5))]
                    + [(4 + y + i, tag) for i in range(4)],
                    ahead=[[c.ram[0], c.ram[ord(" ")]]],
                )
                for y in range(c.RAM - 5)
            ]
            + [c.chain([pc, c.vals(c.F)], [(1, c.put("f", 0))])],
            [c.F, c.Y, c.ram],
        )
        stage_rules = []
        for source_first in (True, False):
            parts = [c.vals(stage)] * 4 + frame if source_first else frame + [c.vals(stage)] * 4
            steps = []
            for i in range(4):
                source = 1 + i if source_first else 44 + i
                dest = 10 + i if source_first else 6 + i
                steps += [
                    (source, c.move(stage, c.send)),
                    (dest, c.const(name, c.empty)),
                    (
                        source if source_first else dest,
                        c.write_link if source_first else c.read_link,
                    ),
                    (source, c.move(c.send, c.ram)),
                    (dest, c.move(c.receive, name)),
                ]
            stage_rules.append(c.chain([pc, *parts], steps))
        stage_copy = c.action(stage_rules, [*visible, stage])
        # A single level mark is enough until the shell defines an axis.
        grow = c.multi({self.level[0]: self.initial}, tag=None)
        allocate = c.action([c.chain([pc, self.level[0]], [(1, grow)])], [self.anchor, self.level])
        stage_name = [select, c.action([c.apply(pc, [allocate, stage_copy], [c.F[1]])], [c.F])]

        # Split each ACC byte into high and low nibbles in the pending word.
        word = [c.reg[k] for k in c.word]
        split_high = c.move(c.receive, nib, lambda n: n >> 4)
        split_low = c.move(c.receive, nib, lambda n: n & 15)

        def save_word(offset: int) -> int:
            steps = []
            for i, field in enumerate(word):
                for part, split in enumerate((split_high, split_low)):
                    src, dst = 1 + i, 5 + offset + 2 * i + part
                    steps += [
                        (src, c.move(field, c.send)),
                        (dst, c.const(nib, c.empty)),
                        (src, c.write_link),
                        (src, c.move(c.send, field)),
                        (dst, split),
                    ]
            return c.action([c.chain([pc, *map(c.vals, word), *frame], steps)], [*word, *visible])

        # Build each byte from its high and low nibbles using a shared
        # receive glyph as the accumulator and the existing CPU byte bus.
        shift = c.move(c.receive, c.receive, lambda n: n << 4)
        low_rules = [
            c.a.rule(
                c.vals(c.receive),
                c.move(c.receive, c.receive, lambda v, n=n: v | n),
                ahead=[c.send[n]],
            )
            for n in range(16)
        ]
        merge_low = c.table(low_rules, c.vis(c.receive, c.send))

        def load_word(offset: int) -> int:
            steps = []
            for i, field in enumerate(word):
                dst, hi, lo = 1 + i, 5 + offset + 2 * i, 6 + offset + 2 * i
                steps += [
                    (hi, c.move(nib, c.send)),
                    (dst, c.const(field, c.empty)),
                    (dst, c.read_link),
                    (dst, shift),
                    (hi, c.move(c.send, nib)),
                    (lo, c.move(nib, c.send)),
                    (dst, merge_low),
                    (lo, c.move(c.send, nib)),
                    (dst, c.move(c.receive, field)),
                ]
            return c.action([c.chain([pc, *map(c.vals, word), *frame], steps)], [*word, *visible])

        # Compare each name character without touching either stored name.
        equal_rules = [c.chain([pc, c.F[1]], [], ahead=[c.send[n], c.receive[n]]) for n in name] + [
            c.chain([pc, c.F[1]], [(1, c.put("f", 0))])
        ]
        equal = c.action(equal_rules, [c.F, c.send, c.receive])
        compare_steps = []
        for a, b in zip(active_name, pending_name, strict=True):
            compare_steps += [
                (a, c.move(name, c.send)),
                (b, c.move(name, c.receive)),
                (0, equal),
                (a, c.move(c.send, name)),
                (b, c.move(c.receive, name)),
            ]
        compare = frame_action(compare_steps)
        exists = c.action(
            [
                c.chain(
                    [pc, c.vals(c.F), self.anchor, [name[n] for n in name if n]],
                    [(1, c.put("f", 1))],
                ),
                c.chain([pc, c.vals(c.F)], [(1, c.put("f", 0))]),
            ],
            [c.F, self.anchor, name],
        )
        copy_bounds = frame_action(
            [
                step
                for src, dst in zip(
                    [*active_min, *active_max], [*pending_min, *pending_max], strict=True
                )
                for step in cell_copy(src, dst, nib, nib)
            ]
        )
        find = [exists, compare, c.action([c.apply(pc, [copy_bounds], [c.F[1]])], [c.F])]

        commit_steps = []
        for src, dst in zip(pending_name, active_name, strict=True):
            commit_steps += cell_copy(src, dst, name, name)
        for src, dst in zip([*pending_min, *pending_max], [*active_min, *active_max], strict=True):
            commit_steps += cell_copy(src, dst, nib, nib)
        commit = frame_action(commit_steps)

        # A is already range-checked by the guest; preserve its upper lanes.
        def level_from_acc(field: dict[int, str]) -> int:
            decoder = c.table(
                [
                    c.a.rule(c.vals(field), c.setv(field, n), back=[c.A[n]])
                    for n in range(LEVELS + 1)
                ],
                c.vis(c.A, field),
            )
            return c.action([c.chain([pc, c.vals(field)], [(1, decoder)])], [field])

        set_default = level_from_acc(self.default)
        set_level = level_from_acc(self.level)
        reset_level = frame_action(cell_copy(default, level, self.default, self.level))
        # The guest scales differences by 32 before division. Signed
        # 24-bit input coordinates keep every intermediate in a 32-bit word.
        valid = c.action(
            [
                c.chain(
                    [pc, c.vals(c.F), c.vals(word[2])[i : i + 128], word[3][sign]],
                    [(1, c.put("f", 1))],
                )
                for i, sign in ((0, 0), (128, 255))
            ]
            + [c.chain([pc, c.vals(c.F)], [(1, c.put("f", 0))])],
            [c.F, *word[2:]],
        )
        # Reject ten or more consecutive digits even if the CPU's
        # wrapping decimal parser produced an apparently valid value.
        digits = [c.ram[ord(ch)] for ch in "0123456789"]
        overflow = c.action(
            [
                c.chain(
                    [pc, c.vals(c.F), c.Y[y]],
                    [(1, c.put("f", 0))],
                    ahead=[c.vals(c.ram)] * (y - 10) + [digits] * 10,
                )
                for y in range(10, c.RAM)
            ],
            [c.F, c.Y, c.ram],
        )
        return {
            "9": [valid, overflow],
            "0": stage_name,
            "1": [save_word(25)],
            "2": [save_word(33)],
            "3": [load_word(25)],
            "4": [load_word(33)],
            "5": find,
            "6": [commit, set_default, set_level],
            "7": [set_level],
            "8": [reset_level],
        }
