"""Compile the four-head GSUB encoder."""

from collections.abc import Mapping, Sequence

import numpy as np

from src.font.ot import Assembler
from src.llm.compact import (
    ASCII_COUNT,
    CHUNK_SIZE,
    CONTEXT_SIZE,
    ENC_LEN,
    HEADS,
    POSITION_WEIGHTS,
    VALUE_DIM,
    CompactEncoder,
    context_ids,
)
from src.llm.gsub.arithmetic import HeadReduction
from src.llm.gsub.layout import ChunkInput, stage_chunks


def _select_chunk(
    assembler: Assembler, staged: ChunkInput, roles: Sequence[tuple[str, ...]], pad: str
) -> None:
    """Right-align up to eight keys so the last active token supplies the query."""
    context = tuple(g for row in staged.trits for g in row)
    select = [assembler.single(dict(zip(staged.tokens, role, strict=True))) for role in roles]
    rules = []
    for n in range(CHUNK_SIZE, 0, -1):
        missing = CHUNK_SIZE - n
        actions = [(CONTEXT_SIZE + i, select[missing + i]) for i in range(n)]
        if missing:
            padding = assembler.multi(
                {g: [g] + [pad] * missing for g in staged.trits[-1]}, tag=None
            )
            actions.append((CONTEXT_SIZE - 1, padding))
        rules.append(
            assembler.chain(
                [context] * CONTEXT_SIZE + [staged.tokens] * n,
                actions,
                ahead=[staged.stop] if missing else [],
            )
        )
    assembler.add(rules, visible=(*context, *staged.tokens, staged.stop))


def _attention_rows(
    assembler: Assembler,
    model: CompactEncoder,
    staged: ChunkInput,
    roles: Sequence[tuple[str, ...]],
    pad: str,
    reduction: HeadReduction,
    prefix: str,
) -> list[str]:
    """Fuse each Q/K pair into four weight/V patterns, independent of other tokens."""
    context = [g for row in staged.trits for g in row]
    sources: list[tuple[str, int, int | None]] = [
        (g, (ASCII_COUNT if model.version == 1 else 0) + i, None) for i, g in enumerate(context)
    ]
    for position, role in enumerate(roles[:-1]):
        sources.extend(
            (
                g,
                i if model.version == 1 else 3 * CONTEXT_SIZE + position * ASCII_COUNT + i,
                position,
            )
            for i, g in enumerate(role)
        )
    bias = [assembler.glyph(f"{prefix}.skip.{i}") for i in range(ASCII_COUNT)]
    patterns = {}
    expansion = {}
    bits = (model.values > 0).astype(int) @ (1 << np.arange(VALUE_DIM))
    for last, terms in enumerate((reduction.term, reduction.last)):
        for weight in (0, 1, 2, 4, 8) if model.version == 1 else (0, 1, 2, 4):
            for mask in range(1 << VALUE_DIM) if weight else [0]:
                key = last, weight, mask
                glyph = assembler.glyph(f"{prefix}.pattern.{last}.{weight}.{mask}")
                patterns[key] = glyph
                # Individual masked heads retain zero slots so the interleaved
                # reduction rows stay aligned across all four heads.
                expansion[glyph] = [
                    terms[weight if mask & (1 << i) else 0] for i in range(VALUE_DIM)
                ] + [reduction.last_denom[weight] if last else terms[weight]]
                if not weight and model.version == 1:
                    expansion[glyph] = []
    scores = model.scores.astype(np.int64)
    weights = np.where(scores == -2, 0, 1 << np.maximum(scores + 1, 0))
    keys = [pad, *(g for row in roles[:-1] for g in row)]
    # In a consumed record the keys are contiguous. For an active chunk with
    # zero context, seed each head with the six keys' combined positive mass
    # and denominator. Keep the individual rows when retaining the prompt.
    neutral = None
    if not staged.saved:
        zeros = [row[1] for row in staged.trits]
        prior = assembler.glyph(f"{prefix}.initial")
        stub = assembler.glyph(f"{prefix}.initial.stub")
        reset = assembler.single({zeros[0]: prior, **dict.fromkeys(zeros[1:], stub)})
        assembler.add(
            [assembler.chain(zeros, [(i, reset) for i in range(CONTEXT_SIZE)], ahead=[keys])]
        )
        context.extend((prior, stub))
        neutral_ids = (ASCII_COUNT if model.version == 1 else 0) + context_ids([0] * CONTEXT_SIZE)
        neutral = prior, stub, neutral_ids
    rules = []
    for q, query in enumerate(roles[-1]):
        entries = {pad: [patterns[0, 0, 0]] * HEADS if model.version == 1 else []}
        query_key = (
            q if model.version == 1 else 3 * CONTEXT_SIZE + (CHUNK_SIZE - 1) * ASCII_COUNT + q
        )
        for glyph, key, pos in [*sources, (query, query_key, CHUNK_SIZE - 1)]:
            row = weights[q, key]
            if pos is not None and model.version == 1:
                row = row * POSITION_WEIGHTS[pos]
            last = glyph == query
            entries[glyph] = (
                [
                    patterns[last, int(row[h]), int(bits[key, h]) if row[h] else 0]
                    for h in range(HEADS)
                ]
                if row.any()
                else []
            )
        entries[query].append(bias[q])
        if neutral is not None:
            prior, stub, neutral_ids = neutral
            neutral_weights = weights[q, neutral_ids]
            positive = (neutral_weights[:, :, None] * (model.values[neutral_ids] > 0)).sum(axis=0)
            entries[prior] = [
                reduction.running[int(value)]
                for row, mass in zip(positive, neutral_weights.sum(axis=0), strict=True)
                for value in (*row, mass)
            ]
            entries[stub] = []
        action = assembler.multi(entries, tag=None)
        inputs = [context] * CONTEXT_SIZE + [keys] * (CHUNK_SIZE - 1) + [query]
        # Replace right to left to keep every input index inside the shaping window.
        rules.append(assembler.chain(inputs, [(i, action) for i in reversed(range(len(inputs)))]))
    assembler.add(rules, visible=(*context, *keys, *roles[-1]))
    assembler.multi(expansion)
    return bias


def _project_heads(
    assembler: Assembler, model: CompactEncoder, reduction: HeadReduction, bias: Sequence[str]
) -> None:
    codes = reduction.codes
    actions = []
    for head in range(HEADS):
        mapping = {
            g: [reduction.partial[int(n) + 2] for n in row]
            for g, row in zip(codes, model.projection[head], strict=True)
        }
        actions.append((head, assembler.multi(mapping, tag=None)))
    mapping = {
        g: [reduction.residual[int(n) + 2] for n in row]
        for g, row in zip(bias, model.residual, strict=True)
    }
    actions.append((HEADS, assembler.multi(mapping, tag=None)))
    assembler.add([assembler.chain([codes] * HEADS + [bias], reversed(actions))])


def install_encoder(
    assembler: Assembler,
    owned: Mapping[str, str],
    model: CompactEncoder,
    *,
    trigger: str = "llmStart",
    end: str = "llmEnd",
    prefix: str = "llm",
    consume: bool = False,
) -> tuple[tuple[str, ...], ...]:
    """Insert six trit glyphs before end for records of up to 35 printable ASCII characters.

    Each returned row corresponds to one trit position, ordered by value (-1, 0, +1).
    The owned mapping must contain every printable ASCII character.
    With consume=True, valid prompt glyphs are removed while the surrounding
    trigger and end markers remain. Invalid records are left unchanged.
    """
    staged = stage_chunks(assembler, trigger, end, owned, prefix, consume=consume)
    reduction = HeadReduction(assembler, prefix, model.max_sum, 8 if model.version == 1 else 4)
    roles = [
        tuple(assembler.glyph(f"{prefix}.key.{p}.{i}") for i in range(ASCII_COUNT))
        for p in range(CHUNK_SIZE)
    ]
    pad = assembler.glyph(f"{prefix}.pad")
    start = len(assembler.features["rlig"])
    _select_chunk(assembler, staged, roles, pad)
    bias = _attention_rows(assembler, model, staged, roles, pad, reduction, prefix)
    reduction.attention()
    _project_heads(assembler, model, reduction, bias)
    reduction.project(staged.trits)
    assembler.repeat(start, len(assembler.features["rlig"]), times=(ENC_LEN - 1) // CHUNK_SIZE)
    reduction.finish(staged, end)
    return staged.trits
