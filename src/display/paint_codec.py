"""Pack two bit planes as a color palette or a pair of bitmap masters."""

from types import ModuleType

ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
HEX = "0123456789ABCDEF"


def symbol_lane(c: ModuleType, i: int) -> dict[int, str]:
    """Reuse the DMA symbol lanes between transfers for axis names and decoding."""
    return c.field(f"typeDigit{i + 6}", map(ord, ALPHABET))


def store(c: ModuleType) -> list[int]:
    """Write a 29-byte colored draft at RAM[2:31], followed by NUL."""
    ram = c.ram
    target = c.g("paint.store.target")
    steps = [(3, c.setv(ram, ord("!")))]

    # The read filter for each encoded byte sees only its source
    # nibbles. Walk RAM once, without moving back to the draft.
    def write(first, second=None, odd=False, alphabet=ALPHABET):
        rules = []
        for n, left in first.items():
            if second is None:
                rules.append(c.a.rule(target, c.const(target, ram[ord(alphabet[n])]), back=[left]))
                continue
            for m, right in second.items():
                # Two output bytes pack three nibbles a, b, c as
                # aaaa bb and cccc bb (high bits of b come first).
                index = m * 4 + (n & 3) if odd else n * 4 + (m >> 2)
                rules.append(
                    c.a.rule(target, c.const(target, ram[ord(ALPHABET[index])]), back=[right, left])
                )
        encode = c.table(rules, c.vis(target, first, second or ()))
        cursor = steps[-1][0] + 1
        steps.extend([(cursor, c.const(ram, target)), (cursor, encode)])

    for i in range(6):
        write(c.reg[f"p{i}"], alphabet=HEX)
    for plane in ("n", "h"):
        fields = [c.reg[f"{plane}{i}"] for i in range(16)]
        for i in range(0, 15, 3):
            write(fields[i], fields[i + 1])
            write(fields[i + 1], fields[i + 2], odd=True)
        write(fields[15])
    steps.append((32, c.setv(ram, 0)))
    write = c.action([c.chain([c.pc_all] + [c.vals(ram)] * 32, steps)], [ram])
    mode = c.reg["colored"]
    variable = c.action(
        [
            c.chain(
                [c.pc_all, [mode[2], mode[3]]] + [c.vals(ram)] * 9,
                [(5, c.setv(ram, ord("V")))] + [(6 + i, c.setv(ram, ord("0"))) for i in range(5)],
            )
        ],
        [mode, ram],
    )
    return [write, variable]


def load(c: ModuleType) -> list[int]:
    """Load a validated 29-byte colored payload from RAM[0:29]."""
    pc, ram = c.pc_all, c.ram
    source = [symbol_lane(c, i) for i in range(2)]
    digit = c.field("typeDigit0", map(ord, HEX + "V"))
    result = c.field("paint.load.result", range(16))

    def decode(which):
        rules = []
        for value in result:
            if which == 0:
                ahead = [[source[0][ord(ch)] for n, ch in enumerate(ALPHABET) if n >> 2 == value]]
            elif which == 1:
                ahead = [
                    [source[0][ord(ch)] for n, ch in enumerate(ALPHABET) if n & 3 == value >> 2],
                    [source[1][ord(ch)] for n, ch in enumerate(ALPHABET) if n & 3 == value & 3],
                ]
            else:
                ahead = [
                    c.vals(source[0]),
                    [source[1][ord(ch)] for n, ch in enumerate(ALPHABET) if n >> 2 == value],
                ]
            rules.append(c.a.rule(c.vals(result), c.setv(result, value), ahead=ahead))
        return c.table(rules, c.vis(result, *source))

    decoders = [decode(i) for i in range(3)]
    hex_decode = c.table(
        [
            c.a.rule(c.vals(result), c.setv(result, n), ahead=[digit[ord(ch)]])
            for n, ch in enumerate(HEX)
        ]
        + [c.a.rule(c.vals(result), c.setv(result, 0), ahead=[digit[ord("V")]])],
        c.vis(result, digit),
    )
    last_decode = c.table(
        [
            c.a.rule(c.vals(result), c.setv(result, n), ahead=[source[0][ord(ALPHABET[n])]])
            for n in range(16)
        ],
        c.vis(result, source[0]),
    )
    steps = []

    def read_one(register, offset, field, conversion):
        dest = c.reg[register]
        return c.action(
            [
                c.chain(
                    [pc, c.vals(dest)] + [c.vals(ram)] * (offset + 1),
                    [
                        (2 + offset, c.move(ram, field)),
                        (1, c.const(dest, result[0])),
                        (1, conversion),
                        (1, c.move(result, dest)),
                        (2 + offset, c.move(field, ram)),
                    ],
                )
            ],
            [dest, ram],
        )

    for i in range(6):
        steps.append(read_one(f"p{i}", 1 + i, digit, hex_decode))
    for plane, base in (("n", 7), ("h", 18)):
        for group in range(5):
            fields = [c.reg[f"{plane}{3 * group + i}"] for i in range(3)]
            offset = base + 2 * group
            actions = [(4 + offset, c.move(ram, source[0])), (5 + offset, c.move(ram, source[1]))]
            for i, field in enumerate(fields):
                actions += [
                    (1 + i, c.const(field, result[0])),
                    (1 + i, decoders[i]),
                    (1 + i, c.move(result, field)),
                ]
            actions += [(4 + offset, c.move(source[0], ram)), (5 + offset, c.move(source[1], ram))]
            steps.append(
                c.action(
                    [c.chain([pc, *map(c.vals, fields)] + [c.vals(ram)] * (offset + 2), actions)],
                    [*fields, ram],
                )
            )
        steps.append(read_one(f"{plane}15", base + 10, source[0], last_decode))
    mode = c.reg["colored"]
    steps.append(
        c.action(
            [
                c.chain(
                    [pc, c.vals(mode)], [(1, c.setv(mode, 2))], ahead=[c.vals(ram), ram[ord("V")]]
                ),
                c.chain([pc, c.vals(mode)], [(1, c.setv(mode, 1))]),
            ],
            [mode, ram],
        )
    )
    return steps
