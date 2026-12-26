"""GSUB operations on one or two bit planes of a process’s 8 × 8 draft."""

from collections.abc import Callable, Iterable, Sequence
from itertools import product
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.machine.native import NativeMachine
    from src.machine.native.core import GlyphField

from src.display.bitmap import codec, transfer


def instructions(cpu: NativeMachine) -> dict[str, list[int]]:
    """Expose a private draft to both the resident shell and user programs."""
    keys = [f"n{i}" for i in range(16)]
    halves = [cpu.reg[k] for k in keys]
    name = cpu.reg["pen"]
    # Allocate private registers immediately before this process's RAM.
    # Its first RAM byte also fences off the other process's draft.
    mode = cpu.reg["colored"]
    prefix = [name[0], *[half[0] for half in halves], mode[0]]
    grow = cpu.multi({v: [*prefix, v] for v in cpu.ram.values()}, tag=None)
    allocate = cpu.action(
        [cpu.chain([cpu.pc_all, cpu.vals(cpu.ram)], [(1, grow)])], [name, cpu.ram]
    )
    pen = cpu.copy("a", "pen", lambda n: n if n in name else 0)
    # Keep blank and imported monochrome drafts compact. Grow a second
    # plane on first use by the palette or a two-plane editing operation.
    high = [cpu.reg[f"h{i}"] for i in range(16)]
    extra = [*high, *(cpu.reg[f"p{i}"] for i in range(6))]
    grow_planes = cpu.multi({mode[0]: [*[d[0] for d in extra], mode[0]]}, tag=None)
    expand = cpu.action(
        [cpu.chain([cpu.pc_all, mode[0]], [(1, grow_planes)])], [high[0], mode, cpu.ram]
    )
    clear_high = cpu.action(
        [
            cpu.chain(
                [cpu.pc_all, *map(cpu.vals, high)],
                [(i + 1, cpu.setv(d, 0)) for i, d in enumerate(high)],
            )
        ],
        [*high, cpu.ram],
    )
    reset = cpu.fixed(keys, [(k, cpu.put(k, 0)) for k in keys])
    digits = {ord(ch): int(ch, 16) for ch in "0123456789ABCDEFabcdef"}
    # Decode RAM[0:16] from a file transfer. When exporting, leave room
    # for the name and its terminator at the start of the write buffer.
    take, put = [], []
    cell = cpu.g("editOutput")
    for i, half in enumerate(halves):
        src = 1 + len(halves) + i
        take.extend(
            [
                (src, cpu.move(cpu.ram, cpu.send)),
                (i + 1, cpu.const(half, cpu.empty)),
                (i + 1, cpu.read_link),
                (src, cpu.move(cpu.send, cpu.ram)),
                (i + 1, cpu.sub({cpu.receive[n]: half[v] for n, v in digits.items()})),
            ]
        )
        # Tag one destination at a time. Reading its corresponding nibble
        # with backtrack keeps the write cursor moving forward through RAM.
        encode = cpu.table(
            [
                cpu.a.rule(cell, cpu.const(cell, cpu.ram[ord(f"{n:X}")]), back=[v])
                for n, v in half.items()
            ],
            cpu.vis(cell, half),
        )
        put.extend([(3 + i, cpu.const(cpu.ram, cell)), (3 + i, encode)])
    put.append((3 + len(halves), cpu.setv(cpu.ram, 0)))
    values = [cpu.pc_all, *map(cpu.vals, halves)]
    load = cpu.action(
        [cpu.chain(values + [[cpu.ram[n] for n in digits]] * 16, take)], [*halves, cpu.ram]
    )
    store = cpu.action([cpu.chain([cpu.pc_all] + [cpu.vals(cpu.ram)] * 19, put)], [cpu.ram])
    upper = [cpu.reg[k] for k in cpu.word[1:]]
    signed = cpu.action(
        [
            cpu.chain(
                [cpu.pc_all, cpu.vals(cpu.F)],
                [(1, cpu.put("f", 1))],
                ahead=[low, *[reg[fill] for reg in upper]],
            )
            for low, fill in [(cpu.vals(cpu.A)[:8], 0), (cpu.vals(cpu.A)[249:], 255)]
        ]
        + [cpu.chain([cpu.pc_all, cpu.vals(cpu.F)], [(1, cpu.put("f", 0))])],
        [cpu.F, cpu.A, *upper],
    )

    def active(ops: list[int]) -> list[int]:
        return [
            cpu.action(
                [
                    cpu.apply(cpu.pc_all, ops, [cpu.vals(name)[1:]]),
                    cpu.apply(cpu.pc_all, [cpu.setreg("f", 0)]),
                ],
                [name, cpu.ram],
            )
        ]

    monochrome = [clear_high, cpu.setreg("colored", 0)]
    choose_load = cpu.action(
        [
            cpu.apply(cpu.pc_all, [expand, *codec.load(cpu)], transfer.pattern(cpu.ram)),
            cpu.apply(cpu.pc_all, [*monochrome, load]),
        ],
        [cpu.ram],
    )
    choose_store = cpu.action(
        [
            cpu.apply(
                cpu.pc_all, [cpu.setreg("length", 29), *codec.store(cpu)], [cpu.vals(mode)[1:]]
            ),
            cpu.apply(cpu.pc_all, [cpu.setreg("length", 16), store]),
        ],
        [mode],
    )
    palette = [
        cpu.copy(
            f"aux{i}", f"p{2 * i + part}", lambda n, part=part: n >> 4 if part == 0 else n & 15
        )
        for i in range(3)
        for part in range(2)
    ]
    set_palette = cpu.action(
        [
            cpu.apply(
                cpu.pc_all,
                [expand, *palette, cpu.setreg("colored", 1), cpu.setreg("f", 1)],
                [[mode[0], mode[1]]],
            ),
            cpu.apply(cpu.pc_all, [cpu.setreg("f", 0)]),
        ],
        [mode],
    )
    duplicate = [
        cpu.copy_word(keys[i : i + 4], [f"h{j}" for j in range(i, i + 4)]) for i in range(0, 16, 4)
    ]
    select_master = cpu.action(
        [
            cpu.apply(
                cpu.pc_all,
                [expand, *duplicate, cpu.setreg("colored", n + 1), cpu.setreg("f", 1)],
                [cpu.A[n], *[r[0] for r in upper], mode[0]],
            )
            for n in (1, 2)
        ]
        + [
            cpu.apply(
                cpu.pc_all,
                [cpu.setreg("colored", n + 1), cpu.setreg("f", 1)],
                [cpu.A[n], *[r[0] for r in upper], [mode[2], mode[3]]],
            )
            for n in (1, 2)
        ]
        + [cpu.apply(cpu.pc_all, [cpu.setreg("f", 0)])],
        [cpu.A, *upper, mode],
    )

    return {
        "p": active([cpu.copy("pen", "a"), cpu.zero_high(), cpu.setreg("f", 1)]),
        "n": [allocate, pen, reset, *monochrome],
        "e": [allocate, pen, choose_load],
        "w": active([choose_store]),
        "a": active([set_palette]),
        "m": active([select_master]),
        "i": [cpu.flag_if({"a": cpu.vals(cpu.A)[1:9], **{k: cpu.reg[k][0] for k in cpu.word[1:]}})],
        "j": [signed],
        **{key: active([expand, *ops]) for key, ops in transforms(cpu).items()},
    }


def transforms(cpu: NativeMachine) -> dict[str, list[int]]:
    pc, x, y = cpu.pc_all, cpu.reg["t"], cpu.A
    halves = [cpu.reg[f"{plane}{i}"] for plane in "nh" for i in range(16)]
    frame = list(map(cpu.vals, halves))
    # Tag just the participating registers. The same two-nibble lookup
    # then works on adjacent halves of a row or on two distant rows.
    temp = cpu.field("editHalf", range(16))
    take = cpu.sub({v: temp[n] for half in halves for n, v in half.items()})
    put = [cpu.move(temp, d) for d in halves]

    def pair(fn: Callable[[int], int]) -> int:
        rules = []
        for byte in range(256):
            a, b = divmod(byte, 16)
            hi, lo = divmod(fn(byte), 16)
            rules.append(
                cpu.chain([temp[a], temp[b]], [(0, cpu.setv(temp, hi)), (1, cpu.setv(temp, lo))])
            )
        return cpu.table(rules, cpu.vals(temp))

    def apply_pairs(
        op: int, pairs: Iterable[tuple[int, int]], clear: Iterable[int] = ()
    ) -> list[int]:
        pairs, clear = list(pairs), list(clear)
        result = []
        for plane in (0, 16):
            steps = []
            for left, right in pairs:
                i, j = left + plane, right + plane
                steps.extend(
                    [
                        (i + 1, take),
                        (j + 1, take),
                        (i + 1, op),
                        (i + 1, put[i]),
                        (j + 1, put[j]),
                    ]
                )
            steps.extend((i + plane + 1, cpu.setv(halves[i + plane], 0)) for i in clear)
            run = cpu.action([cpu.chain([pc, *frame], steps)], halves)
            mode = cpu.reg["colored"]
            allowed = [mode[n] for n in ((0, 1, 2) if plane == 0 else (0, 1, 3))]
            result.append(cpu.action([cpu.apply(pc, [run], [allowed])], [mode]))
        return result

    def point(on: bool) -> list[int]:
        rules = []
        for row, col in product(range(8), repeat=2):
            i = 2 * row + col // 4
            bit = 8 >> (col % 4)
            paint = cpu.move(temp, temp, lambda v, mask=bit: v | mask if on else v & ~mask)
            clear = cpu.move(temp, temp, lambda v, mask=bit: v & ~mask)
            for mode_values, steps in (
                ((0, 1, 2), [(3 + i, take), (3 + i, paint), (3 + i, put[i])]),
                ((0, 1), [(19 + i, take), (19 + i, clear), (19 + i, put[16 + i])]),
                ((3,), [(19 + i, take), (19 + i, paint), (19 + i, put[16 + i])]),
            ):
                rules.append(
                    cpu.chain(
                        [
                            pc,
                            y[row + 1],
                            x[col + 1],
                            *frame,
                            [cpu.reg["colored"][n] for n in mode_values],
                        ],
                        steps,
                    )
                )
        # Low and high updates need separate passes when color mode is active.
        return [
            cpu.action(rules[part::3], [y, x, *halves, cpu.reg["colored"]]) for part in range(3)
        ]

    rows = [(i, i + 1) for i in range(0, 16, 2)]
    mirror = [(i, i ^ 14) for i in range(8)]
    # Propagate the discarded edge through the bitmap, then blank it.
    # Reversing the order of the same swaps shifts down instead of up.
    slide = [(i, i + 2) for i in range(14)]
    swap = pair(lambda v: (v & 15) << 4 | v >> 4)
    return {
        "x": apply_pairs(pair(lambda v: int(f"{v:08b}"[::-1], 2)), rows),
        "y": apply_pairs(swap, mirror),
        "l": apply_pairs(pair(lambda v: (v << 1) & 255), rows),
        "r": apply_pairs(pair(lambda v: v >> 1), rows),
        "u": apply_pairs(swap, slide, (14, 15)),
        "d": apply_pairs(swap, reversed(slide), (0, 1)),
        "s": point(True),
        "c": point(False),
        "o": _row(cpu, halves, temp, take, put),
    }


def _row(
    c: NativeMachine, halves: Sequence[GlyphField], temp: GlyphField, take: int, put: Sequence[int]
) -> list[int]:
    """Replace row A with eight validated monochrome or color pixels."""
    pc = c.pc_all
    pixels = [c.field(f"editPixels{i}", map(ord, ".#123")) for i in range(2)]
    cells = [pixels[i // 4] for i in range(8)]

    def select_chars(chars: str) -> int:
        valid = [c.ram[ord(ch)] for ch in chars]
        return c.action(
            [
                c.chain(
                    [pc, c.vals(c.F), c.vals(c.A)[1:9], c.Y[y]] + [c.vals(c.ram)] * y + [valid] * 8,
                    [(1, c.put("f", 1))]
                    + [(4 + y + i, c.move(c.ram, cell)) for i, cell in enumerate(cells)],
                    ahead=[c.ram[0]],
                )
                for y in range(c.RAM - 8)
            ]
            + [c.chain([pc, c.vals(c.F)], [(1, c.put("f", 0))])],
            [c.F, c.A, c.Y, c.ram],
        )

    select = c.action(
        [
            c.apply(pc, [select_chars(".#123")], [c.reg["colored"][1]]),
            c.apply(pc, [select_chars(".#")]),
        ],
        [c.reg["colored"]],
    )
    # Each mark filter exposes one group of four bits to the target nibble.
    decode = []
    for plane in (0, 1):
        for src in pixels:
            rules = []
            on = "#13" if plane == 0 else "23"
            for n in temp:
                bits = [
                    [src[ord(ch)] for ch in ".#123" if bool(n & mask) == (ch in on)]
                    for mask in (8, 4, 2, 1)
                ]
                rules.append(c.a.rule(c.vals(temp), c.setv(temp, n), ahead=bits))
            decode.append(c.table(rules, c.vis(temp, src)))
    writes = []
    mode = c.reg["colored"]
    for plane, source, modes in ((0, 0, (0, 1, 2)), (1, 1, (1,)), (1, 0, (3,))):
        rules = []
        for row in range(8):
            steps = []
            for offset in range(2):
                i = 16 * plane + 2 * row + offset
                steps.extend([(3 + i, take), (3 + i, decode[2 * source + offset]), (3 + i, put[i])])
            rules.append(
                c.chain(
                    [pc, c.F[1], c.A[row + 1], *map(c.vals, halves), [mode[n] for n in modes]],
                    steps,
                )
            )
        writes.append(c.action(rules, [c.F, c.A, *halves, mode]))
    restore = c.action(
        [
            c.chain(
                [pc, *map(c.vals, cells)],
                [(1 + i, c.move(cell, c.ram)) for i, cell in enumerate(cells)],
            )
        ],
        pixels,
    )
    return [select, *writes, restore]
