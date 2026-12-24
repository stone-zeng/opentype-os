"""Terminal operations for hexadecimal Unicode scalar input and output."""

from string import hexdigits
from types import ModuleType


def instructions(c: ModuleType) -> dict[str, list[int]]:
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
    return {
        "O": [c.output_guard(), header, c.send_byte("a", c.hexout)],
        "V": parse,
        "U": [*parse, print_scalar],
    }
