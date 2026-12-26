"""Binary attention decoder and autoregressive generator compiled to GSUB."""

from dataclasses import dataclass
from itertools import product
from numbers import Integral

from fontTools.otlLib.builder import buildLigatureSubstSubtable

from src.font.ot import Assembler, ot, record
from src.llm import tokenizer
from src.llm.compact import (
    BOS_INDEX,
    CONTEXT_SIZE,
    DEC_HEADS,
    KEY_DIM,
    MAX_OUTPUT,
    READOUT_ROWS,
    CompactDecoder,
)
from src.llm.gsub.arithmetic import install_generator_sums, install_sums


def _binary_code(vector):
    return sum((int(value) > 0) << i for i, value in enumerate(vector))


def _contribution(key, value, weight, query):
    score = KEY_DIM - 2 * (key ^ query).bit_count()
    return value * weight * (1 << (KEY_DIM // 2 + score // 2))


def _install_readout(a, bits, codes, previous, outputs, model, stages):
    """Fold head signs and apply the model's row and code readout."""
    a.add(
        [
            buildLigatureSubstSubtable(
                {
                    tuple(bits[(code >> head) & 1] for head in range(DEC_HEADS)): codes[code]
                    for code in range(len(codes))
                }
            )
        ],
        visible=bits,
    )
    stages["codes"] = len(a.features["rlig"])
    rows = sorted(previous)
    # Keep each ligature subtable within its 16-bit internal offsets.
    rows_per_subtable = max(1, 6144 // len(codes))
    tables = []
    for first_row in range(0, len(rows), rows_per_subtable):
        mapping = {
            (previous[row], codes[code]): outputs[int(model.readout[row, code])]
            for row in rows[first_row : first_row + rows_per_subtable]
            for code in range(len(codes))
        }
        tables.append(buildLigatureSubstSubtable(mapping))
    a.add(tables, visible=(*previous.values(), *codes))
    stages["readout"] = len(a.features["rlig"])


@dataclass(frozen=True)
class DecoderProgram:
    """Glyphs and rlig boundaries for one decoder step.

    A record contains start, six context glyphs, BOS, zero to fifteen history
    glyphs, and the end glyph for that history length. Shaping preserves these
    glyphs and inserts one output token immediately before the end glyph.
    """

    start: str
    end: tuple[str, ...]
    context: tuple[dict[int, str], ...]
    bos: str
    history: dict[int, str]
    output: dict[int, str]
    terms: dict[int, str]
    last: dict[int, str]
    bits: tuple[str, str]
    codes: tuple[str, ...]
    stages: dict[str, int]

    def glyphs(self, context, prefix_tokens):
        """Create a record from six trits and at most fifteen printable token IDs."""
        context = tuple(context)
        tokens = tuple(prefix_tokens)
        if len(context) != CONTEXT_SIZE or any(
            not isinstance(v, Integral) or v not in (-1, 0, 1) for v in context
        ):
            raise ValueError("expected six trits")
        if len(tokens) >= MAX_OUTPUT or any(
            not isinstance(t, Integral) or t not in self.history for t in tokens
        ):
            raise ValueError("expected at most fifteen printable token IDs")
        return (
            self.start,
            *(self.context[i][v] for i, v in enumerate(context)),
            self.bos,
            *(self.history[t] for t in tokens),
            self.end[len(tokens)],
        )


def install_decoder(
    assembler: Assembler, model: CompactDecoder, *, prefix: str = "llm.decoder"
) -> DecoderProgram:
    """Append the decoder step and expose its input, output and stage boundaries."""
    if not isinstance(model, CompactDecoder):
        raise TypeError("model must be a CompactDecoder")
    if not isinstance(prefix, str) or not prefix:
        raise ValueError("prefix must be a nonempty string")
    if any(g.startswith(prefix + ".") for g in assembler.glyphs):
        raise ValueError("prefix is already in use")

    def glyph(name, *, internal=True):
        return assembler.glyph(f"{prefix}.{name}", internal=internal)

    start = glyph("start", internal=False)
    end = tuple(glyph(f"end.{t}", internal=False) for t in range(MAX_OUTPUT))
    context = tuple({v: glyph(f"context.{i}.{v}") for v in (-1, 0, 1)} for i in range(CONTEXT_SIZE))
    bos = glyph("bos")
    history = {t: glyph(f"history.{t}") for t in range(tokenizer.FIRST, tokenizer.VOCAB)}
    sources = (bos, *history.values())
    rows = {source: row for row, source in enumerate(sources)}
    second = {g: glyph(f"second.{row}") for g, row in rows.items()}
    latest = {g: glyph(f"latest.{row}") for g, row in rows.items()}
    prev = tuple(glyph(f"prev.{row}") for row in range(READOUT_ROWS))
    output = {t: glyph(f"output.{t}") for t in range(tokenizer.EOS, tokenizer.VOCAB)}
    pending = glyph("pending")
    query = tuple(glyph(f"query.{i}") for i in range(1 << KEY_DIM))
    kv = {
        (k, v, w): glyph(f"kv.{k}.{v}.{w}")
        for k in range(1 << KEY_DIM)
        for v in (-1, 1)
        for w in ((0, 1, 2, 4) if model.version == 2 else (1, 2, 4))
    }
    # Contributions live in a separate namespace because install_sums reserves
    # every glyph below its own prefix for carry and bit stages.
    terms = {
        v: glyph(f"contribution.term.{v}") for v in (-32, -16, -8, -4, -2, -1, 1, 2, 4, 8, 16, 32)
    }
    last = {v: glyph(f"contribution.last.{v}") for v in (-64, -32, -16, -8, -4, 4, 8, 16, 32, 64)}
    if model.version == 2:
        last.update({v: glyph(f"contribution.last.{v}") for v in (-2, -1, 1, 2)})
    code_count = 1 << DEC_HEADS
    codes = tuple(glyph(f"code.{i}") for i in range(code_count))
    stages = {}

    # Mark the latest and penultimate history entries before expanding rows.
    assembler.add(
        [
            assembler.rule(sources, assembler.single(latest), ahead=[end]),
            assembler.rule(sources, assembler.single(second), ahead=[sources, end]),
        ],
        visible=(*sources, *end),
    )

    def fields(source, weight):
        result = []
        for h in range(DEC_HEADS):
            key = _binary_code(model.keys[source, h])
            value = int(model.values[source, h])
            result.extend((kv[key, value, weight], pending))
        return result

    # Insert the step-specific query seeds after the latest source. One lookup
    # chooses the rule for the end marker, keeping the source expansion shared.
    query_rules = []
    for step in range(MAX_OUTPUT):
        mapping = {
            latest[source]: [
                latest[source],
                *(query[_binary_code(model.queries[step, row, h])] for h in range(DEC_HEADS)),
            ]
            for source, row in rows.items()
        }
        action = assembler.multi(mapping, tag=None)
        query_rules.append(assembler.rule(tuple(latest.values()), action, ahead=[end[step]]))
    assembler.add(query_rules, visible=(*latest.values(), *end))

    expansion = {}
    for i, row in enumerate(context):
        for v, source_glyph in row.items():
            expansion[source_glyph] = [source_glyph, *fields(3 * i + v + 1, 2)]
    for source_glyph, row in rows.items():
        expansion[source_glyph] = [source_glyph, *fields(BOS_INDEX + row, 1)]
        expansion[second[source_glyph]] = [source_glyph, *fields(BOS_INDEX + row, 2)]
        weight = 0 if model.version == 2 and row == 0 else 4
        expansion[latest[source_glyph]] = [
            source_glyph,
            prev[row],
            *fields(BOS_INDEX + row, weight),
        ]
    assembler.multi(expansion)

    # Each head's next slot is DEC_HEADS visible positions to the right.
    # A reverse scan propagates each seed into every source row.
    reverse = [
        record(
            ot.ReverseChainSingleSubst,
            Format=1,
            Coverage=assembler.cov([pending]),
            BacktrackCoverage=[],
            LookAheadCoverage=[assembler.cov(query)] * (DEC_HEADS - 1) + [assembler.cov([q])],
            Substitute=[q],
        )
        for q in query
    ]
    assembler.add(reverse, visible=(pending, *query))
    stages["pairs"] = len(assembler.features["rlig"])
    contributions = {}
    for (key, value, weight), source in kv.items():
        for q, qglyph in enumerate(query):
            value_sum = _contribution(key, value, weight or 1, q)
            contributions[source, qglyph] = (last if weight in (0, 4) else terms)[value_sum]
    assembler.add([buildLigatureSubstSubtable(contributions)])
    assembler.multi({q: [] for q in query})
    stages["contributions"] = len(assembler.features["rlig"])
    bits = install_sums(assembler, terms, last, prefix + ".sum")
    # install_sums ends with sign conversion and temporary-digit cleanup.
    stages["sums"] = len(assembler.features["rlig"]) - 1
    stages["bits"] = len(assembler.features["rlig"])
    _install_readout(assembler, bits, codes, dict(enumerate(prev)), output, model, stages)
    return DecoderProgram(
        start, end, context, bos, history, output, terms, last, bits, codes, stages
    )


@dataclass(frozen=True)
class GeneratorProgram:
    """Input trits, printable outputs, and stage boundaries for generation."""

    context: tuple[dict[int, str], ...]
    output: dict[int, str]
    stages: dict[str, int]

    def glyphs(self, context):
        values = tuple(context)
        if len(values) != CONTEXT_SIZE or any(
            not isinstance(value, Integral) or value not in (-1, 0, 1) for value in values
        ):
            raise ValueError("expected six trits")
        return tuple(self.context[i][value] for i, value in enumerate(values))


def _reachable_rows(model, prune):
    """Follow every non-EOS readout from BOS, preserving original row numbers."""
    if not prune:
        return tuple(range(READOUT_ROWS))
    rows = {0}
    while True:
        found = rows | {
            int(token) - tokenizer.EOS
            for row in rows
            for token in model.readout[row]
            if int(token) != tokenizer.EOS
        }
        if found == rows:
            return tuple(sorted(rows))
        rows = found


def _transpose_context(a, glyph, context, start, bos):
    """Broadcast each three-trit half into the eight head lanes."""
    half_size = CONTEXT_SIZE // 2
    triples = list(product((-1, 0, 1), repeat=half_size))
    half_count = len(triples)
    halves = [[glyph(f"half.{part}.{n}") for n in range(half_count)] for part in range(2)]
    mappings = {}
    for part in range(2):
        for n, values in enumerate(triples):
            mappings[tuple(context[half_size * part + i][v] for i, v in enumerate(values))] = (
                halves[part][n]
            )
    a.add(
        [buildLigatureSubstSubtable(mappings)], visible=[g for row in context for g in row.values()]
    )
    left = [[glyph(f"left.{h}.{n}") for n in range(half_count)] for h in range(DEC_HEADS)]
    right = [[glyph(f"right.{h}.{n}") for n in range(half_count)] for h in range(DEC_HEADS)]
    pending = [glyph(f"pending.{h}") for h in range(DEC_HEADS)]
    a.multi(
        {
            halves[0][n]: [
                start,
                bos,
                *(g for h in range(DEC_HEADS) for g in (left[h][n], pending[h])),
            ]
            for n in range(half_count)
        }
    )
    broadcast = [
        record(
            ot.ReverseChainSingleSubst,
            Format=1,
            Coverage=a.cov(pending),
            BacktrackCoverage=[],
            LookAheadCoverage=[a.cov((halves[1][n], *(right[h][n] for h in range(DEC_HEADS))))],
            Substitute=[right[h][n] for h in range(DEC_HEADS)],
        )
        for n in range(half_count)
    ]
    a.add(broadcast, visible=(*pending, *halves[1], *(g for family in right for g in family)))

    return half_size, triples, half_count, halves, left, right


def install_generator(
    assembler: Assembler,
    model: CompactDecoder,
    *,
    trits=None,
    prune=True,
    prefix: str = "llm.decoder",
) -> GeneratorProgram:
    """Generate up to sixteen tokens within one GSUB shaping operation.

    By default, glyphs() supplies six trits. Passing the encoder's trit rows
    connects validated prompt records to the same generator.
    """
    if trits is not None:
        if len(trits) != CONTEXT_SIZE or any(len(row) != 3 for row in trits):
            raise ValueError("expected six rows of three trit glyphs")
        names = [glyph for row in trits for glyph in row]
        if len(set(names)) != len(names) or set(names) - assembler.glyphs.keys():
            raise ValueError("trit glyphs must be distinct and registered")
        if set(names) - assembler.marks:
            raise ValueError("trit glyphs must be marks")

    if not isinstance(model, CompactDecoder):
        raise TypeError("model must be a CompactDecoder")
    if not isinstance(prefix, str) or not prefix:
        raise ValueError("prefix must be a nonempty string")
    if any(g.startswith(prefix + ".") for g in assembler.glyphs):
        raise ValueError("prefix is already in use")

    def glyph(name, internal=True):
        return assembler.glyph(f"{prefix}.{name}", internal=internal)

    row_ids = _reachable_rows(model, prune)
    context: tuple[dict[int, str], ...] = (
        tuple({v: glyph(f"context.{i}.{v}") for v in (-1, 0, 1)} for i in range(CONTEXT_SIZE))
        if trits is None
        else tuple(dict(zip((-1, 0, 1), row, strict=True)) for row in trits)
    )
    start = glyph("start", False)
    end = glyph("end", False)
    output = {r + tokenizer.EOS: glyph(f"output.{r + tokenizer.EOS}") for r in row_ids if r}
    prev = {r: glyph(f"prev.{r}") for r in row_ids}
    read = {r: glyph(f"read.{r}") for r in row_ids}
    slots = [glyph(f"slot.{h}") for h in range(DEC_HEADS)]
    arrived = [{r: glyph(f"arrived.{h}.{r}") for r in row_ids} for h in range(DEC_HEADS)]
    half_size, triples, half_count, halves, left, right = _transpose_context(
        assembler, glyph, context, start, prev[0]
    )

    # Each lane retains two context halves and the generated history keys.
    # Recent history has weight two for one step, then becomes weight one.
    history_key, recent_key = range(2)
    ordinary_term, latest_term = range(2)
    kv = {
        (k, v, kind): glyph(f"kv.{k}.{v}.{kind}")
        for k in range(1 << KEY_DIM)
        for v in (-1, 1)
        for kind in (history_key, recent_key)
    }

    def field(source, head, kind):
        return kv[_binary_code(model.keys[source, head]), int(model.values[source, head]), kind]

    expansion = {}
    for h in range(DEC_HEADS):
        for n in range(half_count):
            expansion[right[h][n]] = [right[h][n], slots[h]]
    expansion.update({halves[1][n]: [end] for n in range(half_count)})
    assembler.multi(expansion)

    terms = (-32, -16, -8, -4, -2, -1, 1, 2, 4, 8, 16, 32)
    last = (-64, -32, -16, -8, -4, 4, 8, 16, 32, 64)
    if model.version == 2:
        last = (*last, -2, -1, 1, 2)

    def context_half(offset, name):
        """Share work glyphs with identical contributions for every query."""
        signatures = {}
        lanes = []
        for h in range(DEC_HEADS):
            row = []
            for trit_values in triples:
                sources = [3 * (i + offset) + value + 1 for i, value in enumerate(trit_values)]
                keys = [
                    (_binary_code(model.keys[source, h]), int(model.values[source, h]))
                    for source in sources
                ]
                signature = tuple(
                    sum(_contribution(key, value, 2, q) for key, value in keys)
                    for q in range(1 << KEY_DIM)
                )
                if signature not in signatures:
                    signatures[signature] = glyph(f"{name}.{len(signatures)}")
                row.append(signatures[signature])
            lanes.append(row)
        return lanes, {glyph: signature for signature, glyph in signatures.items()}

    # A reverse substitution selects each half's sum using this step's query.
    local, local_sums = context_half(0, "local")
    right_local, right_sums = context_half(half_size, "right_local")
    first = {
        v: glyph(f"contribution.first.{v}")
        for v in sorted({v for s in local_sums.values() for v in s})
    }
    values = [(kind, n) for kind, table in enumerate((terms, last)) for n in table]
    pair_keys = {(kind, n, q) for kind, n in values for q in range(1 << KEY_DIM)}
    pair_keys.update(
        (ordinary_term, value, q) for s in right_sums.values() for q, value in enumerate(s)
    )
    paired = {(kind, n, q): glyph(f"paired.{kind}.{n}.{q}") for kind, n, q in sorted(pair_keys)}
    work = {(k, v, kind): glyph(f"work.{k}.{v}.{kind}") for k, v, kind in kv}
    all_arrived = tuple(g for family in arrived for g in family.values())
    broadcast_rules = []
    for r in row_ids:
        action = assembler.single({slots[h]: arrived[h][r] for h in range(DEC_HEADS)})
        broadcast_rules.append(
            assembler.rule(
                slots, action, back=[(prev[r], *(arrived[h][r] for h in range(DEC_HEADS)))]
            )
        )
    broadcast_lookup = assembler.add(
        broadcast_rules, visible=(*slots, *prev.values(), *all_arrived), tag=None
    )
    expand = {
        source: [kv[k, v, history_key], work[k, v, kind]] for (k, v, kind), source in kv.items()
    }
    expand.update(
        {
            right[h][n]: [right[h][n], right_local[h][n]]
            for h in range(DEC_HEADS)
            for n in range(half_count)
        }
    )
    expand.update(
        {left[h][n]: [left[h][n], local[h][n]] for h in range(DEC_HEADS) for n in range(half_count)}
    )
    expand.update(
        {prev[r]: ([output[r + tokenizer.EOS], read[r]] if r else [read[r]]) for r in row_ids}
    )
    expand_lookup = assembler.multi(expand, tag=None)
    input_set = set(work.values()) | local_sums.keys() | right_sums.keys()
    ordered_inputs = tuple(g for g in assembler.glyphs if g in input_set)
    reverse = []
    for q in range(1 << KEY_DIM):
        substitutions = {g: first[signature[q]] for g, signature in local_sums.items()}
        substitutions.update(
            {g: paired[ordinary_term, signature[q], q] for g, signature in right_sums.items()}
        )
        for (key, value, kind), source in work.items():
            weight = 1 if kind == history_key else 2
            contribution = _contribution(key, value, weight, q)
            substitutions[source] = paired[ordinary_term, contribution, q]
        reverse.append(
            record(
                ot.ReverseChainSingleSubst,
                Format=1,
                Coverage=assembler.cov(ordered_inputs),
                BacktrackCoverage=[],
                LookAheadCoverage=[
                    assembler.cov(tuple(g for (k, n, z), g in paired.items() if z == q))
                ],
                Substitute=[substitutions[g] for g in ordered_inputs],
            )
        )
    pair_lookup = assembler.add(
        reverse, visible=(*ordered_inputs, *paired.values(), *slots), tag=None
    )

    def prepare_step(step):
        # Copy the previous row into each lane and seed that lane with its
        # step-specific query and latest-source contribution.
        assembler.replay(broadcast_lookup)
        assembler.replay(expand_lookup)
        arrive_map = {}
        for h in range(DEC_HEADS):
            for r in row_ids:
                q = _binary_code(model.queries[step, r, h])
                source = BOS_INDEX + r
                key = _binary_code(model.keys[source, h])
                value = int(model.values[source, h])
                weight = 1 if step == 0 and model.version == 2 else 4
                contribution = _contribution(key, value, weight, q)
                arrive_map[arrived[h][r]] = [
                    field(source, h, recent_key),
                    paired[latest_term, contribution, q],
                    slots[h],
                ]
        assembler.multi(arrive_map)
        assembler.replay(pair_lookup)

    prepare_step(0)
    # Arithmetic and readout are shared across all sixteen positions.
    arithmetic_start = len(assembler.features["rlig"])
    paired_terms = {g: n for (k, n, q), g in paired.items() if k == ordinary_term}
    paired_last = {paired[latest_term, n, q]: n for n in last for q in range(1 << KEY_DIM)}
    bits = install_generator_sums(
        assembler,
        paired_terms,
        paired_last,
        {g: n for n, g in first.items()},
        prefix + ".sum",
        boundaries=slots,
    )
    stages = {"sums": len(assembler.features["rlig"]) - 1, "bits": len(assembler.features["rlig"])}
    codes = [glyph(f"code.{i}") for i in range(1 << DEC_HEADS)]
    stopped = glyph("stopped")
    next_tokens = {tokenizer.EOS: stopped} | {r + tokenizer.EOS: prev[r] for r in row_ids if r}
    _install_readout(assembler, bits, codes, read, next_tokens, model, stages)
    persistent = (
        *kv.values(),
        *slots,
        *(g for row in left for g in row),
        *(g for row in right for g in row),
    )
    # EOS immediately removes all lane state for the stopped record.
    drop = assembler.multi({g: [] for g in persistent}, tag=None)
    assembler.add(
        [assembler.rule(persistent, drop, back=[stopped])],
        visible=(stopped, *persistent),
    )
    arithmetic_end = len(assembler.features["rlig"])
    stages["pairs"] = arithmetic_start
    stages["contributions"] = arithmetic_start
    for step in range(1, MAX_OUTPUT):
        prepare_step(step)
        assembler.repeat(arithmetic_start, arithmetic_end)
    assembler.multi(
        {
            **{g: [] for g in (start, end, stopped, *persistent)},
            **{prev[r]: ([output[r + tokenizer.EOS]] if r else []) for r in row_ids},
        }
    )
    return GeneratorProgram(context, output, stages)
