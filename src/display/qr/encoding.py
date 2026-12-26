"""Reed–Solomon parity for the QR byte stream, evaluated by GSUB."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.machine.native import NativeMachine

from src.display.qr.format import CAPACITY, DATA, ECC, GENERATOR, multiply


def pack(cpu: NativeMachine, start: str, payload: dict[int, str], data: dict[int, str]) -> None:
    """Pack a marked, nonempty ASCII payload into one QR byte-mode block.

    The marker is followed by between one and CAPACITY payload glyphs, or
    there is no payload at all. Unrelated glyphs must have distinct names.
    """
    lengths = cpu.field("qr.pack.length", range(1, CAPACITY + 1))
    ends = cpu.field("qr.pack.end", range(1, CAPACITY + 1))
    end = cpu.g("qr.pack.end")
    high = cpu.field("qr.pack.high", range(16))
    previous = cpu.field("qr.pack.previous", range(16))
    text = cpu.vals(payload)

    # Longest match first gives the length without repeatedly traversing the
    # whole buffer. With no payload, the start marker remains unchanged.
    cpu.a.add(
        [
            cpu.a.rule(start, cpu.const(start, lengths[n]), ahead=[text] * n)
            for n in reversed(range(1, CAPACITY + 1))
        ],
        cpu.vis(start, payload),
    )

    # Mark the final payload glyph, then tag that marker with the length.
    # The intervening payload is visible to both contextual lookups.
    add_end = cpu.multi({v: [v, end] for v in text}, tag=None)
    cpu.a.add(
        [cpu.a.rule(text, add_end, back=[text] * (n - 1) + [lengths[n]]) for n in lengths],
        cpu.vis(payload, lengths),
    )
    cpu.a.add(
        [cpu.a.rule(end, cpu.const(end, ends[n]), back=[text] * n + [lengths[n]]) for n in lengths],
        cpu.vis(payload, lengths, end),
    )

    # Byte-mode indicator and eight-bit length straddle the first two bytes.
    cpu.multi(
        {glyph: [start, data[0x40 | (n >> 4)], previous[n & 15]] for n, glyph in lengths.items()}
    )
    cpu.multi({glyph: [high[n >> 4], previous[n & 15]] for n, glyph in payload.items()})
    cpu.multi(
        {
            glyph: [data[0xEC if i % 2 == 0 else 0x11] for i in range(DATA - n - 2)]
            for n, glyph in ends.items()
        }
    )

    # Each saved low nibble combines with the following high nibble. The
    # final low nibble receives the four-bit terminator instead.
    join = [
        cpu.a.rule(
            cpu.vals(previous),
            cpu.sub({glyph: data[(n << 4) | hi] for n, glyph in previous.items()}),
            ahead=[high[hi]],
        )
        for hi in range(16)
    ]
    join.append(
        cpu.a.rule(cpu.vals(previous), cpu.sub({v: data[n << 4] for n, v in previous.items()}))
    )
    cpu.a.add(join, cpu.vis(previous, high))
    cpu.multi({v: [] for v in high.values()})


def encode(cpu: NativeMachine, data: dict[int, str], work: dict[int, str]) -> None:
    """Append the QR block's parity to a run of data-byte glyphs.

    The input is either absent or exactly one complete block. Glyphs outside
    the data field are ignored when locating and dividing the work stream.
    """
    values = cpu.vals(work)

    # Preserve the payload and construct a parallel polynomial. The filter
    # on the following lookup makes the interspersed payload invisible.
    cpu.multi({glyph: [glyph, work[n]] for n, glyph in data.items()})
    append_zeros = cpu.multi({v: [v, *([work[0]] * ECC)] for v in values}, tag=None)
    cpu.a.add([cpu.a.rule(values, append_zeros, back=[values] * (DATA - 1))], values)

    # Each feedback nibble contributes independently to the remainder.
    # Thirty shared XOR maps can apply any byte in at most two substitutions.
    xor = {
        mask: cpu.sub({work[k]: work[k ^ mask] for k in range(256)})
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
                        updates.extend([(position, xor[mask])])
            rules.append(cpu.chain([feedback] + [values] * ECC, updates))
        actions.append((0, cpu.table(rules, values)))

    # Only the leading byte is consumed by the outer lookup. On the next
    # glyph the shaper sees the updated remainder and repeats the division.
    consumed = cpu.g("qr.consumed")
    actions.append((0, cpu.const(work, consumed)))
    cpu.a.add([cpu.chain([values], actions, ahead=[values] * ECC)], values)
    cpu.multi({consumed: []})
    cpu.sub({glyph: data[n] for n, glyph in work.items()}, tag="rlig")
