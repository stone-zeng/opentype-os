"""GSUB arithmetic for fixed-point attention."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from ...font.ot import Assembler, FeatureTags, ot, record
from ..compact import CONTEXT_SIZE, DEC_HEADS, HEADS, MAX_SUM, VALUE_DIM
from ..quant import _EXP_LUT, div_round
from .layout import check_sources

VECTOR_DIM = 64
Q5_MIN = -127
Q5_MAX = 127
SIGNED_BYTES = range(Q5_MIN, Q5_MAX + 1)
# Probability × value and divide-by-32 share the signed 13-bit input range.
_PRODUCT_HIGH = (*range(16), *range(240, 256))


def q5_vector(value, name, dimension=VECTOR_DIM):
    """Validate a row before allocating any glyphs or lookups."""
    if isinstance(value, (str, bytes)):
        raise TypeError(f"{name} must be an integer sequence")
    try:
        result = tuple(value)
    except TypeError as exc:
        raise ValueError(f"{name} must be an integer sequence") from exc
    if len(result) != dimension or any(
        not isinstance(item, int) or isinstance(item, bool) or item not in SIGNED_BYTES
        for item in result
    ):
        raise ValueError(f"{name} must contain {dimension} signed Q5 values")
    return result


@dataclass(frozen=True)
class ByteAdder:
    """Glyph families for the input and output of a two-byte addition.

    Insert seven adjacent glyphs in this order::

        carry[c], left[a & 15], right[b & 15], pending,
        left[a >> 4], right[b >> 4], pending

    After shaping, positions 1 and 4 hold result nibbles, and position 6
    holds carry[0] or carry[1]. The other input glyphs are retained, while
    position 3 contains the carry between nibbles. The result equals a+b+c
    for 0 <= a,b <= 255 and c in {0,1}. Sequences may be repeated in one
    buffer. Fields must be adjacent; malformed input has no specified result.

    The lookup indices are valid until the assembler installs or compacts the
    font, at which point its normal remapping may change them.
    """

    left: tuple[str, ...]
    right: tuple[str, ...]
    carry: tuple[str, str]
    pending: str
    result: tuple[str, ...]
    passes: tuple[int, ...]


def install_byte_adder(assembler: Assembler, prefix: str = "llm.add") -> ByteAdder:
    """Install two shared-nibble addition passes in the rlig feature.

    A 16-way contextual lookup selects a table that adds the right nibble to
    the left. A conditional increment includes carry-in. A second contextual
    lookup writes carry-out, and a single substitution publishes the digit.
    The second pass uses the first carry and the same actions and tables.
    Each invocation needs a distinct, unused prefix.
    """
    if not isinstance(prefix, str) or not prefix:
        raise ValueError("prefix must be a nonempty string")
    names = [
        *(f"{prefix}.a.{i}" for i in range(16)),
        *(f"{prefix}.b.{i}" for i in range(16)),
        *(f"{prefix}.carry.{i}" for i in range(2)),
        f"{prefix}.pending",
        *(f"{prefix}.sum.{i}" for i in range(32)),
        *(f"{prefix}.result.{i}" for i in range(16)),
    ]
    if any(name in assembler.glyphs for name in names):
        raise ValueError("prefix collides with existing glyphs")
    left = tuple(assembler.glyph(name) for name in names[:16])
    right = tuple(assembler.glyph(name) for name in names[16:32])
    carry = (assembler.glyph(names[32]), assembler.glyph(names[33]))
    pending = assembler.glyph(names[34])
    sums = tuple(assembler.glyph(name) for name in names[35:67])
    result = tuple(assembler.glyph(name) for name in names[67:])
    actions = [assembler.single({left[i]: sums[i + j] for i in range(16)}) for j in range(16)]
    add = assembler.add(
        [assembler.rule(left, actions[j], back=[carry], ahead=[right[j]]) for j in range(16)]
    )
    increment = assembler.single({sums[i]: sums[i + 1] for i in range(31)})
    add_carry = assembler.add([assembler.rule(sums[:31], increment, back=[carry[1]])])
    output_carry = [assembler.single({pending: carry[i]}) for i in range(2)]
    set_carry = assembler.add(
        [
            assembler.rule(pending, output_carry[i], back=[right, sums[16 * i : 16 * (i + 1)]])
            for i in range(2)
        ]
    )
    publish = assembler.single({sums[i]: result[i % 16] for i in range(32)}, tag="rlig")
    passes = (add, add_carry, set_carry, publish)
    for index in passes:
        assembler.replay(index)
    return ByteAdder(left, right, carry, pending, result, passes)


@dataclass(frozen=True)
class ProductGlyphs:
    """Big-endian two's-complement output byte families."""

    high: dict[int, str]
    low: dict[int, str]


def _product_lookup(assembler, left, right, high, low, tag):
    """Select the right operand's product table using the preceding left glyph."""
    right_family = tuple(right.values())
    rules = []
    for a, left_glyph in left.items():
        mapping = {}
        for b, right_glyph in right.items():
            bits = a * b & 0xFFFF
            mapping[right_glyph] = [right_glyph, high[bits >> 8], low[bits & 255]]
        action = assembler.multi(mapping, tag=None)
        rules.append(assembler.rule(right_family, action, back=[left_glyph]))
    return assembler.add(rules, tag=tag)


def install_product(
    assembler: Assembler,
    probabilities: Mapping[int, str],
    values: Mapping[int, str],
    *,
    prefix: str = "llm.product",
    tag: FeatureTags = "rlig",
) -> ProductGlyphs:
    """Insert the unrounded product after adjacent probability/value glyphs.

    The product is a signed 16-bit integer written as high and low bytes.
    Accumulate all products before dividing by 32 and rounding, as the
    integer reference attention does. Inputs and surrounding glyphs remain.
    """
    if set(probabilities) != set(range(33)) or set(values) != set(SIGNED_BYTES):
        raise ValueError("expected probabilities 0..32 and values -127..127")
    check_sources(assembler, [*probabilities.values(), *values.values()])
    if not isinstance(prefix, str) or not prefix:
        raise ValueError("prefix must be a nonempty string")
    high_names = {i: f"{prefix}.high.{i}" for i in _PRODUCT_HIGH}
    low_names = {i: f"{prefix}.low.{i}" for i in range(256)}
    names = [*high_names.values(), *low_names.values()]
    if set(names) & assembler.glyphs.keys():
        raise ValueError("product glyph names collide with registered glyphs")
    high = {i: assembler.glyph(name) for i, name in high_names.items()}
    low = {i: assembler.glyph(name) for i, name in low_names.items()}
    _product_lookup(assembler, probabilities, values, high, low, tag)
    return ProductGlyphs(high, low)


@dataclass(frozen=True)
class MultiplierGlyphs:
    """Input and output glyph families for signed byte multiplication."""

    left: dict[int, str]
    right: dict[int, str]
    high: dict[int, str]
    low: dict[int, str]
    lookup: int


def install_multiplier(
    assembler: Assembler, *, prefix: str = "llm.multiply", tag: FeatureTags = "rlig"
) -> MultiplierGlyphs:
    """Install a signed-byte product circuit for adjacent operands.

    The input is left[a] followed by right[b]. The output retains both
    operands and appends the high and low bytes of a times b. Both inputs
    span the model's symmetric Q5 range of -127 through 127.
    """
    if not isinstance(prefix, str) or not prefix:
        raise ValueError("prefix must be a nonempty string")
    left_names = {value: f"{prefix}.left.{value}" for value in SIGNED_BYTES}
    right_names = {value: f"{prefix}.right.{value}" for value in SIGNED_BYTES}
    high_names = {value: f"{prefix}.high.{value}" for value in range(256)}
    low_names = {value: f"{prefix}.low.{value}" for value in range(256)}
    names = [*left_names.values(), *right_names.values(), *high_names.values(), *low_names.values()]
    if set(names) & assembler.glyphs.keys():
        raise ValueError("multiplier prefix collides with registered glyphs")
    left = {value: assembler.glyph(name) for value, name in left_names.items()}
    right = {value: assembler.glyph(name) for value, name in right_names.items()}
    high = {value: assembler.glyph(name) for value, name in high_names.items()}
    low = {value: assembler.glyph(name) for value, name in low_names.items()}
    lookup = _product_lookup(assembler, left, right, high, low, tag)
    return MultiplierGlyphs(left, right, high, low, lookup)


@dataclass(frozen=True)
class RoundDiv32:
    """Result glyphs and lookup indices for an installed rounding program.

    Indices are valid until the assembler compacts or installs the font.
    """

    result: dict[int, str]
    passes: tuple[int, int]


def install_round_div32(
    assembler: Assembler,
    high: Mapping[int, str] | Sequence[str],
    low: Mapping[int, str] | Sequence[str],
    *,
    prefix: str = "llm.round32",
) -> RoundDiv32:
    """Append signed divide-by-32 rounding to rlig.

    A pair high[h], low[l] represents the signed 16-bit two's-complement
    integer (h << 8) | l. For values in [-4096, 4095], GSUB keeps both input
    glyphs and appends result[round(value / 32)], rounding ties away from zero.
    Pairs with out-of-range high bytes remain untouched. Input byte families
    must be distinct and registered. Each may be a 256-element sequence or a
    byte-to-glyph mapping. The low mapping must contain all 256 bytes, while
    the high mapping must contain at least 0..15 and 240..255. Pairs may be
    adjacent to one another. Glyphs outside a pair are retained. This primitive
    rounds one input value. Attention must sum all products before rounding.
    """
    if not isinstance(prefix, str) or not prefix:
        raise ValueError("prefix must be a nonempty string")

    def byte_map(family):
        if isinstance(family, Mapping):
            return dict(family)
        if len(family) != 256:
            raise ValueError("byte sequences must contain 256 glyphs")
        return dict(enumerate(family))

    high = byte_map(high)
    low = byte_map(low)
    byte_values = set(range(256))
    required_high = set(_PRODUCT_HIGH)
    if not required_high <= high.keys() or not high.keys() <= byte_values:
        raise ValueError("high must contain 0..15 and 240..255, with all keys in 0..255")
    if low.keys() != byte_values:
        raise ValueError("low must contain every byte 0..255")
    low = {i: low[i] for i in range(256)}
    check_sources(assembler, [*high.values(), *low.values()])
    scratch_names = [f"{prefix}.partial.{i}" for i in range(9)]
    result_names = {i: f"{prefix}.result.{i}" for i in range(-128, 129)}
    if any(name in assembler.glyphs for name in [*scratch_names, *result_names.values()]):
        raise ValueError("prefix collides with existing glyphs")
    scratch = tuple(assembler.glyph(name) for name in scratch_names)
    result = {value: assembler.glyph(name) for value, name in result_names.items()}
    actions = []
    for negative in (False, True):
        mapping = {}
        for value in range(256):
            glyph = low[value]
            quotient, remainder = divmod(value, 32)
            increment = remainder > 16 if negative else remainder >= 16
            mapping[glyph] = [glyph, scratch[quotient + increment]]
        actions.append(assembler.multi(mapping, tag=None))
    split = assembler.add(
        [
            assembler.rule(
                tuple(low.values()), actions[0], back=[tuple(high[i] for i in range(16))]
            ),
            assembler.rule(
                tuple(low.values()), actions[1], back=[tuple(high[i] for i in range(240, 256))]
            ),
        ]
    )
    rules = []
    for byte in _PRODUCT_HIGH:
        signed = byte if byte < 128 else byte - 256
        action = assembler.single(
            {glyph: result[signed * 8 + partial] for partial, glyph in enumerate(scratch)}
        )
        rules.append(assembler.rule(scratch, action, back=[tuple(low.values()), high[byte]]))
    finish = assembler.add(rules)
    return RoundDiv32(result, (split, finish))


@dataclass(frozen=True)
class ScoreGlyphs:
    """Score glyphs and lookup indices for a finite QK table."""

    values: dict[int, str]
    lookups: tuple[int, ...]
    pair_count: int


def install_qk_scores(
    assembler: Assembler,
    queries: Mapping[str, Sequence[int]],
    keys: Mapping[str, Sequence[int]],
    *,
    divisor: int = 128,
    prefix: str = "llm.score",
    tag: FeatureTags = "rlig",
    max_pairs: int = 200_000,
) -> ScoreGlyphs:
    """Append a saturated Q5 score after every adjacent query/key pair.

    The score is rounded sum(query[i] * key[i]) divided by ``divisor``.
    Encoder attention uses divisor 128 for 16-wide heads. The table is
    intentionally bounded because its size grows as queries times keys.
    """
    if not isinstance(prefix, str) or not prefix:
        raise ValueError("prefix must be a nonempty string")
    if not isinstance(divisor, int) or isinstance(divisor, bool) or divisor <= 0:
        raise ValueError("divisor must be a positive integer")
    if not queries or not keys:
        raise ValueError("queries and keys must not be empty")
    check_sources(assembler, [*queries, *keys])
    pair_count = len(queries) * len(keys)
    if pair_count > max_pairs:
        raise ValueError("query/key pair table exceeds max_pairs")
    width = VECTOR_DIM // HEADS
    query_vectors = {
        name: q5_vector(vector, "query vector", width) for name, vector in queries.items()
    }
    key_vectors = {name: q5_vector(vector, "key vector", width) for name, vector in keys.items()}
    value_names = {value: f"{prefix}.value.{value}" for value in SIGNED_BYTES}
    if any(name in assembler.glyphs for name in value_names.values()):
        raise ValueError("score prefix collides with registered glyphs")
    values = {value: assembler.glyph(name) for value, name in value_names.items()}
    rules = []
    for query, q in query_vectors.items():
        mapping = {}
        for key, k in key_vectors.items():
            total = sum(a * b for a, b in zip(q, k, strict=True))
            score = max(Q5_MIN, min(Q5_MAX, int(div_round(total, divisor))))
            mapping[key] = [key, values[score]]
        action = assembler.multi(mapping, tag=None)
        rules.append(assembler.rule(tuple(keys), action, back=[query]))
    lookup = assembler.add(rules, tag=tag)
    return ScoreGlyphs(values, (lookup,), pair_count)


@dataclass(frozen=True)
class ExpGlyphs:
    """Four-byte Q30 weights emitted for a nonnegative score difference."""

    bytes: tuple[dict[int, str], ...]
    lookup: int


def install_exp_q30(
    assembler: Assembler,
    differences: Mapping[int, str],
    *,
    prefix: str = "llm.softmax.exp",
    tag: FeatureTags = "rlig",
) -> ExpGlyphs:
    """Append the Q30 exp(-difference) weight after each score glyph.

    ``differences[d]`` represents a nonnegative Q5 score difference d in
    [0, 254]. The lookup uses the same 1/256 exponential table as the integer
    reference, with index min(4096, d * 8), and emits a big-endian uint32
    weight. The caller still has to sum weights and normalize probabilities.
    """
    if not isinstance(prefix, str) or not prefix:
        raise ValueError("prefix must be a nonempty string")
    domain = range(Q5_MAX - Q5_MIN + 1)
    if set(differences) != set(domain):
        raise ValueError("differences must contain keys 0..254")
    check_sources(assembler, differences.values())
    weights = [int(_EXP_LUT[d * 8]).to_bytes(4, "big") for d in domain]
    names = [
        {byte: f"{prefix}.byte.{index}.{byte}" for byte in sorted(set(column))}
        for index, column in enumerate(zip(*weights, strict=True))
    ]
    if any(name in assembler.glyphs for group in names for name in group.values()):
        raise ValueError("softmax prefix collides with registered glyphs")
    byte_maps = tuple(
        {byte: assembler.glyph(name) for byte, name in group.items()} for group in names
    )
    mapping = {
        source: [source, *(byte_maps[i][byte] for i, byte in enumerate(weights[d]))]
        for d, source in differences.items()
    }
    return ExpGlyphs(byte_maps, assembler.multi(mapping, tag=tag))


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
    if set(last) != {s * n for s in (-1, 1) for n in (4, 8, 16, 32, 64)}:
        raise ValueError("last must contain signed powers of two from 4 through 64")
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

    inputs = family("packed.input", sorted({divmod(v, 32) for v in terms.values()}))
    terminal = family("packed.last_input", sorted({divmod(v, 32) for v in first.values()}))

    def possible_results(source):
        return sorted({(hi, lo + carry) for hi, lo in source for carry in range(32)})

    raw = family("packed.raw", possible_results(inputs))
    seed = family("packed.seed", sorted({divmod(v, 32) for v in last.values()}))
    end = family("packed.last", possible_results(terminal))
    low_last = family("low.last", sorted({lo for _, lo in end}))
    high_input = family("high.input", sorted({hi + (lo >= 32) for hi, lo in raw}))
    high_last_input = family("high.last_input", sorted({hi + (lo >= 32) for hi, lo in end}))
    high = family("high.raw", range(33))
    high_last = family("high.last", range(33))
    bits = (a.glyph(f"{prefix}.bit.0"), a.glyph(f"{prefix}.bit.1"))

    split = {g: [inputs[divmod(v, 32)]] for g, v in terms.items()}
    split.update({g: [terminal[divmod(v, 32)]] for g, v in first.items()})
    split.update({g: [seed[divmod(v, 32)]] for g, v in last.items()})
    a.multi(split)

    def reverse_scan(groups, offsets, extra=()):
        sources = tuple(g for source, _ in groups for g in source.values())
        outputs = tuple(g for _, target in groups for g in target.values()) + tuple(extra)
        rules = []
        for offset, preceding in enumerate(offsets):
            mapping = {}
            for source, target in groups:
                for key, glyph in source.items():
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

    reverse_scan(
        ((inputs, raw), (terminal, end)),
        [
            tuple(g for (hi, lo), g in (*raw.items(), *seed.items()) if lo % 32 == n)
            for n in range(32)
        ],
        seed.values(),
    )
    convert = {g: [high_input[hi + (lo >= 32)]] for (hi, lo), g in raw.items()}
    convert.update(
        {g: [low_last[lo], high_last_input[hi + (lo >= 32)]] for (hi, lo), g in end.items()}
    )
    convert.update({g: [high[hi + 16]] for (hi, lo), g in seed.items()})
    a.multi(convert)
    reverse_scan(
        ((high_input, high), (high_last_input, high_last)), [(high[n],) for n in range(33)]
    )
    a.multi(
        {
            **{g: [bits[n >= 16]] for n, g in high_last.items()},
            **{g: [] for g in (*low_last.values(), *high.values())},
        }
    )
    return bits


class HeadReduction:
    """Shared integer scans for attention and the final six-coordinate projection."""

    def __init__(self, assembler: Assembler, prefix: str):
        self.assembler = assembler

        def family(name, size):
            return tuple(assembler.glyph(f"{prefix}.{name}.{i}") for i in range(size))

        self.term = family("term", 9)
        self.last = family("last", 9)
        self.running = family("sum", MAX_SUM + 1)
        self.totals = family("total", MAX_SUM + 1)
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
        for offset in range(MAX_SUM + 1):
            mapping = {}
            for inputs, results in (
                (self.term, self.running),
                (self.last, self.totals),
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
        drop = assembler.multi({g: [] for g in self.digits}, tag=None)
        rules = []
        for d, digit in enumerate(self.digits):
            shift = assembler.single(
                {self.codes[i]: self.codes[3 * i + d] for i in range(len(self.codes) // 3)}
            )
            rules.append(assembler.chain([digit, self.codes], [(1, shift), (0, drop)]))
        self.fold = assembler.add(rules, visible=(*self.digits, *self.codes), tag=None)

    def _scan(self, terms, sums, totals, width, *, skip_marks=False):
        """Add a row to the previous row as HarfBuzz scans from left to right."""
        a = self.assembler
        trail = [(*sums, *totals)] * (width - 1)
        rules = [a.rule(terms, self.bank[j], back=[*trail, glyph]) for j, glyph in enumerate(sums)]
        rules.append(a.rule(terms, self.bank[0]))
        a.add(rules, visible=(*terms, *sums, *totals) if skip_marks else None)
        a.replay(self.clear)

    def attention(self):
        """Reduce interleaved (positive mass × 4, denominator) rows for all heads."""
        a = self.assembler
        self._scan(
            (*self.term, *self.last),
            self.running,
            self.totals,
            HEADS * (VALUE_DIM + 1),
            skip_marks=True,
        )
        init = a.single(dict.fromkeys(self.totals, self.codes[0]))
        rules = [
            a.chain(
                [self.totals] * VALUE_DIM + [glyph],
                [(i, self.bank[d]) for i in range(VALUE_DIM)] + [(VALUE_DIM, init)],
            )
            for d, glyph in enumerate(self.totals)
            if d
        ]
        norm = a.add(rules, tag=None)
        a.add([a.rule(self.totals, norm)])
        for _ in range(VALUE_DIM):
            a.replay(self.fold)

    def project(self, trits):
        """Sum the four head-local projections and query residual, then apply sign."""
        a = self.assembler
        self._scan((*self.partial, *self.residual), self.projected, self.output, CONTEXT_SIZE)
        actions = []
        center = 2 * (HEADS + 1)
        for i, row in enumerate(trits):
            mapping = {
                g: row[0 if n < center else 2 if n > center else 1]
                for n, g in enumerate(self.output)
            }
            actions.append((i, a.single(mapping)))
        a.add([a.chain([self.output] * CONTEXT_SIZE, actions)])

    def finish(self, staged, end):
        """Restore the record and retain six position-specific ternary outputs."""
        mapping = {**staged.saved, staged.stop: end}
        self.assembler.single(mapping, tag="rlig")
