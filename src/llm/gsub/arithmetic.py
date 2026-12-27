"""GSUB arithmetic for compact fixed-point attention."""

from collections.abc import Mapping, Sequence
from itertools import product

from fontTools.otlLib.builder import buildLigatureSubstSubtable

from src.font.ot import Assembler, ot, record
from src.llm.compact import CONTEXT_SIZE, DEC_HEADS, HEADS, MAX_SUM, VALUE_DIM
from src.llm.gsub.layout import check_sources


def install_sums(
    a: Assembler, terms: Mapping[int, str], last: Mapping[int, str], prefix: str
) -> tuple[str, str]:
    """Sum row-major signed contributions for eight heads and emit their signs.

    Each row contains eight contributions. The final row uses ``last`` and
    prior rows use ``terms``. Other marks may occur between rows, and base
    glyphs bound independent records. Each partial sum must be in
    [-512, 512]. Zero produces bit 1. The last feature lookup maps the
    terminal high digits to bits and deletes temporary digits.
    Before that lookup, terminal digits are named ``{prefix}.low.last.N``
    and ``{prefix}.high.last.N``. Their value is 32 * (high - 16) + low % 32.
    """
    if not isinstance(prefix, str) or not prefix:
        raise ValueError("prefix must be a nonempty string")
    if set(terms) != {s * n for s in (-1, 1) for n in (1, 2, 4, 8, 16, 32)}:
        raise ValueError("terms must contain signed powers of two from 1 through 32")
    required_last = {s * n for s in (-1, 1) for n in (4, 8, 16, 32, 64)}
    extra_last = {s * n for s in (-1, 1) for n in (1, 2)}
    if set(last) not in (required_last, required_last | extra_last):
        raise ValueError("invalid last contributions")
    check_sources(a, [*terms.values(), *last.values()])
    if any(g.startswith(prefix + ".") for g in a.glyphs):
        raise ValueError("prefix is already in use")

    def family(name, values):
        return {i: a.glyph(f"{prefix}.{name}.{i}") for i in values}

    term_parts = [divmod(value, 32) for value in terms]
    last_parts = [divmod(value, 32) for value in last]
    low_in = family("low.input", sorted({lo for _, lo in term_parts}))
    low_last_in = family("low.last_input", sorted({lo for _, lo in last_parts}))
    low = family("low.raw", range(63))
    low_last = family("low.last", range(32 + max(low_last_in)))

    def high_values(parts):
        return sorted({hi for hi, _ in parts} | {hi + 1 for hi, lo in parts if lo})

    high_in = family("high.input", high_values(term_parts))
    high_last_in = family("high.last_input", high_values(last_parts))
    high = family("high.raw", range(33))
    high_last = family("high.last", range(33))
    bits = (a.glyph(f"{prefix}.bit.0"), a.glyph(f"{prefix}.bit.1"))

    split = {}
    for source, lows, highs in ((terms, low_in, high_in), (last, low_last_in, high_last_in)):
        for value, glyph in source.items():
            hi, lo = divmod(value, 32)
            split[glyph] = [lows[lo], highs[hi]]
    a.multi(split)

    low_outputs = (*low.values(), *low_last.values())

    def scan(groups, previous, default):
        inputs = tuple(glyph for source, _ in groups for glyph in source.values())
        outputs = tuple(glyph for _, target in groups for glyph in target.values())
        rules = []
        actions = []
        for offset, preceding in enumerate(previous):
            mapping = {
                glyph: target[i + offset]
                for source, target in groups
                for i, glyph in source.items()
                if i + offset in target
            }
            action = a.single(mapping)
            actions.append(action)
            rules.append(a.rule(inputs, action, back=[*([outputs] * (DEC_HEADS - 1)), preceding]))
        rules.append(a.rule(inputs, actions[default]))
        a.add(rules, visible=(*inputs, *outputs))

    # The low scan keeps the base-32 remainder and exposes carries.
    scan(
        ((low_in, low), (low_last_in, low_last)),
        [tuple(low[i] for i in range(offset, 63, 32)) for offset in range(32)],
        0,
    )

    increment = {}
    for inputs, parts in ((high_in, term_parts), (high_last_in, last_parts)):
        increment.update({inputs[hi]: inputs[hi + 1] for hi, lo in parts if lo})
    carry = a.single(increment)
    a.add(
        [
            a.rule(
                (*high_in.values(), *high_last_in.values()),
                carry,
                back=[
                    tuple(low[i] for i in range(32, 63))
                    + tuple(low_last[i] for i in range(32, len(low_last)))
                ],
            )
        ]
    )

    # Bias the high digit by 16 so its sign threshold is representable.
    scan(((high_in, high), (high_last_in, high_last)), list(high.values()), 16)
    a.multi(
        {
            **{glyph: [bits[i >= 16]] for i, glyph in high_last.items()},
            **{glyph: [] for glyph in (*low_outputs, *high.values())},
        }
    )
    return bits


def install_generator_sums(
    a: Assembler,
    terms: Mapping[str, int],
    last: Mapping[str, int],
    first: Mapping[str, int],
    prefix: str,
    *,
    boundaries: Sequence[str] = (),
    high_bias: int = 16,
) -> tuple[str, str]:
    """Sum each head from its latest source back to its first context term.

    The low digit carries the original term's high part until the low scan
    finishes. Converting it exposes the carry at 32 for the high scan. The
    latest term seeds the high digit with a bias of 16, so the first term's
    completed high digit yields the sign. Lane boundaries stop both scans.
    """

    def family(name, keys):
        return {
            key: a.glyph(
                f"{prefix}.{name}." + ".".join(map(str, key if isinstance(key, tuple) else (key,)))
            )
            for key in keys
        }

    inputs = {g: divmod(v, 32) for g, v in terms.items()}
    terminal = {g: divmod(v, 32) for g, v in first.items()}

    def possible_results(source):
        return sorted({(hi, lo + carry) for hi, lo in source for carry in range(32)})

    raw = family("packed.raw", possible_results(inputs.values()))
    seed = {g: divmod(v, 32) for g, v in last.items()}
    end = family("packed.last", possible_results(terminal.values()))
    low_last = family("low.last", sorted({lo for _, lo in end}))
    high_input = family("high.input", sorted({hi + (lo >= 32) for hi, lo in raw}))
    high_last_input = family("high.last_input", sorted({hi + (lo >= 32) for hi, lo in end}))
    if high_bias < 16:
        raise ValueError("high_bias must be at least 16")
    high = family("high.raw", range(2 * high_bias + 1))
    high_last = family("high.last", range(2 * high_bias + 1))
    bits = (a.glyph(f"{prefix}.bit.0"), a.glyph(f"{prefix}.bit.1"))

    def reverse_scan(groups, offsets, extra=()):
        sources = tuple(g for source, _ in groups for g in source)
        outputs = tuple(g for _, target in groups for g in target.values()) + tuple(extra)
        rules = []
        for offset, preceding in enumerate(offsets):
            mapping = {}
            for source, target in groups:
                for glyph, key in source.items():
                    dest = (key[0], key[1] + offset) if isinstance(key, tuple) else key + offset
                    if dest in target:
                        mapping[glyph] = target[dest]
            ordered = [g for g in a.glyphs if g in mapping]
            rules.append(
                record(
                    ot.ReverseChainSingleSubst,
                    Format=1,
                    Coverage=a.cov(ordered),
                    BacktrackCoverage=[],
                    LookAheadCoverage=[a.cov(preceding)],
                    Substitute=[mapping[g] for g in ordered],
                )
            )
        a.add(rules, visible=(*sources, *outputs, *boundaries))

    low_outputs = {g: lo for (_, lo), g in raw.items()}
    low_outputs.update({g: lo for g, (_, lo) in seed.items()})
    reverse_scan(
        ((inputs, raw), (terminal, end)),
        [tuple(g for g, lo in low_outputs.items() if lo % 32 == n) for n in range(32)],
        seed,
    )
    convert = {g: [high_input[hi + (lo >= 32)]] for (hi, lo), g in raw.items()}
    convert.update(
        {g: [low_last[lo], high_last_input[hi + (lo >= 32)]] for (hi, lo), g in end.items()}
    )
    convert.update({g: [high[hi + high_bias]] for g, (hi, lo) in seed.items()})
    a.multi(convert)
    reverse_scan(
        (
            ({g: n for n, g in high_input.items()}, high),
            ({g: n for n, g in high_last_input.items()}, high_last),
        ),
        [(high[n],) for n in range(2 * high_bias + 1)],
    )
    a.multi(
        {
            **{g: [bits[n >= high_bias]] for n, g in high_last.items()},
            **{g: [] for g in (*low_last.values(), *high.values())},
        }
    )
    return bits


class HeadReduction:
    """Shared integer scans for attention and the final six-coordinate projection."""

    def __init__(
        self, assembler: Assembler, prefix: str, max_sum: int = MAX_SUM, max_weight: int = 8
    ) -> None:
        self.assembler = assembler

        def family(name, size):
            return tuple(assembler.glyph(f"{prefix}.{name}.{i}") for i in range(size))

        self.term = family("term", max_weight + 1)
        self.last = family("last", max_weight + 1)
        self.running = family("sum", max_sum + 1)
        self.totals = family("total", max_sum + 1)
        self.last_denom = family("last.denom", max_weight + 1)
        self.denoms = family("denom", max_sum + 1)
        self.digits = family("digit", 3)
        # Each head emits an 81-entry base-3 intermediate code table.
        self.codes = family("code", 3**VALUE_DIM)
        self.partial = family("partial", 5)
        self.residual = family("residual", 5)
        bound = 4 * (HEADS + 1)
        self.projected = family("projected", bound + 1)
        self.output = family("output", bound + 1)
        self.bank = []
        # One action per possible carry also implements normalization by that denominator.
        for offset in range(max_sum + 1):
            mapping = {}
            for inputs, results in (
                (self.term, self.running),
                (self.last, self.totals),
                (self.last_denom, self.denoms),
                (self.partial, self.projected),
                (self.residual, self.output),
            ):
                if offset < len(results):
                    mapping.update(
                        {
                            glyph: results[min(offset + i, len(results) - 1)]
                            for i, glyph in enumerate(inputs)
                        }
                    )
            if offset:
                # N is the sum of weights for positive V. Signed attention is (2N-D)/D.
                for n, glyph in enumerate(self.totals):
                    digit = (8 * n - offset) // (2 * offset)
                    mapping[glyph] = self.digits[min(2, max(0, digit))]
            self.bank.append(assembler.single(mapping))
        self.clear = assembler.multi({g: [] for g in (*self.running, *self.projected)}, tag=None)
        self.fold = assembler.add(
            [
                buildLigatureSubstSubtable(
                    {
                        tuple(self.digits[d] for d in digits): self.codes[
                            sum(d * 3**i for i, d in enumerate(digits))
                        ]
                        for digits in product(range(3), repeat=VALUE_DIM)
                    }
                )
            ],
            visible=self.digits,
            tag=None,
        )

    def _scan(self, terms, sums, totals, width, *, skip_marks=False):
        """Add a row to the previous row as HarfBuzz scans from left to right."""
        trail = [(*sums, *totals)] * (width - 1)
        rules = [
            self.assembler.rule(terms, self.bank[j], back=[*trail, glyph])
            for j, glyph in enumerate(sums)
        ]
        rules.append(self.assembler.rule(terms, self.bank[0]))
        self.assembler.add(rules, visible=(*terms, *sums, *totals) if skip_marks else None)
        self.assembler.replay(self.clear)

    def attention(self):
        """Reduce interleaved (positive mass × 4, denominator) rows for all heads."""
        self._scan(
            (*self.term, *self.last, *self.last_denom),
            self.running,
            (*self.totals, *self.denoms),
            HEADS * (VALUE_DIM + 1),
            skip_marks=True,
        )
        drop_denom = self.assembler.multi({g: [] for g in self.denoms}, tag=None)
        rules = [
            self.assembler.chain(
                [self.totals] * VALUE_DIM + [glyph],
                [(i, self.bank[d]) for i in range(VALUE_DIM)] + [(VALUE_DIM, drop_denom)],
            )
            for d, glyph in enumerate(self.denoms)
            if d
        ]
        self.assembler.add(rules)
        self.assembler.replay(self.fold)

    def project(self, trits):
        """Sum the four head-local projections and query residual, then apply sign."""
        self._scan((*self.partial, *self.residual), self.projected, self.output, CONTEXT_SIZE)
        actions = []
        center = 2 * (HEADS + 1)
        for i, row in enumerate(trits):
            mapping = {
                g: row[0 if n < center else 2 if n > center else 1]
                for n, g in enumerate(self.output)
            }
            actions.append((i, self.assembler.single(mapping)))
        self.assembler.add([self.assembler.chain([self.output] * CONTEXT_SIZE, actions)])

    def finish(self, staged, end):
        """Restore the record and retain six position-specific ternary outputs."""
        mapping = {**staged.saved, staged.stop: end}
        self.assembler.single(mapping, tag="rlig")
