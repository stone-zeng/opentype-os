"""Terminal operations for hexadecimal Unicode scalar input and output."""

from string import hexdigits
from types import ModuleType

from .dma import BitmapDMA
from .paint_codec import HEX


def names(c: ModuleType, dma: BitmapDMA) -> tuple[int, int]:
    """Format a scalar in RAM or compare it with a selected disk header."""
    # W saved the parser's three scalar bytes in the private word. Both
    # operations use the same uppercase digits and plane-dependent width.
    low, middle, plane = (c.reg[k] for k in c.private[1:])
    widths = ([plane[16]], c.vals(plane)[1:16], [plane[0]])
    alphabet = list(map(ord, HEX))
    writes, checks = [], []
    for i, lane in enumerate(dma.lanes[:6]):
        byte = (plane, middle, low)[i // 2]
        glyphs = c.vals(byte)
        values = [glyphs[n * 16 : (n + 1) * 16] if i % 2 == 0 else glyphs[n::16] for n in range(16)]
        writes.append(
            c.table(
                [
                    c.a.rule(c.empty, c.const(c.empty, c.ram[ch]), back=[group])
                    for ch, group in zip(alphabet, values, strict=True)
                ],
                c.vis(c.empty, byte),
            )
        )
        # Borrow the six bitmap DMA digit lanes within this instruction.
        # A mismatched digit clears F. Later comparisons then do nothing.
        checks.append(
            c.table(
                [
                    c.chain([c.F[1]], [], ahead=[group, lane[ch]])
                    for ch, group in zip(alphabet, values, strict=True)
                ]
                + [c.apply(c.F[1], [c.put("f", 0)])],
                c.vis(c.F, byte, lane),
            )
        )

    # The guest appends the target after the NUL and uses the VFS writer.
    store = []
    for skip, planes in enumerate(widths):
        end = 8 - skip
        effects = [
            (1, c.put("y", end)),
            (2, c.put("s", 0)),
            (4, c.setv(c.ram, ord("U"))),
            (5, c.setv(c.ram, ord("+"))),
        ]
        for j, write in enumerate(writes[skip:], 6):
            effects.extend([(j, c.const(c.ram, c.empty)), (j, write)])
        effects.append((4 + end, c.setv(c.ram, 0)))
        store.append(
            c.chain(
                [c.pc_all, c.vals(c.Y), c.vals(c.reg["s"]), planes] + [c.vals(c.ram)] * (end + 1),
                effects,
            )
        )
    format_name = c.action(store, [c.Y, c.reg["s"], plane, c.ram])

    # Compare all digits in one transfer. The shell probes banks and
    # checks directory and file type, keeping the chr input intact.
    compare = []
    for bank, slot in c.slots.items():
        restore = dma.untag_digits[bank]
        digits = [slot[n] for n in alphabet]
        match = []
        for skip, planes in enumerate(widths):
            inputs = [c.pc_all, c.vals(c.F), planes, slot[ord("U")], slot[ord("+")]]
            effects = [(1, c.put("f", 1)), *enumerate(dma.tag_digits[skip:6], 5)]
            effects.extend((1, check) for check in checks[skip:])
            effects.extend((j, restore) for j in range(5, 11 - skip))
            match.append(c.chain(inputs + [digits] * (6 - skip), effects, ahead=[slot[0]]))
        probe = c.action(match, [c.F, plane, slot])
        compare.append(c.apply(c.pc_all, [probe], [c.B[bank]]))
    return format_name, c.action(compare, [c.B])


def instructions(c: ModuleType, dma: BitmapDMA) -> dict[str, list[int]]:
    pc, acc, flag = c.pc_all, c.A, c.F
    # A holds the current input byte. Accumulate up to six hex digits in
    # the remaining three lanes of the same 32-bit word, low byte first.
    low, middle, high = (c.reg[k] for k in c.word[1:])
    digits = {ord(ch): int(ch, 16) for ch in hexdigits}

    def shift(src, dst, values):
        """Shift dst left by a nibble and fill it from the preceding lane."""
        return c.table(
            [
                c.a.rule(
                    c.vals(dst),
                    c.move(dst, dst, lambda n, d=d: ((n << 4) | d) & 255),
                    back=[[src[n] for n, value in values.items() if value == d]],
                )
                for d in range(16)
            ],
            c.vis(src, dst),
        )

    carry = {n: n >> 4 for n in low}
    append = c.fixed(
        "zjk",
        [
            ("k", shift(middle, high, carry)),
            ("j", shift(low, middle, carry)),
            ("z", shift(acc, low, digits)),
        ],
    )
    # A load here must leave the three accumulator lanes intact.
    read = c.peek_ram()
    advance = c.mutate("y", lambda n: min(n + 1, c.RAM - 1))
    reject = c.setreg("f", 0)
    plus = c.action(
        [c.apply(pc, [advance, read], [acc[ord("+")]]), c.apply(pc, [reject])],
        [acc],
    )
    prefix = c.action([c.apply(pc, [advance, read, plus], [[acc[ord(ch)] for ch in "Uu"]])], [acc])
    consume = c.apply(pc, [append, advance, read], [flag[1], [acc[n] for n in digits]])
    first = c.action([consume, c.apply(pc, [reject])], [flag, acc])
    more = c.action([consume], [flag, acc])

    # Require a complete token. Only plane zero has a surrogate range.
    end = [acc[0], acc[ord(" ")]]
    validate = c.action(
        [
            c.apply(pc, [reject], [flag[1], end, c.vals(middle)[0xD8:0xE0], high[0]]),
            c.apply(pc, [], [flag[1], end, c.vals(middle), c.vals(high)[:0x11]]),
            c.apply(pc, [reject]),
        ],
        [flag, acc, middle, high],
    )
    parse = [c.zero_high(), c.setreg("f", 1), read, prefix, first, *([more] * 5), validate]

    # The original cmap covers printable ASCII. Keep control codes and
    # missing glyphs out of the terminal's internal control stream.
    emit = c.send_byte("z", c.shown)
    missing = c.action([c.chain([pc, c.blank], [(1, c.const(c.blank, c.missing_char))])], [c.blank])
    display = c.action(
        [
            c.apply(pc, [emit], [[low[n] for n in c.cmap], middle[0], high[0]]),
            c.apply(pc, [missing]),
        ],
        [low, middle, high],
    )
    print_scalar = c.action([c.apply(pc, [c.output_guard(), display], [flag[1]])], [flag])

    # Reuse the terminal's hexadecimal byte cells for both pairs of digits.
    expand = c.multi(
        {c.blank: [c.shown[ord("U")], c.shown[ord("+")], c.hexout[0], c.blank]}, tag=None
    )
    header = c.action([c.chain([pc, c.blank], [(1, expand)])], [c.blank])
    format_name, compare = names(c, dma)
    return {
        "O": [c.output_guard(), header, c.send_byte("a", c.hexout)],
        "V": parse,
        "U": [*parse, print_scalar],
        "K": [format_name],
        "k": [reject, compare],
        "I": [c.output_guard(), display],
        "N": [c.output_guard(), missing],
    }
