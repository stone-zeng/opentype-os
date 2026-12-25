"""Compile the four-head font encoder and its programmable output glyphs."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import batched

import numpy as np
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables.ttProgram import Program

from ...font.ot import Assembler, FeatureTags
from .. import quant, tokenizer
from ..compact import (
    ASCII_COUNT,
    CHUNK_SIZE,
    CONTEXT_SIZE,
    ENC_LEN,
    HEADS,
    POSITION_WEIGHTS,
    VALUE_DIM,
    CompactEncoder,
)
from .arithmetic import Q5_MAX, Q5_MIN, SIGNED_BYTES, VECTOR_DIM, HeadReduction, q5_vector
from .layout import (
    InputGlyphs,
    build_input,
    check_sources,
    install_state,
    stage_chunks,
)

POSITIONS = CONTEXT_SIZE + CHUNK_SIZE


@dataclass(frozen=True)
class VectorGlyphs:
    """Each source is retained and followed by a marker and one glyph per component."""

    marker: str
    values: dict[int, str]
    dimension: int
    lookups: tuple[int, ...]


@dataclass(frozen=True)
class EncoderEmbeddingGlyphs:
    """Keep the source vectors for compiling all three projections."""

    embedding: VectorGlyphs
    token_sources: int
    context_sources: int
    vectors: dict[str, tuple[int, ...]]


@dataclass(frozen=True)
class EncoderFrontEnd:
    """Input, initial state, and the four vector tables used by the encoder."""

    input: InputGlyphs
    state: dict[int, str]
    embedding: VectorGlyphs
    query: VectorGlyphs
    key: VectorGlyphs
    value: VectorGlyphs


def _source_vectors(assembler, vectors):
    if not vectors:
        raise ValueError("vectors must not be empty")
    check_sources(assembler, vectors)
    return {source: q5_vector(vector, "source vector") for source, vector in vectors.items()}


def _emit_vectors(assembler, vectors, dimension, prefix, tag):
    if not isinstance(prefix, str) or not prefix:
        raise ValueError("prefix must be a nonempty string")
    marker_name = f"{prefix}.marker"
    value_names = {value: f"{prefix}.value.{value}" for value in SIGNED_BYTES}
    if any(name in assembler.glyphs for name in [marker_name, *value_names.values()]):
        raise ValueError("vector prefix collides with registered glyphs")
    marker = assembler.glyph(marker_name)
    values = {value: assembler.glyph(name) for value, name in value_names.items()}
    # Bound the sequence offsets in each MultipleSubst subtable.
    lookups = []
    for batch in batched(vectors.items(), 256):
        mapping = {
            source: [source, marker, *(values[value] for value in vector)]
            for source, vector in batch
        }
        lookups.append(assembler.multi(mapping, tag=tag))
    return VectorGlyphs(marker, values, dimension, tuple(lookups))


def install_embeddings(
    assembler: Assembler,
    vectors: Mapping[str, Sequence[int]],
    *,
    prefix: str = "llm.embedding",
    tag: FeatureTags = "rlig",
) -> VectorGlyphs:
    """Emit a 64-value Q5 vector after each registered source glyph."""
    checked = _source_vectors(assembler, vectors)
    return _emit_vectors(assembler, checked, VECTOR_DIM, prefix, tag)


def install_encoder_embeddings(
    assembler: Assembler,
    lanes: InputGlyphs,
    token_vectors: Mapping[int, Sequence[int]],
    position_vectors: Sequence[Sequence[int]],
    context_vectors: Sequence[Mapping[int, Sequence[int]]],
    *,
    prefix: str = "llm.encoder_embedding",
    tag: FeatureTags = "rlig",
) -> EncoderEmbeddingGlyphs:
    """Add relative positions to token and trit embeddings with Q5 saturation."""
    if not lanes.tokens or len(lanes.trits) != CONTEXT_SIZE:
        raise ValueError("invalid input lane descriptor")
    expected_tokens = {token for mapping in lanes.tokens for token in mapping}
    if not expected_tokens <= token_vectors.keys():
        raise ValueError("token vectors do not cover input tokens")
    if len(position_vectors) < POSITIONS:
        raise ValueError(f"position vectors must contain {POSITIONS} rows")
    if len(context_vectors) != CONTEXT_SIZE:
        raise ValueError("context vectors must contain six rows")
    if any(set(row) != {-1, 0, 1} for row in context_vectors):
        raise ValueError("each context row must contain -1, 0 and 1")
    positions = [q5_vector(row, "position vector") for row in position_vectors[:POSITIONS]]
    tokens = {token: q5_vector(token_vectors[token], "token vector") for token in expected_tokens}

    def add_position(vector, index):
        return tuple(
            max(Q5_MIN, min(Q5_MAX, a + b)) for a, b in zip(vector, positions[index], strict=True)
        )

    vectors = {
        glyph: add_position(tokens[token], CONTEXT_SIZE + position % CHUNK_SIZE)
        for position, mapping in enumerate(lanes.tokens)
        for token, glyph in mapping.items()
    }
    token_count = len(vectors)
    for index, mapping in enumerate(lanes.trits):
        for value, glyph in mapping.items():
            trit = q5_vector(context_vectors[index][value], "context vector")
            vectors[glyph] = add_position(trit, index)
    installed = install_embeddings(assembler, vectors, prefix=prefix, tag=tag)
    return EncoderEmbeddingGlyphs(installed, token_count, len(vectors) - token_count, vectors)


def install_projection(
    assembler: Assembler,
    vectors: Mapping[str, Sequence[int]],
    weights: Sequence[Sequence[int]],
    bias: Sequence[int],
    *,
    prefix: str = "llm.projection",
    tag: FeatureTags = "rlig",
) -> VectorGlyphs:
    """Precompute a Q5 linear projection for every source and emit its vector."""
    checked = _source_vectors(assembler, vectors)
    try:
        rows = tuple(q5_vector(row, "weight row") for row in weights)
    except TypeError as exc:
        raise ValueError("weights must be a sequence of rows") from exc
    if not rows:
        raise ValueError("weights must not be empty")
    offsets = q5_vector(bias, "bias", len(rows))
    # The model stores [out, in] weights. Accumulate in int64 and round only once.
    projected = quant.linear(
        list(checked.values()), np.asarray(rows).T, offsets if any(offsets) else None, scale=32
    )
    vectors = dict(zip(checked, np.clip(projected, Q5_MIN, Q5_MAX).tolist(), strict=True))
    return _emit_vectors(assembler, vectors, len(rows), prefix, tag)


def _array(weights, name, shape):
    try:
        value = weights[name]
        actual = tuple(value.shape)
    except (KeyError, AttributeError) as exc:
        raise ValueError(f"missing encoder tensor {name}") from exc
    if actual != shape:
        raise ValueError(f"{name} has shape {actual}, expected {shape}")
    return value.tolist()


def install_encoder_frontend(
    assembler: Assembler,
    owned: Mapping[str, str],
    weights: Mapping[str, np.ndarray],
    *,
    trigger: str = "llm.start",
    end: str = "llm.end",
    prefix: str = "llm.encoder",
    tag: FeatureTags = "rlig",
) -> EncoderFrontEnd:
    """Install input, embedding, and static Q/K/V tables from exported int8 tensors."""
    check_sources(assembler, [trigger, end, *owned.values()])
    token = _array(weights, "encoder.token_embedding.weight", (tokenizer.VOCAB, VECTOR_DIM))
    position = _array(weights, "encoder.position_embedding.weight", (POSITIONS, VECTOR_DIM))
    trit = _array(weights, "encoder.trit_embedding.weight", (3 * CONTEXT_SIZE, VECTOR_DIM))
    context = [{-1: a, 0: b, 1: c} for a, b, c in batched(trit, 3)]
    lanes = build_input(assembler, trigger=trigger, end=end, owned=owned, prefix=f"{prefix}.input")
    state = install_state(
        assembler, lanes.trits, lanes.state_start, lanes.bos, prefix=f"{prefix}.state", tag=tag
    )
    embedded = install_encoder_embeddings(
        assembler,
        lanes,
        dict(enumerate(token)),
        position,
        context,
        prefix=f"{prefix}.embedding",
        tag=tag,
    )

    def project(part, dimension):
        matrix = _array(weights, f"encoder.attention.{part}.weight", (dimension, VECTOR_DIM))
        return install_projection(
            assembler, embedded.vectors, matrix, [0] * dimension, prefix=f"{prefix}.{part}", tag=tag
        )

    return EncoderFrontEnd(
        lanes, state, embedded.embedding, project("q", 64), project("k", 64), project("v", 16)
    )


def _select_chunk(assembler, staged, roles, pad):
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


def _attention_rows(assembler, model, staged, roles, pad, reduction, prefix):
    """Fuse each Q/K pair into four weight/V patterns, independent of other tokens."""
    context = [g for row in staged.trits for g in row]
    sources = [(g, ASCII_COUNT + i, None) for i, g in enumerate(context)]
    for position, role in enumerate(roles[:-1]):
        sources.extend((g, i, position) for i, g in enumerate(role))
    bias = [assembler.glyph(f"{prefix}.skip.{i}") for i in range(ASCII_COUNT)]
    patterns = {}
    expansion = {}
    bits = (model.values > 0).astype(int) @ (1 << np.arange(VALUE_DIM))
    for last, terms in enumerate((reduction.term, reduction.last)):
        for weight in (0, 1, 2, 4, 8):
            for mask in range(1 << VALUE_DIM) if weight else [0]:
                key = last, weight, mask
                glyph = assembler.glyph(f"{prefix}.pattern.{last}.{weight}.{mask}")
                patterns[key] = glyph
                expansion[glyph] = [
                    terms[weight if mask & (1 << i) else 0] for i in range(VALUE_DIM)
                ] + [terms[weight]]
    weights = 1 << (model.scores.astype(np.int64) + 1)
    keys = [pad, *(g for row in roles[:-1] for g in row)]
    rules = []
    for q, query in enumerate(roles[-1]):
        entries = {pad: [patterns[0, 0, 0]] * HEADS}
        for glyph, key, pos in [*sources, (query, q, CHUNK_SIZE - 1)]:
            row = weights[q, key]
            if pos is not None:
                row = row * POSITION_WEIGHTS[pos]
            last = glyph == query
            entries[glyph] = [patterns[last, int(row[h]), int(bits[key, h])] for h in range(HEADS)]
        entries[query].append(bias[q])
        action = assembler.multi(entries, tag=None)
        inputs = [context] * CONTEXT_SIZE + [keys] * (CHUNK_SIZE - 1) + [query]
        # Replace right to left to keep every input index inside the shaping window.
        rules.append(assembler.chain(inputs, [(i, action) for i in reversed(range(len(inputs)))]))
    assembler.add(rules, visible=(*context, *keys, *roles[-1]))
    assembler.multi(expansion)
    return bias


def _project_heads(assembler, model, reduction, bias):
    codes = reduction.codes[: 3**VALUE_DIM]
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
) -> tuple[str, ...]:
    """Append a state glyph after each complete, bounded ASCII record in rlig.

    The two markers and the owned ASCII glyphs must be distinct registered bases.
    All five chunks replay the same lookups. Inactive chunks leave the state intact.
    Pass the returned names to install_state_programs once the outlines exist.
    """
    staged = stage_chunks(assembler, trigger, end, owned, prefix)
    reduction = HeadReduction(assembler, prefix)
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
    return reduction.codes


def check_state_glyphs(font: TTFont, states: Sequence[str], template: str) -> None:
    """Check the state slots before mutating any outline or installing fpgm."""
    glyf = font["glyf"]
    if (
        len(states) != 3**CONTEXT_SIZE
        or len(set(states)) != len(states)
        or any(g in (template, ".notdef") or g not in glyf for g in states)
    ):
        raise ValueError("expected 729 distinct registered state glyphs")


def install_state_programs(
    font: TTFont, states: Sequence[str], template: str, *, decoder_function: int
) -> None:
    """Attach a shared outline and call the supplied fpgm function on each state.

    The caller defines the function, its resources and the template outline.
    The function receives six position-specific token IDs, position 5 on top.
    """
    if type(decoder_function) is not int or not 0 <= decoder_function <= 255:
        raise ValueError("decoder function ID must fit in a byte")
    if "fpgm" not in font:
        raise ValueError("install the shared decoder in fpgm first")
    glyf = font["glyf"]
    if template not in glyf or not glyf[template].numberOfContours:
        raise ValueError("a nonempty template outline is required")
    check_state_glyphs(font, states, template)

    for state, name in enumerate(states):
        pen = TTGlyphPen(glyf)
        pen.addComponent(template, (1, 0, 0, 1, 0, 0))
        glyph = pen.glyph()
        tokens = [3 * i + v + 1 for i, v in enumerate(tokenizer.state_trits(state))]
        glyph.program = Program()
        # PUSHB[7] token0 ... token5 function, CALL
        glyph.program.fromBytecode(bytes([0xB6, *tokens, decoder_function, 0x2B]))
        glyf[name] = glyph
    maxp = font["maxp"]
    maxp.maxStackElements = max(maxp.maxStackElements, CONTEXT_SIZE + 1)
    maxp.maxSizeOfInstructions = max(maxp.maxSizeOfInstructions, CONTEXT_SIZE + 3)
