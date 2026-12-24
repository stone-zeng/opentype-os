"""Reed–Solomon parity for the QR byte stream, evaluated by GSUB."""

from types import ModuleType

from .format import CAPACITY, DATA, ECC, GENERATOR, multiply


def pack(c: ModuleType, start: str, payload: dict[int, str], data: dict[int, str]) -> None:
    """Pack a marked, nonempty ASCII payload into one QR byte-mode block.

    The marker is followed by between one and CAPACITY payload glyphs, or
    there is no payload at all. Unrelated glyphs must have distinct names.
    """
    lengths = c.field("qr.pack.length", range(1, CAPACITY + 1))
    ends = c.field("qr.pack.end", range(1, CAPACITY + 1))
    end = c.g("qr.pack.end")
    high = c.field("qr.pack.high", range(16))
    previous = c.field("qr.pack.previous", range(16))
    text = c.vals(payload)

    # Longest match first gives the length without repeatedly traversing the
    # whole buffer. With no payload, the start marker remains unchanged.
    c.a.add(
        [
            c.a.rule(start, c.const(start, lengths[n]), ahead=[text] * n)
            for n in reversed(range(1, CAPACITY + 1))
        ],
        c.vis(start, payload),
    )

    # Mark the final payload glyph, then tag that marker with the length.
    # The intervening payload is visible to both contextual lookups.
    add_end = c.multi({v: [v, end] for v in text}, tag=None)
    c.a.add(
        [c.a.rule(text, add_end, back=[text] * (n - 1) + [lengths[n]]) for n in lengths],
        c.vis(payload, lengths),
    )
    c.a.add(
        [c.a.rule(end, c.const(end, ends[n]), back=[text] * n + [lengths[n]]) for n in lengths],
        c.vis(payload, lengths, end),
    )

    # Byte-mode indicator and eight-bit length straddle the first two bytes.
    c.multi(
        {glyph: [start, data[0x40 | (n >> 4)], previous[n & 15]] for n, glyph in lengths.items()}
    )
    c.multi({glyph: [high[n >> 4], previous[n & 15]] for n, glyph in payload.items()})
    c.multi(
        {
            glyph: [data[0xEC if i % 2 == 0 else 0x11] for i in range(DATA - n - 2)]
            for n, glyph in ends.items()
        }
    )

    # Each saved low nibble combines with the following high nibble. The
    # final low nibble receives the four-bit terminator instead.
    join = [
        c.a.rule(
            c.vals(previous),
            c.sub({glyph: data[(n << 4) | hi] for n, glyph in previous.items()}),
            ahead=[high[hi]],
        )
        for hi in range(16)
    ]
    join.append(c.a.rule(c.vals(previous), c.sub({v: data[n << 4] for n, v in previous.items()})))
    c.a.add(join, c.vis(previous, high))
    c.multi({v: [] for v in high.values()})


def encode(c: ModuleType, data: dict[int, str]) -> None:
    """Append the QR block's parity to a run of data-byte glyphs.

    The input is either absent or exactly one complete block. Glyphs outside
    the data field are ignored when locating and dividing the work stream.
    """
    work = c.field("qr.ecc.work", range(256))
    values = c.vals(work)

    # Preserve the payload and construct a parallel polynomial. The filter
    # on the following lookup makes the interspersed payload invisible.
    c.multi({glyph: [glyph, work[n]] for n, glyph in data.items()})
    append_zeros = c.multi({v: [v, *([work[0]] * ECC)] for v in values}, tag=None)
    c.a.add([c.a.rule(values, append_zeros, back=[values] * (DATA - 1))], values)

    # Each feedback nibble contributes independently to the remainder.
    # Thirty shared XOR maps can apply any byte in at most two substitutions.
    xor = {
        mask: c.sub({work[k]: work[k ^ mask] for k in range(256)})
        for shift in (0, 4)
        for mask in (n << shift for n in range(1, 16))
    }
    actions = []
    for shift in (0, 4):
        rules = []
        for nibble in range(1, 16):
            feedback = [work[n] for n in range(256) if (n >> shift) & 15 == nibble]
            updates = []
            for position, coefficient in enumerate(GENERATOR, 1):
                product = multiply(nibble << shift, coefficient)
                for mask in (product & 15, product & 240):
                    if mask:
                        updates.append((position, xor[mask]))
            rules.append(c.chain([feedback] + [values] * ECC, updates))
        actions.append((0, c.table(rules, values)))

    # Only the leading byte is consumed by the outer lookup. On the next
    # glyph the shaper sees the updated remainder and repeats the division.
    consumed = c.g("qr.consumed")
    actions.append((0, c.const(work, consumed)))
    c.a.add([c.chain([values], actions, ahead=[values] * ECC)], values)
    c.multi({consumed: []})
    c.sub({glyph: data[n] for n, glyph in work.items()}, tag="rlig")
