"""Compile nibble scoring, master interpolation and argmax to standard GSUB."""

from collections.abc import Sequence
from math import isqrt
from string import hexdigits

import numpy as np
from fontTools.otlLib.builder import buildLigatureSubstSubtable

from src.display.bitmap.axis import LEVELS
from src.display.bitmap.codec import ALPHABET, HEX
from src.font.ot import Assembler
from src.ocr.model import DigitModel

type Field = dict[int, str]


def _decode(
    a: Assembler,
    lane: Field,
    request: str,
    shown: Field,
    factors: Field,
    start: str,
    end: str,
    positions: Field,
) -> None:
    """Turn each DMA snapshot into one or two scaled planes.

    The marker and payload share an atomic write. A debugger pause or full
    terminal can prevent the following newline without truncating the image.
    """
    masters = {ord(ch): lane[230 + level] for level, ch in enumerate(HEX + "G")}
    mono, color, split, discard = (lane[i] for i in range(4))
    nib = [lane[16 + i] for i in range(16)]
    crumb = [lane[32 + i] for i in range(4)]
    chars = [shown[ord(ch)] for ch in ALPHABET]
    # The editor stores a,b,c as aaaa bb / cccc bb. Only the middle
    # nibble spans symbols. The eleventh symbol is a plain four-bit value.
    even = a.multi({g: [nib[i >> 2], crumb[i & 3]] for i, g in enumerate(chars)}, tag=None)
    odd = a.multi({g: [crumb[i & 3], nib[i >> 2]] for i, g in enumerate(chars)}, tag=None)

    def tail(*suffix: str) -> int:
        return a.multi({g: [nib[i], *suffix] for i, g in enumerate(chars[:16])}, tag=None)

    hex_digit = {shown[ord(ch)]: nib[int(ch, 16)] for ch in hexdigits}
    hex_last = a.multi({g: [v, end] for g, v in hex_digit.items()}, tag=None)
    to_nibble = a.single(hex_digit)
    plain = a.single({request: mono})
    rules = [
        a.chain(
            [request] + [hex_digit] * 16,
            [(0, plain), *((i, to_nibble) for i in range(1, 16)), (16, hex_last)],
        )
    ]
    skip = a.single(dict.fromkeys(shown.values(), discard))
    for variable in (True, False):
        # The shell already validated the payload. Keep the level on the
        # leading marker only for a V header. Never read a later session value.
        fields = [request, shown[ord("!")], shown[ord("V")] if variable else hex_digit]
        fields += [[shown[n] for n in masters] if variable else hex_digit]
        fields += [hex_digit] * 4 + ([chars] * 10 + [chars[:16]]) * 2
        actions = [(i, skip) for i in range(1, 8) if i != 3 or not variable]
        if variable:
            actions.append((3, a.single({shown[n]: v for n, v in masters.items()})))
        else:
            actions.append((0, a.single({request: color})))
        first_end = tail(split) if variable else tail()
        for base, last in ((8, first_end), (19, tail(end))):
            actions.extend(enumerate([even, odd] * 5 + [last], base))
        # Expand right to left so later input indices remain stable.
        rules.append(a.chain(fields, sorted(actions, reverse=True)))
    a.add(rules)
    a.multi({discard: [], request: []})
    a.add(
        [
            buildLigatureSubstSubtable(
                {
                    (left, right): nib[4 * i + j]
                    for i, left in enumerate(crumb)
                    for j, right in enumerate(crumb)
                }
            )
        ]
    )

    # A nested lookup at each of the first sixteen slots sees the partner
    # exactly sixteen nibbles ahead. Leave the second plane intact until done.
    union = a.add(
        [
            a.chain(
                [nib] * 16,
                [(0, a.single({g: nib[i | j] for i, g in enumerate(nib)}))],
                ahead=[right],
            )
            for j, right in enumerate(nib)
        ],
        tag=None,
    )
    drop = a.single(dict.fromkeys(nib, discard))
    a.add(
        [
            a.chain(
                [color] + [nib] * 32,
                [(i, union) for i in range(1, 17)] + [(i, drop) for i in range(17, 33)],
            )
        ]
    )
    a.add(
        [
            a.rule(split, a.single({split: factors[level]}), back=[g])
            for level, g in enumerate(masters.values())
        ],
        visible=[split, *masters.values()],
    )
    a.multi(
        {
            discard: [],
            mono: [start, factors[LEVELS]],
            color: [start, factors[LEVELS]],
            **{g: [start, factors[LEVELS - level]] for level, g in enumerate(masters.values())},
        }
    )
    # At either endpoint, omit the zero-weight plane before scoring.
    tag = [a.single({g: positions[16 * i + v] for v, g in enumerate(nib)}) for i in range(16)]
    a.add(
        [
            a.chain([factors[0]] + [nib] * 16, [(i, drop) for i in range(1, 17)]),
            a.chain([nib] * 16, enumerate(tag)),
        ]
    )
    a.multi({discard: []})


def _accumulator(a: Assembler, work: Sequence[str], model: DigitModel) -> tuple[int, Field, Field]:
    """Build one exact forward scan for every class and both masters."""

    # Every prefix of the blended sum is a convex combination of two
    # single-plane prefixes (one can be empty or complete), scaled by 16.
    def bound(extreme) -> int:
        deltas = extreme(model.weights, axis=1)
        prefixes = np.vstack([model.bias, deltas]).cumsum(axis=0)
        return int(extreme(prefixes)) * LEVELS

    low, high = bound(np.min), bound(np.max)
    runs = {v: work[v - low] for v in range(low, high + 1)}
    # The full model envelope [-80,80] scaled by 16 needs 2,561 states.
    # 14³ covers that range. Three small families of SingleSubst actions
    # replace thousands of distinct shifts, using at most 708 extra marks.
    base = 14
    radius = LEVELS * 16
    partial = {v: work[len(runs) + v + radius] for v in range(-radius, base**2 + radius)}
    terms = {v: partial[v] for v in range(-radius, radius + 1)}

    # Group backtracks by a single base-14 digit at a time. A flat
    # rule per sum would exhaust the shaper's operation budget on long lines.
    def shift(field: Field, target: Field, place: int, origin: int = 0) -> int:
        rules = []
        for i in range(base):
            group = [g for v, g in runs.items() if (v - low) // place % base == i]
            if not group:
                continue
            delta = origin + place * i
            mapping = {g: target[v + delta] for v, g in field.items() if v + delta in target}
            rules.append(a.rule(field.values(), a.single(mapping), back=[group]))
        return a.add(rules, visible=[*runs.values(), *partial.values()], tag=None)

    first = shift(terms, partial, 1)
    second = shift(partial, partial, base)
    last = shift(partial, runs, base**2, low)
    scan = a.add([a.chain([terms.values()], [(0, first), (0, second), (0, last)])], tag=None)
    return scan, runs, terms


def _argmax(a: Assembler, hi: list[str], lo: list[str], digits: list[str], dead: str) -> None:
    """Compare adjacent triples in parallel, keeping the left digit on ties."""
    kill = a.single(dict.fromkeys(hi + lo + digits, dead))
    left = [(i, kill) for i in range(3)]
    right = [(i, kill) for i in range(3, 6)]
    pair = [hi, lo, digits] * 2

    def less(index: int, values: list[str]):
        for i, x in enumerate(values):
            for y in values[i + 1 :]:
                fields = pair.copy()
                fields[index], fields[index + 3] = x, y
                yield a.chain(fields, left)

    # Evaluate only the disjoint cases in each lookup so all rules fit
    # one class-based subtable. If neither side lost, the left wins.
    units = a.add(list(less(1, lo)), tag=None)
    higher = a.add(
        [
            *less(0, hi),
            *(a.chain([h, lo, digits] * 2, [(0, units)]) for h in hi),
        ],
        tag=None,
    )
    keep_left = a.add([a.chain(pair, right)], tag=None)
    compare = a.add([a.chain(pair, [(0, higher), (0, keep_left)])])
    remove = a.multi({dead: []})
    for _ in range(3):
        a.replay(compare)
        a.replay(remove)


def install(
    a: Assembler,
    model: DigitModel,
    scratch: Sequence[Field],
    request: str,
    shown: Field,
    numbers: Field,
) -> None:
    """Consume validated OCR records between terminal clearing and layout."""
    # CPU, blitter and compiler have finished. Everything here is consumed
    # before QR scanout reuses the same byte lanes.
    positions = scratch[0]
    lane = scratch[1]
    start, end, dead = lane[40], lane[41], lane[42]
    factors = {i: lane[212 + i] for i in range(LEVELS + 1)}
    weights = {i: lane[64 + i] for i in range(-16, 17)}
    digits = [lane[84 + i] for i in range(10)]
    _decode(a, lane, request, shown, factors, start, end, positions)

    work = [g for field in scratch[2:] for g in field.values()]
    scan, runs, terms = _accumulator(a, work, model)
    # Collapse four neighboring weights before scaling. Each plane always
    # has sixteen terms, so a pair never straddles a master or a request.
    values = range(-8, 9)
    pair = a.add(
        [
            buildLigatureSubstSubtable(
                {(weights[i], weights[j]): weights[i + j] for i in values for j in values}
            )
        ],
        visible=weights.values(),
        tag=None,
    )
    scales = []
    for k, mark in factors.items():
        multiply = a.single({g: terms[i * k] for i, g in weights.items()})
        scales.append(
            a.chain([mark] + [weights.values()] * 4, [(j, multiply) for j in range(1, 5)])
        )
    scale = a.add(scales, visible=[*weights.values(), *factors.values()], tag=None)
    # Encode a signed sum with two unsigned digits. All ten scores can
    # coexist with the forward scan without duplicating its state space.
    base = max(2, isqrt(len(runs) - 1) + 1)
    hi = [lane[96 + i] for i in range(base)]
    lo = [lane[160 + i] for i in range(base)]
    save = a.multi(
        {g: [hi[i // base], lo[i % base]] for i, g in enumerate(runs.values())}, tag=None
    )
    finish = a.add(
        [a.rule(runs.values(), save, ahead=[digits])], visible=[*runs.values(), *digits], tag=None
    )
    clear = a.multi({g: [] for g in runs.values()}, tag=None)
    # A zero term after end copies the sum into the new score slot.
    # Prepending classes in descending order gives the smallest class
    # index priority on ties, matching NumPy argmax.
    for digit in reversed(range(10)):
        expansion = {
            start: [start, runs[LEVELS * int(model.bias[digit])]],
            end: [end, terms[0], digits[digit]],
        }
        for i, g in positions.items():
            w = int(model.weights[i // 16, i % 16, digit])
            expansion[g] = [g, weights[w]]
        a.multi(expansion)
        for lookup in (pair, pair, scale, scan, finish, clear):
            a.replay(lookup)

    a.multi({g: [] for g in (end, *positions.values(), *factors.values())})
    _argmax(a, hi, lo, digits, dead)
    a.multi(
        {
            **{g: [] for g in [start, *hi, *lo]},
            **{g: [numbers[ord(str(i))]] for i, g in enumerate(digits)},
        }
    )
