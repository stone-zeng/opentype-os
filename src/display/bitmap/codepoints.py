"""Terminal operations for hexadecimal Unicode scalar input and output."""

from string import hexdigits
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.machine.native import NativeMachine

from src.display.bitmap.codec import HEX
from src.display.bitmap.dma import BitmapDMA


def names(cpu: NativeMachine, dma: BitmapDMA) -> tuple[int, int]:
    """Format a scalar in RAM or compare it with a selected disk header."""
    # W saved the parser's three scalar bytes in the private word. Both
    # operations use the same uppercase digits and plane-dependent width.
    low, middle, plane = (cpu.reg[k] for k in cpu.private[1:])
    widths = ([plane[16]], cpu.vals(plane)[1:16], [plane[0]])
    alphabet = list(map(ord, HEX))
    writes, checks = [], []
    for i, lane in enumerate(dma.lanes[:6]):
        byte = (plane, middle, low)[i // 2]
        glyphs = cpu.vals(byte)
        values = [glyphs[n * 16 : (n + 1) * 16] if i % 2 == 0 else glyphs[n::16] for n in range(16)]
        writes.append(
            cpu.table(
                [
                    cpu.a.rule(cpu.empty, cpu.const(cpu.empty, cpu.ram[ch]), back=[group])
                    for ch, group in zip(alphabet, values, strict=True)
                ],
                cpu.vis(cpu.empty, byte),
            )
        )
        # Borrow the six bitmap DMA digit lanes within this instruction.
        # A mismatched digit clears F. Later comparisons then do nothing.
        checks.append(
            cpu.table(
                [
                    cpu.chain([cpu.F[1]], [], ahead=[group, lane[ch]])
                    for ch, group in zip(alphabet, values, strict=True)
                ]
                + [cpu.apply(cpu.F[1], [cpu.put("f", 0)])],
                cpu.vis(cpu.F, byte, lane),
            )
        )

    # The guest appends the target after the NUL and uses the VFS writer.
    store = []
    for skip, planes in enumerate(widths):
        end = 8 - skip
        effects = [
            (1, cpu.put("y", end)),
            (2, cpu.put("s", 0)),
            (4, cpu.setv(cpu.ram, ord("U"))),
            (5, cpu.setv(cpu.ram, ord("+"))),
        ]
        for j, write in enumerate(writes[skip:], 6):
            effects.extend([(j, cpu.const(cpu.ram, cpu.empty)), (j, write)])
        effects.append((4 + end, cpu.setv(cpu.ram, 0)))
        store.append(
            cpu.chain(
                [cpu.pc_all, cpu.vals(cpu.Y), cpu.vals(cpu.reg["s"]), planes]
                + [cpu.vals(cpu.ram)] * (end + 1),
                effects,
            )
        )
    format_name = cpu.action(store, [cpu.Y, cpu.reg["s"], plane, cpu.ram])

    # Compare all digits in one transfer. The shell probes banks and
    # checks directory and file type, keeping the chr input intact.
    compare = []
    for bank, slot in cpu.slots.items():
        restore = dma.untag_digits[bank]
        digits = [slot[n] for n in alphabet]
        match = []
        for skip, planes in enumerate(widths):
            inputs = [cpu.pc_all, cpu.vals(cpu.F), planes, slot[ord("U")], slot[ord("+")]]
            effects = [(1, cpu.put("f", 1)), *enumerate(dma.tag_digits[skip:6], 5)]
            effects.extend((1, check) for check in checks[skip:])
            effects.extend((j, restore) for j in range(5, 11 - skip))
            match.append(cpu.chain(inputs + [digits] * (6 - skip), effects, ahead=[slot[0]]))
        probe = cpu.action(match, [cpu.F, plane, slot])
        compare.append(cpu.apply(cpu.pc_all, [probe], [cpu.B[bank]]))
    return format_name, cpu.action(compare, [cpu.B])


def instructions(cpu: NativeMachine, dma: BitmapDMA) -> dict[str, list[int]]:
    pc, acc, flag = cpu.pc_all, cpu.A, cpu.F
    # A holds the current input byte. Accumulate up to six hex digits in
    # the remaining three lanes of the same 32-bit word, low byte first.
    low, middle, high = (cpu.reg[k] for k in cpu.word[1:])
    digits = {ord(ch): int(ch, 16) for ch in hexdigits}

    def shift(src: dict[int, str], dst: dict[int, str], values: dict[int, int]) -> int:
        """Shift dst left by a nibble and fill it from the preceding lane."""
        return cpu.table(
            [
                cpu.a.rule(
                    cpu.vals(dst),
                    cpu.move(dst, dst, lambda n, d=d: ((n << 4) | d) & 255),
                    back=[[src[n] for n, value in values.items() if value == d]],
                )
                for d in range(16)
            ],
            cpu.vis(src, dst),
        )

    carry = {n: n >> 4 for n in low}
    append = cpu.fixed(
        "zjk",
        [
            ("k", shift(middle, high, carry)),
            ("j", shift(low, middle, carry)),
            ("z", shift(acc, low, digits)),
        ],
    )
    # A load here must leave the three accumulator lanes intact.
    read = cpu.peek_ram()
    advance = cpu.mutate("y", lambda n: min(n + 1, cpu.RAM - 1))
    reject = cpu.setreg("f", 0)
    plus = cpu.action(
        [cpu.apply(pc, [advance, read], [acc[ord("+")]]), cpu.apply(pc, [reject])],
        [acc],
    )
    prefix = cpu.action(
        [cpu.apply(pc, [advance, read, plus], [[acc[ord(ch)] for ch in "Uu"]])], [acc]
    )
    consume = cpu.apply(pc, [append, advance, read], [flag[1], [acc[n] for n in digits]])
    first = cpu.action([consume, cpu.apply(pc, [reject])], [flag, acc])
    more = cpu.action([consume], [flag, acc])

    # Require a complete token. Only plane zero has a surrogate range.
    end = [acc[0], acc[ord(" ")]]
    validate = cpu.action(
        [
            cpu.apply(pc, [reject], [flag[1], end, cpu.vals(middle)[0xD8:0xE0], high[0]]),
            cpu.apply(pc, [], [flag[1], end, cpu.vals(middle), cpu.vals(high)[:0x11]]),
            cpu.apply(pc, [reject]),
        ],
        [flag, acc, middle, high],
    )
    parse = [cpu.zero_high(), cpu.setreg("f", 1), read, prefix, first, *([more] * 5), validate]

    # The original cmap covers printable ASCII. Keep control codes and
    # missing glyphs out of the terminal's internal control stream.
    emit = cpu.send_byte("z", cpu.shown)
    missing = cpu.action(
        [cpu.chain([pc, cpu.blank], [(1, cpu.const(cpu.blank, cpu.missing_char))])], [cpu.blank]
    )
    display = cpu.action(
        [
            cpu.apply(pc, [emit], [[low[n] for n in cpu.cmap], middle[0], high[0]]),
            cpu.apply(pc, [missing]),
        ],
        [low, middle, high],
    )
    print_scalar = cpu.action([cpu.apply(pc, [cpu.output_guard(), display], [flag[1]])], [flag])

    # Reuse the terminal's hexadecimal byte cells for both pairs of digits.
    expand = cpu.multi(
        {cpu.blank: [cpu.shown[ord("U")], cpu.shown[ord("+")], cpu.hexout[0], cpu.blank]}, tag=None
    )
    header = cpu.action([cpu.chain([pc, cpu.blank], [(1, expand)])], [cpu.blank])
    format_name, compare = names(cpu, dma)
    return {
        "O": [cpu.output_guard(), header, cpu.send_byte("a", cpu.hexout)],
        "V": parse,
        "U": [*parse, print_scalar],
        "K": [format_name],
        "k": [reject, compare],
        "I": [cpu.output_guard(), display],
        "N": [cpu.output_guard(), missing],
    }
