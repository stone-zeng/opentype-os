"""Pack two bit planes as a color palette or a pair of bitmap masters."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.machine.native import NativeMachine

ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
HEX = "0123456789ABCDEF"


def symbol_lane(cpu: NativeMachine, i: int) -> dict[int, str]:
    """Reuse the DMA symbol lanes between transfers for axis names and decoding."""
    return cpu.field(f"typeDigit{i + 6}", map(ord, ALPHABET))


def store(cpu: NativeMachine) -> list[int]:
    """Write a 29-byte colored draft at RAM[2:31], followed by NUL."""
    ram = cpu.ram
    target = cpu.g("paint.store.target")
    steps = [(3, cpu.setv(ram, ord("!")))]

    # The read filter for each encoded byte sees only its source
    # nibbles. Walk RAM once, without moving back to the draft.
    def append_write(
        first: dict[int, str],
        second: dict[int, str] | None = None,
        odd: bool = False,
        alphabet: str = ALPHABET,
    ) -> None:
        rules = []
        for n, left in first.items():
            if second is None:
                rules.append(
                    cpu.a.rule(target, cpu.const(target, ram[ord(alphabet[n])]), back=[left])
                )
                continue
            for m, right in second.items():
                # Two output bytes pack three nibbles a, b, c as
                # aaaa bb and cccc bb (high bits of b come first).
                index = m * 4 + (n & 3) if odd else n * 4 + (m >> 2)
                rules.append(
                    cpu.a.rule(
                        target, cpu.const(target, ram[ord(ALPHABET[index])]), back=[right, left]
                    )
                )
        encode = cpu.table(rules, cpu.vis(target, first, second or ()))
        cursor = steps[-1][0] + 1
        steps.extend([(cursor, cpu.const(ram, target)), (cursor, encode)])

    for i in range(6):
        append_write(cpu.reg[f"p{i}"], alphabet=HEX)
    for plane in ("n", "h"):
        fields = [cpu.reg[f"{plane}{i}"] for i in range(16)]
        for i in range(0, 15, 3):
            append_write(fields[i], fields[i + 1])
            append_write(fields[i + 1], fields[i + 2], odd=True)
        append_write(fields[15])
    steps.append((32, cpu.setv(ram, 0)))
    write_action = cpu.action([cpu.chain([cpu.pc_all] + [cpu.vals(ram)] * 32, steps)], [ram])
    mode = cpu.reg["colored"]
    variable = cpu.action(
        [
            cpu.chain(
                [cpu.pc_all, [mode[2], mode[3]]] + [cpu.vals(ram)] * 9,
                [(5, cpu.setv(ram, ord("V")))]
                + [(6 + i, cpu.setv(ram, ord("0"))) for i in range(5)],
            )
        ],
        [mode, ram],
    )
    return [write_action, variable]


def load(cpu: NativeMachine) -> list[int]:
    """Load a validated 29-byte colored payload from RAM[0:29]."""
    pc, ram = cpu.pc_all, cpu.ram
    source = [symbol_lane(cpu, i) for i in range(2)]
    digit = cpu.field("typeDigit0", map(ord, HEX + "V"))
    result = cpu.field("paint.load.result", range(16))

    def decode(which: int) -> int:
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
                    cpu.vals(source[0]),
                    [source[1][ord(ch)] for n, ch in enumerate(ALPHABET) if n >> 2 == value],
                ]
            rules.append(cpu.a.rule(cpu.vals(result), cpu.setv(result, value), ahead=ahead))
        return cpu.table(rules, cpu.vis(result, *source))

    decoders = [decode(i) for i in range(3)]
    hex_decode = cpu.table(
        [
            cpu.a.rule(cpu.vals(result), cpu.setv(result, n), ahead=[digit[ord(ch)]])
            for n, ch in enumerate(HEX)
        ]
        + [cpu.a.rule(cpu.vals(result), cpu.setv(result, 0), ahead=[digit[ord("V")]])],
        cpu.vis(result, digit),
    )
    last_decode = cpu.table(
        [
            cpu.a.rule(cpu.vals(result), cpu.setv(result, n), ahead=[source[0][ord(ALPHABET[n])]])
            for n in range(16)
        ],
        cpu.vis(result, source[0]),
    )
    steps = []

    def read_one(register: str, offset: int, field: dict[int, str], conversion: int) -> int:
        dest = cpu.reg[register]
        return cpu.action(
            [
                cpu.chain(
                    [pc, cpu.vals(dest)] + [cpu.vals(ram)] * (offset + 1),
                    [
                        (2 + offset, cpu.move(ram, field)),
                        (1, cpu.const(dest, result[0])),
                        (1, conversion),
                        (1, cpu.move(result, dest)),
                        (2 + offset, cpu.move(field, ram)),
                    ],
                )
            ],
            [dest, ram],
        )

    steps.extend(read_one(f"p{i}", 1 + i, digit, hex_decode) for i in range(6))
    for plane, base in (("n", 7), ("h", 18)):
        for group in range(5):
            fields = [cpu.reg[f"{plane}{3 * group + i}"] for i in range(3)]
            offset = base + 2 * group
            actions = [
                (4 + offset, cpu.move(ram, source[0])),
                (5 + offset, cpu.move(ram, source[1])),
            ]
            for i, field in enumerate(fields):
                actions += [
                    (1 + i, cpu.const(field, result[0])),
                    (1 + i, decoders[i]),
                    (1 + i, cpu.move(result, field)),
                ]
            actions += [
                (4 + offset, cpu.move(source[0], ram)),
                (5 + offset, cpu.move(source[1], ram)),
            ]
            steps.append(
                cpu.action(
                    [
                        cpu.chain(
                            [pc, *map(cpu.vals, fields)] + [cpu.vals(ram)] * (offset + 2), actions
                        )
                    ],
                    [*fields, ram],
                )
            )
        steps.append(read_one(f"{plane}15", base + 10, source[0], last_decode))
    mode = cpu.reg["colored"]
    steps.append(
        cpu.action(
            [
                cpu.chain(
                    [pc, cpu.vals(mode)],
                    [(1, cpu.setv(mode, 2))],
                    ahead=[cpu.vals(ram), ram[ord("V")]],
                ),
                cpu.chain([pc, cpu.vals(mode)], [(1, cpu.setv(mode, 1))]),
            ],
            [mode, ram],
        )
    )
    return steps
