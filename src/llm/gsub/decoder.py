"""Single-step binary attention decoder compiled to GSUB."""

from dataclasses import dataclass
from numbers import Integral

from fontTools.otlLib.builder import buildLigatureSubstSubtable

from ...font.ot import Assembler, ot, record
from .. import tokenizer
from ..compact import (
    BOS_INDEX,
    CONTEXT_SIZE,
    DEC_HEADS,
    KEY_DIM,
    MAX_OUTPUT,
    READOUT_ROWS,
    CompactDecoder,
)
from .arithmetic import install_sums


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
    a = assembler

    def glyph(name, *, internal=True):
        return a.glyph(f"{prefix}.{name}", internal=internal)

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
        for w in (1, 2, 4)
    }
    # Contributions live in a separate namespace because install_sums reserves
    # every glyph below its own prefix for carry and bit stages.
    terms = {
        v: glyph(f"contribution.term.{v}") for v in (-32, -16, -8, -4, -2, -1, 1, 2, 4, 8, 16, 32)
    }
    last = {v: glyph(f"contribution.last.{v}") for v in (-64, -32, -16, -8, -4, 4, 8, 16, 32, 64)}
    code_count = 1 << DEC_HEADS
    codes = tuple(glyph(f"code.{i}") for i in range(code_count))
    stages = {}

    # Mark the latest and penultimate history entries before expanding rows.
    a.add(
        [
            a.rule(sources, a.single(latest), ahead=[end]),
            a.rule(sources, a.single(second), ahead=[sources, end]),
        ],
        visible=(*sources, *end),
    )

    def binary_code(vector):
        return sum((int(value) > 0) << i for i, value in enumerate(vector))

    def fields(source, weight):
        result = []
        for h in range(DEC_HEADS):
            key = binary_code(model.keys[source, h])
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
                *(query[binary_code(model.queries[step, row, h])] for h in range(DEC_HEADS)),
            ]
            for source, row in rows.items()
        }
        action = a.multi(mapping, tag=None)
        query_rules.append(a.rule(tuple(latest.values()), action, ahead=[end[step]]))
    a.add(query_rules, visible=(*latest.values(), *end))

    expansion = {}
    for i, row in enumerate(context):
        for v, source_glyph in row.items():
            expansion[source_glyph] = [source_glyph, *fields(3 * i + v + 1, 2)]
    for source_glyph, row in rows.items():
        expansion[source_glyph] = [source_glyph, *fields(BOS_INDEX + row, 1)]
        expansion[second[source_glyph]] = [source_glyph, *fields(BOS_INDEX + row, 2)]
        expansion[latest[source_glyph]] = [source_glyph, prev[row], *fields(BOS_INDEX + row, 4)]
    a.multi(expansion)

    # Each head's next slot is DEC_HEADS visible positions to the right.
    # A reverse scan propagates each seed into every source row.
    reverse = [
        record(
            ot.ReverseChainSingleSubst,
            Format=1,
            Coverage=a.cov([pending]),
            BacktrackCoverage=[],
            LookAheadCoverage=[a.cov(query)] * (DEC_HEADS - 1) + [a.cov([q])],
            Substitute=[q],
        )
        for q in query
    ]
    a.add(reverse, visible=(pending, *query))
    stages["pairs"] = len(a.features["rlig"])
    contributions = {}
    for (key, value, weight), source in kv.items():
        for q, qglyph in enumerate(query):
            score = KEY_DIM - 2 * (key ^ q).bit_count()
            value_sum = value * weight * (1 << (KEY_DIM // 2 + score // 2))
            contributions[source, qglyph] = (last if weight == 4 else terms)[value_sum]
    a.add([buildLigatureSubstSubtable(contributions)])
    a.multi({q: [] for q in query})
    stages["contributions"] = len(a.features["rlig"])
    bits = install_sums(a, terms, last, prefix + ".sum")
    # install_sums ends with sign conversion and temporary-digit cleanup.
    stages["sums"] = len(a.features["rlig"]) - 1
    stages["bits"] = len(a.features["rlig"])
    fold = {
        tuple(bits[(code >> h) & 1] for h in range(DEC_HEADS)): codes[code]
        for code in range(code_count)
    }
    a.add([buildLigatureSubstSubtable(fold)], visible=bits)
    stages["codes"] = len(a.features["rlig"])
    readout = []
    # Bound each ligature subtable to keep its internal offsets within Offset16.
    rows_per_subtable = max(1, 6144 // code_count)
    for first in range(0, READOUT_ROWS, rows_per_subtable):
        mapping = {
            (prev[row], codes[code]): output[int(model.readout[row, code])]
            for row in range(first, min(first + rows_per_subtable, READOUT_ROWS))
            for code in range(code_count)
        }
        readout.append(buildLigatureSubstSubtable(mapping))
    a.add(readout, visible=(*prev, *codes))
    stages["readout"] = len(a.features["rlig"])
    return DecoderProgram(
        start, end, context, bos, history, output, terms, last, bits, codes, stages
    )
