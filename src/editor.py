"""GSUB operations on a process's 8 × 8 bitmap, held in 16 nibble registers."""

from itertools import product
from types import ModuleType


def instructions(c: ModuleType) -> dict[str, list[int]]:
    """Expose a private draft to both the resident shell and user programs."""
    keys = [f"n{i}" for i in range(16)]
    halves = [c.reg[k] for k in keys]
    name = c.reg["pen"]
    # Allocate private registers immediately before this process's RAM.
    # Its first RAM byte also fences off the other process's draft.
    prefix = [d[0] for d in c.draft.values()]
    grow = c.multi({v: [*prefix, v] for v in c.ram.values()}, tag=None)
    allocate = c.action([c.chain([c.pc_all, c.vals(c.ram)], [(1, grow)])], [name, c.ram])
    pen = c.copy("a", "pen", lambda n: n if n in name else 0)
    reset = c.fixed(keys, [(k, c.put(k, 0)) for k in keys])
    digits = {ord(ch): int(ch, 16) for ch in "0123456789ABCDEFabcdef"}
    # Decode RAM[0:16] from a file transfer. When exporting, leave room
    # for the name and its terminator at the start of the write buffer.
    take, put = [], []
    cell = c.g("editOutput")
    for i, half in enumerate(halves):
        src = 1 + len(halves) + i
        take.extend(
            [
                (src, c.move(c.ram, c.send)),
                (i + 1, c.const(half, c.empty)),
                (i + 1, c.read_link),
                (src, c.move(c.send, c.ram)),
                (i + 1, c.sub({c.receive[n]: half[v] for n, v in digits.items()})),
            ]
        )
        # Tag one destination at a time. Reading its corresponding nibble
        # with backtrack keeps the write cursor moving forward through RAM.
        encode = c.table(
            [
                c.a.rule(cell, c.const(cell, c.ram[ord(f"{n:X}")]), back=[v])
                for n, v in half.items()
            ],
            c.vis(cell, half),
        )
        put.extend([(3 + i, c.const(c.ram, cell)), (3 + i, encode)])
    put.append((3 + len(halves), c.setv(c.ram, 0)))
    values = [c.pc_all, *map(c.vals, halves)]
    load = c.action([c.chain(values + [[c.ram[n] for n in digits]] * 16, take)], [*halves, c.ram])
    store = c.action([c.chain([c.pc_all] + [c.vals(c.ram)] * 19, put)], [c.ram])
    upper = [c.reg[k] for k in c.word[1:]]
    signed = c.action(
        [
            c.chain(
                [c.pc_all, c.vals(c.F)],
                [(1, c.put("f", 1))],
                ahead=[low, *[reg[fill] for reg in upper]],
            )
            for low, fill in [(c.vals(c.A)[:8], 0), (c.vals(c.A)[249:], 255)]
        ]
        + [c.chain([c.pc_all, c.vals(c.F)], [(1, c.put("f", 0))])],
        [c.F, c.A, *upper],
    )

    def active(ops):
        return [
            c.action(
                [
                    c.apply(c.pc_all, ops, [c.vals(name)[1:]]),
                    c.apply(c.pc_all, [c.setreg("f", 0)]),
                ],
                [name, c.ram],
            )
        ]

    return {
        "p": active([c.copy("pen", "a"), c.zero_high(), c.setreg("f", 1)]),
        "n": [allocate, pen, reset],
        "e": [allocate, pen, load],
        "w": active([store]),
        "i": [c.flag_if({"a": c.vals(c.A)[1:9], **{k: c.reg[k][0] for k in c.word[1:]}})],
        "j": [signed],
        **{key: active(ops) for key, ops in transforms(c).items()},
    }


def transforms(c: ModuleType) -> dict[str, list[int]]:
    pc, x, y = c.pc_all, c.reg["t"], c.A
    halves = [c.reg[f"n{i}"] for i in range(16)]
    frame = list(map(c.vals, halves))
    # Tag just the participating registers. The same two-nibble lookup
    # then works on adjacent halves of a row or on two distant rows.
    temp = c.field("editHalf", range(16))
    take = c.sub({v: temp[n] for half in halves for n, v in half.items()})
    put = [c.move(temp, d) for d in halves]

    def pair(fn):
        rules = []
        for byte in range(256):
            a, b = divmod(byte, 16)
            hi, lo = divmod(fn(byte), 16)
            rules.append(
                c.chain([temp[a], temp[b]], [(0, c.setv(temp, hi)), (1, c.setv(temp, lo))])
            )
        return c.table(rules, c.vals(temp))

    def apply_pairs(op, pairs, clear=()):
        steps = []
        for i, j in pairs:
            steps.extend(
                [
                    (i + 1, take),
                    (j + 1, take),
                    (i + 1, op),
                    (i + 1, put[i]),
                    (j + 1, put[j]),
                ]
            )
        steps.extend((i + 1, c.setv(halves[i], 0)) for i in clear)
        return [c.action([c.chain([pc, *frame], steps)], halves)]

    def point(on):
        rules = []
        for row, col in product(range(8), repeat=2):
            i = 2 * row + col // 4
            bit = 8 >> (col % 4)
            paint = c.move(temp, temp, lambda v, mask=bit: v | mask if on else v & ~mask)
            rules.append(
                c.chain(
                    [pc, y[row + 1], x[col + 1], *frame],
                    [(3 + i, take), (3 + i, paint), (3 + i, put[i])],
                )
            )
        return [c.action(rules, [y, x, *halves])]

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
        "o": _row(c, halves, temp, take, put),
    }


def _row(c, halves, temp, take, put):
    """Replace row A only when RAM at Y contains exactly eight dots or hashes."""
    pc = c.pc_all
    pixels = [c.field(f"editPixels{i}", map(ord, ".#")) for i in range(2)]
    cells = [pixels[i // 4] for i in range(8)]
    valid = [c.ram[n] for n in pixels[0]]
    select = c.action(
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
    # Each mark filter exposes one group of four bits to the target nibble.
    decode = []
    for src in pixels:
        rules = []
        for n in temp:
            bits = [src[ord("#" if n & mask else ".")] for mask in (8, 4, 2, 1)]
            rules.append(c.a.rule(c.vals(temp), c.setv(temp, n), ahead=bits))
        decode.append(c.table(rules, c.vis(temp, src)))
    rules = []
    for row in range(8):
        steps = []
        for offset, op in enumerate(decode):
            i = 2 * row + offset
            steps.extend([(3 + i, take), (3 + i, op), (3 + i, put[i])])
        rules.append(c.chain([pc, c.F[1], c.A[row + 1], *map(c.vals, halves)], steps))
    write = c.action(rules, [c.F, c.A, *halves])
    restore = c.action(
        [
            c.chain(
                [pc, *map(c.vals, cells)],
                [(1 + i, c.move(cell, c.ram)) for i, cell in enumerate(cells)],
            )
        ],
        pixels,
    )
    return [select, write, restore]
