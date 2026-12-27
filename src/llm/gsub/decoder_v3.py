"""Compact GSUB compiler for the version-three bilinear decoder."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

import numpy as np
from fontTools.otlLib.builder import buildLigatureSubstSubtable
from numpy.typing import ArrayLike

from src.font.ot import Assembler, ot, record
from src.llm.gsub.arithmetic import install_generator_sums
from src.llm.v3 import MAX_OUTPUT, BilinearSubwordDecoder

_MAX_SUBTABLE_ROWS: Final[int] = 6144


def _binary_code(vector: ArrayLike) -> int:
    values = np.asarray(vector).tolist()
    return sum((int(value) > 0) << index for index, value in enumerate(values))


def _reachable_rows(model: BilinearSubwordDecoder, prune: bool) -> tuple[int, ...]:
    """Follow every non-EOS readout from BOS, preserving original row numbers."""
    rows = len(model.vocab) + 1
    if not prune:
        return tuple(range(rows))
    reachable = {0}
    while True:
        found = reachable | {
            int(token) for row in reachable for token in model.readout[row] if int(token) != 0
        }
        if found == reachable:
            return tuple(sorted(reachable))
        reachable = found


def _context_signature(
    model: BilinearSubwordDecoder, crumb: int, head: int, value: int
) -> tuple[int, ...]:
    """Return one two-channel context contribution for every binary query."""
    channels = (2 * crumb, 2 * crumb + 1)
    result = []
    for query_code in range(1 << model.key_dim):
        query = np.asarray(
            [1 if query_code & (1 << index) else -1 for index in range(model.key_dim)],
            dtype=np.int64,
        )
        result.append(
            2
            * sum(
                (2 * ((value >> offset) & 1) - 1)
                * int(np.dot(query, model.ctx_weights[channel, head]))
                for offset, channel in enumerate(channels)
            )
        )
    return tuple(result)


def _max_abs_sum(model: BilinearSubwordDecoder, rows: tuple[int, ...]) -> int:
    """Find the exact largest signed attention sum over reachable histories."""
    row_index = {row: index for index, row in enumerate(rows)}
    row_count = len(rows)
    predecessors = tuple(
        tuple(
            row_index[source]
            for source in rows
            for token in model.readout[source]
            if int(token) == row and int(token) != 0 and int(token) in row_index
        )
        for row in rows
    )
    query_codes = np.asarray(
        [
            _binary_code(model.queries[step, row, head])
            for step in range(model.max_steps)
            for row in rows
            for head in range(model.heads)
        ],
        dtype=np.int64,
    ).reshape(model.max_steps, row_count, model.heads)
    max_abs = 0
    for head in range(model.heads):
        for query_code in np.unique(query_codes[:, :, head]):
            signs = np.asarray(
                [1 if query_code & (1 << index) else -1 for index in range(model.key_dim)],
                dtype=np.int64,
            )
            values = np.asarray(
                [int(np.dot(signs, model.hist_weights[row, head])) for row in rows],
                dtype=np.int64,
            )
            path_min = [np.full(row_count, 10**9, dtype=np.int64)]
            path_max = [np.full(row_count, -(10**9), dtype=np.int64)]
            path_min[0][row_index[0]] = 0
            path_max[0][row_index[0]] = 0
            for _ in range(model.max_steps - 1):
                low = np.full(row_count, 10**9, dtype=np.int64)
                high = np.full(row_count, -(10**9), dtype=np.int64)
                for target_index, source_indices in enumerate(predecessors):
                    if source_indices:
                        source = np.asarray(source_indices, dtype=np.int64)
                        low[target_index] = np.min(path_min[-1][source]) + values[target_index]
                        high[target_index] = np.max(path_max[-1][source]) + values[target_index]
                path_min.append(low)
                path_max.append(high)
            context = 2 * sum(
                abs(int(np.dot(signs, model.ctx_weights[channel, head])))
                for channel in range(model.channels)
            )
            for step in range(model.max_steps):
                for row in rows:
                    if query_codes[step, row_index[row], head] != query_code:
                        continue
                    target = row_index[row]
                    if step == 0:
                        history_min = history_max = int(values[row_index[0]])
                    elif step == 1:
                        history_min = history_max = int(
                            2 * values[row_index[0]] + 4 * values[target]
                        )
                    else:
                        candidates_min = [
                            int(path_min[step - 1][source])
                            + int(values[source])
                            + 4 * int(values[target])
                            + int(values[row_index[0]])
                            for source in predecessors[target]
                            if path_min[step - 1][source] < 10**9
                        ]
                        candidates_max = [
                            int(path_max[step - 1][source])
                            + int(values[source])
                            + 4 * int(values[target])
                            + int(values[row_index[0]])
                            for source in predecessors[target]
                            if path_max[step - 1][source] > -(10**9)
                        ]
                        history_min = min(candidates_min, default=0)
                        history_max = max(candidates_max, default=0)
                    bias = int(model.head_bias[head])
                    max_abs = max(
                        max_abs,
                        abs(-context + history_min + bias),
                        abs(-context + history_max + bias),
                        abs(context + history_min + bias),
                        abs(context + history_max + bias),
                    )
    return max_abs


@dataclass(frozen=True)
class V3GeneratorProgram:
    """The public glyphs emitted by the compact version-three generator."""

    bits: tuple[tuple[str, str], ...]
    output: dict[int, str]
    stages: dict[str, int]

    def glyphs(self, bit_values: ArrayLike) -> tuple[str, ...]:
        """Return the bit glyph for each channel in ascending channel order."""
        values = np.asarray(bit_values)
        if values.shape != (len(self.bits),) or np.any((values != 0) & (values != 1)):
            raise ValueError("expected binary decoder bits")
        return tuple(pair[int(value)] for pair, value in zip(self.bits, values, strict=True))


def install_v3_generator(
    assembler: Assembler,
    model: BilinearSubwordDecoder,
    *,
    bits: Sequence[tuple[str, str]] | None = None,
    prune: bool = True,
    prefix: str = "llm.decoder",
) -> V3GeneratorProgram:
    """Compile the compact bilinear decoder and its sixteen-character output cap."""
    if not isinstance(model, BilinearSubwordDecoder):
        raise TypeError("model must be a BilinearSubwordDecoder")
    if not isinstance(prefix, str) or not prefix:
        raise ValueError("prefix must be a nonempty string")
    if any(name.startswith(prefix + ".") for name in assembler.glyphs):
        raise ValueError("prefix is already in use")
    if model.channels % 2:
        raise ValueError("decoder channels must be even")

    def glyph(name: str, *, internal: bool = True) -> str:
        return assembler.glyph(f"{prefix}.{name}", internal=internal)

    if bits is None:
        bit_pairs: tuple[tuple[str, str], ...] = tuple(
            (glyph(f"bit.{channel}.0"), glyph(f"bit.{channel}.1"))
            for channel in range(model.channels)
        )
    else:
        bit_pairs = tuple((pair[0], pair[1]) for pair in bits)
        if len(bit_pairs) != model.channels or any(len(pair) != 2 for pair in bit_pairs):
            raise ValueError("expected one binary glyph pair per decoder channel")
        flat_bits = tuple(bit for pair in bit_pairs for bit in pair)
        if len(set(flat_bits)) != len(flat_bits) or set(flat_bits) - assembler.glyphs.keys():
            raise ValueError("decoder bit glyphs must be distinct and registered")
        if set(flat_bits) - assembler.marks:
            raise ValueError("decoder bit glyphs must be marks")

    row_ids = _reachable_rows(model, prune)
    heads = model.heads
    key_count = 1 << model.key_dim
    crumb_count = model.channels // 2
    start = glyph("start", internal=False)
    end = glyph("end", internal=False)
    prev = {row: glyph(f"prev.{row}") for row in row_ids}
    read = {row: glyph(f"read.{row}") for row in row_ids}
    output_chars = sorted(
        {ord(character) for row in row_ids if row for character in model.vocab[row - 1]}
    )
    output = {code: glyph(f"output.{code}") for code in output_chars}

    crumbs = [
        [glyph(f"crumb.{index}.{value}") for value in range(4)] for index in range(crumb_count)
    ]
    assembler.add(
        [
            buildLigatureSubstSubtable(
                {
                    (
                        bit_pairs[2 * index][value & 1],
                        bit_pairs[2 * index + 1][(value >> 1) & 1],
                    ): crumbs[index][value]
                    for index in range(crumb_count)
                    for value in range(4)
                }
            )
        ],
        visible=tuple(bit for pair in bit_pairs for bit in pair),
    )
    lanes = [
        [[glyph(f"lane.{index}.{head}.{value}") for value in range(4)] for head in range(heads)]
        for index in range(crumb_count)
    ]
    pending = [
        [glyph(f"pending.{index}.{head}") for head in range(heads)]
        for index in range(1, crumb_count)
    ]
    slots = [glyph(f"slot.{head}") for head in range(heads)]
    assembler.multi(
        {
            crumbs[0][value]: [
                start,
                prev[0],
                *(
                    glyph_value
                    for head in range(heads)
                    for glyph_value in (
                        lanes[0][head][value],
                        *(pending[index - 1][head] for index in range(1, crumb_count)),
                        slots[head],
                    )
                ),
            ]
            for value in range(4)
        }
    )
    for index in range(1, crumb_count):
        assembler.add(
            [
                record(
                    ot.ReverseChainSingleSubst,
                    Format=1,
                    Coverage=assembler.cov(pending[index - 1]),
                    BacktrackCoverage=[],
                    LookAheadCoverage=[
                        assembler.cov(
                            (
                                crumbs[index][value],
                                *tuple(lanes[index][head][value] for head in range(heads)),
                            )
                        )
                    ],
                    Substitute=[lanes[index][head][value] for head in range(heads)],
                )
                for value in range(4)
            ],
            visible=(
                *pending[index - 1],
                *crumbs[index],
                *(glyph_value for row in lanes[index] for glyph_value in row),
            ),
        )
    assembler.multi(
        {
            crumb: ([] if index < crumb_count - 1 else [end])
            for index, row in enumerate(crumbs[1:], 1)
            for crumb in row
        }
    )

    history_key, recent_key = range(2)
    first_signatures = {
        _context_signature(model, index, head, value)
        for head in range(heads)
        for value in range(4)
        for index in (0,)
    }
    mid_signatures = {
        signature
        for head in range(heads)
        for value in range(4)
        for index in range(1, crumb_count)
        for signature in [_context_signature(model, index, head, value)]
        if any(signature)
    }
    first_work = {
        signature: glyph(f"first.work.{index}")
        for index, signature in enumerate(sorted(first_signatures))
    }
    mid_work = {
        signature: glyph(f"mid.work.{index}")
        for index, signature in enumerate(sorted(mid_signatures))
    }

    vectors = {
        vector
        for row in row_ids
        for head in range(heads)
        for vector in [tuple(int(value) for value in model.hist_weights[row, head])]
        if any(vector)
    }
    kv = {
        (vector, kind): glyph(f"kv.{kind}.{index}")
        for index, vector in enumerate(sorted(vectors))
        for kind in (history_key, recent_key)
    }
    work_kv = {
        (vector, kind): glyph(f"work.kv.{kind}.{index}")
        for index, vector in enumerate(sorted(vectors))
        for kind in (history_key, recent_key)
    }
    q_slot = glyph("q.slot")
    q_emit = tuple(glyph(f"q.{query}") for query in range(key_count))

    first_values = {
        signature[query] for signature in first_signatures for query in range(key_count)
    }
    ordinary_values = {
        signature[query] for signature in mid_signatures for query in range(key_count)
    }
    ordinary_values.update(
        weight
        * sum((1 if query & (1 << index) else -1) * vector[index] for index in range(model.key_dim))
        for vector in vectors
        for weight in (1, 2)
        for query in range(key_count)
    )
    last_values = {
        (1 if step == 0 else 4)
        * sum((1 if query & (1 << index) else -1) * vector[index] for index in range(model.key_dim))
        + int(model.head_bias[head])
        for step in range(model.max_steps)
        for row in row_ids
        for head in range(heads)
        for query in [_binary_code(model.queries[step, row, head])]
        for vector in [tuple(int(value) for value in model.hist_weights[row, head])]
    }
    if not ordinary_values:
        ordinary_values = {0}
    first_term = {value: glyph(f"first.term.{value}") for value in sorted(first_values)}
    ordinary_term = {value: glyph(f"ordinary.term.{value}") for value in sorted(ordinary_values)}
    last_term = {value: glyph(f"last.term.{value}") for value in sorted(last_values)}

    expand: dict[str, list[str]] = {}
    for index in range(crumb_count):
        for head in range(heads):
            for value in range(4):
                signature = _context_signature(model, index, head, value)
                if index == 0:
                    expand[lanes[index][head][value]] = [
                        lanes[index][head][value],
                        first_work[signature],
                        q_slot,
                    ]
                elif any(signature):
                    expand[lanes[index][head][value]] = [
                        lanes[index][head][value],
                        mid_work[signature],
                        q_slot,
                    ]
    for vector in vectors:
        for kind in (history_key, recent_key):
            expand[kv[vector, kind]] = [
                kv[vector, history_key],
                work_kv[vector, kind],
                q_slot,
            ]
    for row in row_ids:
        expand[prev[row]] = (
            [read[row]]
            if row == 0
            else [*(output[ord(character)] for character in model.vocab[row - 1]), read[row]]
        )
    expand_lookup = assembler.multi(expand, tag=None)

    all_arrived = tuple(glyph(f"arrived.{head}.{row}") for head in range(heads) for row in row_ids)
    arrived = {
        (head, row): glyph(f"arrived.{head}.{row}") for head in range(heads) for row in row_ids
    }
    broadcast_rules = []
    for row in row_ids:
        action = assembler.single({slots[head]: arrived[head, row] for head in range(heads)})
        broadcast_rules.append(
            assembler.rule(
                slots,
                action,
                back=[(prev[row], *(arrived[head, row] for head in range(heads)))],
            )
        )
    broadcast_lookup = assembler.add(
        broadcast_rules,
        visible=(*slots, *prev.values(), *all_arrived),
        tag=None,
    )

    ordered_work = (*first_work.values(), *mid_work.values(), *work_kv.values())
    propagate_q = assembler.add(
        [
            record(
                ot.ReverseChainSingleSubst,
                Format=1,
                Coverage=assembler.cov([q_slot]),
                BacktrackCoverage=[],
                LookAheadCoverage=[assembler.cov([q_emit[query]])],
                Substitute=[q_emit[query]],
            )
            for query in range(key_count)
        ],
        visible=(q_slot, *q_emit, *slots),
        tag=None,
    )
    eval_tables = []
    for query in range(key_count):
        substitutions = {
            work: first_term[signature[query]] for signature, work in first_work.items()
        }
        substitutions.update(
            {work: ordinary_term[signature[query]] for signature, work in mid_work.items()}
        )
        substitutions.update(
            {
                work: ordinary_term[
                    (1 if kind == history_key else 2)
                    * sum(
                        (1 if query & (1 << index) else -1) * vector[index]
                        for index in range(model.key_dim)
                    )
                ]
                for (vector, kind), work in work_kv.items()
            }
        )
        eval_tables.append(
            record(
                ot.ReverseChainSingleSubst,
                Format=1,
                Coverage=assembler.cov(ordered_work),
                BacktrackCoverage=[],
                LookAheadCoverage=[assembler.cov([q_emit[query]])],
                Substitute=[substitutions[source] for source in ordered_work],
            )
        )
    eval_contrib = assembler.add(
        eval_tables,
        visible=(*ordered_work, *q_emit),
        tag=None,
    )
    drop_q = assembler.multi({query: [] for query in q_emit}, tag=None)

    def prepare_step(step: int) -> None:
        assembler.replay(broadcast_lookup)
        assembler.replay(expand_lookup)
        arrive_map: dict[str, list[str]] = {}
        for head in range(heads):
            for row in row_ids:
                vector = tuple(int(value) for value in model.hist_weights[row, head])
                target = [
                    last_term[
                        (1 if step == 0 else 4)
                        * int(
                            np.dot(
                                model.queries[step, row, head],
                                model.hist_weights[row, head],
                            )
                        )
                        + int(model.head_bias[head])
                    ],
                    q_emit[_binary_code(model.queries[step, row, head])],
                    slots[head],
                ]
                if any(vector):
                    target.insert(0, kv[vector, recent_key])
                arrive_map[arrived[head, row]] = target
        assembler.multi(arrive_map)
        assembler.replay(propagate_q)
        assembler.replay(eval_contrib)
        assembler.replay(drop_q)

    prepare_step(0)
    arithmetic_start = len(assembler.features["rlig"])
    sum_bits = install_generator_sums(
        assembler,
        {glyph_value: value for value, glyph_value in ordinary_term.items()},
        {glyph_value: value for value, glyph_value in last_term.items()},
        {glyph_value: value for value, glyph_value in first_term.items()},
        f"{prefix}.sum",
        boundaries=slots,
        high_bias=max(16, (_max_abs_sum(model, row_ids) + 31) // 32 + 1),
    )
    stages = {
        "crumbs": 1,
        "transpose": len(assembler.features["rlig"]),
        "contributions": arithmetic_start,
        "sums": len(assembler.features["rlig"]) - 1,
        "bits": len(assembler.features["rlig"]),
    }

    codes = tuple(glyph(f"code.{code}") for code in range(1 << heads))
    assembler.add(
        [
            buildLigatureSubstSubtable(
                {
                    tuple(sum_bits[(code >> head) & 1] for head in range(heads)): codes[code]
                    for code in range(len(codes))
                }
            )
        ],
        visible=sum_bits,
    )
    stages["codes"] = len(assembler.features["rlig"])
    stopped = glyph("stopped")
    rows = sorted(row_ids)
    rows_per_subtable = max(1, _MAX_SUBTABLE_ROWS // len(codes))
    readout_tables = [
        buildLigatureSubstSubtable(
            {
                (read[row], codes[code]): (
                    stopped
                    if int(model.readout[row, code]) == 0
                    else prev[int(model.readout[row, code])]
                )
                for row in rows[first_row : first_row + rows_per_subtable]
                for code in range(len(codes))
            }
        )
        for first_row in range(0, len(rows), rows_per_subtable)
    ]
    assembler.add(
        readout_tables,
        visible=(*read.values(), *codes),
    )
    stages["readout"] = len(assembler.features["rlig"])

    all_lanes = tuple(glyph_value for row in lanes for family in row for glyph_value in family)
    persistent = (*kv.values(), *slots, *all_lanes)
    drop_persistent = assembler.multi({glyph_value: [] for glyph_value in persistent}, tag=None)
    assembler.add(
        [assembler.rule(persistent, drop_persistent, back=[stopped])],
        visible=(stopped, *persistent),
    )
    arithmetic_end = len(assembler.features["rlig"])
    for step in range(1, model.max_steps):
        prepare_step(step)
        assembler.repeat(arithmetic_start, arithmetic_end)

    assembler.multi(
        {
            prev[row]: (
                [] if row == 0 else [output[ord(character)] for character in model.vocab[row - 1]]
            )
            for row in row_ids
        }
    )
    outputs = tuple(output.values())
    drop_out = assembler.multi({glyph_value: [] for glyph_value in outputs}, tag=None)
    assembler.add(
        [
            assembler.rule(
                outputs,
                drop_out,
                back=[outputs] * MAX_OUTPUT,
            )
        ],
        visible=(start, *outputs, end),
    )
    assembler.multi({glyph_value: [] for glyph_value in (start, end, stopped, *persistent)})
    return V3GeneratorProgram(bit_pairs, output, stages)
