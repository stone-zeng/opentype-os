"""Encoder input lanes, ternary state, and attention table sizes."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from ...font.ot import Assembler, FeatureTags
from .. import tokenizer
from ..compact import ASCII_COUNT, CHUNK_SIZE, CONTEXT_SIZE, ENC_LEN, HEADS

LANE_COUNT = (ENC_LEN + CHUNK_SIZE - 1) // CHUNK_SIZE * CHUNK_SIZE


def check_sources(assembler: Assembler, names: Iterable[str]) -> None:
    """Require distinct, registered glyphs that can serve as substitution inputs."""
    names = list(names)
    if any(not isinstance(name, str) or not name or name == ".notdef" for name in names):
        raise ValueError("source glyph names must be nonempty and cannot be .notdef")
    if len(set(names)) != len(names) or set(names) - assembler.glyphs.keys():
        raise ValueError("source glyphs must be distinct and registered")


@dataclass(frozen=True)
class InputGlyphs:
    """Glyph names produced by :func:`build_input`.

    Each source character is followed by tokens[position][token_id] and
    masks[position][1]. After the end marker come the remaining PAD token
    and zero-mask pairs, one activity glyph per chunk, state_start, six zero
    trits, and BOS. Each trit map also contains the -1 and 1 glyphs, allowing
    a later encoder to update the state before packing it.
    Chunk activity means that the chunk contains at least one real token.
    """

    tokens: tuple[dict[int, str], ...]
    masks: tuple[tuple[str, str], ...]
    chunks: tuple[tuple[str, str], ...]
    state_start: str
    trits: tuple[dict[int, str], ...]
    bos: str


def _input_names(assembler, trigger, end, owned, prefix):
    chars = [chr(i) for i in range(32, 127)]
    if set(owned) != set(chars):
        raise ValueError("owned must map every printable ASCII character")
    source = [owned[c] for c in chars]
    if not all(isinstance(g, str) and g for g in [trigger, end, *source]):
        raise ValueError("glyph names must be nonempty strings")
    if ".notdef" in (trigger, end, *source):
        raise ValueError(".notdef cannot be used as an input glyph")
    if len({trigger, end, *source}) != len(source) + 2:
        raise ValueError("trigger, end and source glyphs must be distinct")
    if {trigger, end, *source} & assembler.marks:
        raise ValueError("trigger, end and source glyphs must not be marks")
    if not isinstance(prefix, str) or not prefix:
        raise ValueError("prefix must be a nonempty string")
    stem = prefix + "."
    if any(g.startswith(stem) for g in (*assembler.glyphs, trigger, end, *source)):
        raise ValueError("prefix is already in use")

    return chars, source, stem


def _arm(assembler, trigger, end, source, armed):
    """Only expand complete, bounded records. Leave malformed records untouched."""
    arm = assembler.single({trigger: armed})
    assembler.add(
        [
            assembler.rule(trigger, arm, ahead=[source] * length + [[end]])
            for length in range(ENC_LEN + 1)
        ]
    )


@dataclass(frozen=True)
class ChunkInput:
    tokens: tuple[str, ...]
    trits: tuple[tuple[str, ...], ...]
    saved: dict[str, str]
    stop: str


def stage_chunks(assembler: Assembler, trigger, end, owned, prefix, *, consume=False) -> ChunkInput:
    """Keep the next six context keys immediately before the unconsumed token stream."""
    _, source, stem = _input_names(assembler, trigger, end, owned, prefix)
    check_sources(assembler, [trigger, end, *source])
    armed = assembler.glyph(stem + "armed")
    stop = assembler.glyph(stem + "stop")
    tokens = tuple(assembler.glyph(f"{stem}token.{i}") for i in range(len(source)))
    saved = (
        {} if consume else {assembler.glyph(f"{stem}saved.{i}"): g for i, g in enumerate(source)}
    )
    trits = tuple(
        tuple(assembler.glyph(f"{stem}context.{i}.{v}") for v in (-1, 0, 1))
        for i in range(CONTEXT_SIZE)
    )
    _arm(assembler, trigger, end, source, armed)
    # Saved characters are temporary marks so attention can skip them without changing order.
    if consume:
        copy = assembler.single(dict(zip(source, tokens, strict=True)))
    else:
        copy = assembler.multi(
            {
                original: [backup, token]
                for (backup, original), token in zip(saved.items(), tokens, strict=True)
            },
            tag=None,
        )
    previous = [armed, *tokens]
    assembler.add(
        [
            assembler.rule(source, copy, back=[previous]),
            assembler.rule(end, assembler.single({end: stop}), back=[previous]),
        ]
    )
    assembler.multi({armed: [trigger, *(row[1] for row in trits)]})
    return ChunkInput(tokens, trits, saved, stop)


def build_input(
    assembler: Assembler,
    *,
    trigger: str,
    end: str,
    owned: Mapping[str, str],
    prefix: str = "llm.input",
) -> InputGlyphs:
    """Append the input program to *assembler* and return its output glyphs.

    owned maps every printable ASCII character to its existing glyph name.
    The marker and source glyphs must be distinct and must not be GDEF marks.
    The prefix provides a namespace unique to this instance in the assembler.
    Inputs are bounded to 35 characters and expanded to five 8-token chunks,
    matching the padding used in Reference.encode. BOS is supplied for the
    decoder and is not inserted into the encoder token lanes. The caller must
    validate the original text with tokenizer.encode or equivalent before
    shaping and ensure that unsupported characters do not alias input glyphs.
    Context positions 0..5 and token positions 6..13 are reused for every
    chunk, so a token's embedding position is 6 + (lane index % 8).
    """
    chars, source, stem = _input_names(assembler, trigger, end, owned, prefix)

    def glyph(suffix):
        return assembler.glyph(stem + suffix)

    armed = glyph("armed")
    tokens = tuple(
        {
            token: glyph(f"token.{pos}.{token}")
            for token in [tokenizer.PAD]
            + (list(range(tokenizer.FIRST, tokenizer.VOCAB)) if pos < ENC_LEN else [])
        }
        for pos in range(LANE_COUNT)
    )
    masks = tuple((glyph(f"mask.{pos}.0"), glyph(f"mask.{pos}.1")) for pos in range(LANE_COUNT))
    chunks = tuple(
        (glyph(f"chunk.{i}.0"), glyph(f"chunk.{i}.1")) for i in range(LANE_COUNT // CHUNK_SIZE)
    )
    state_start = glyph("state_start")
    trits = tuple(
        {value: glyph(f"trit.{i}.{value}") for value in (-1, 0, 1)} for i in range(CONTEXT_SIZE)
    )
    bos = glyph("bos")
    _arm(assembler, trigger, end, source, armed)
    for pos in range(ENC_LEN):
        mapping = {
            owned[c]: [owned[c], tokens[pos][ord(c) - 32 + tokenizer.FIRST], masks[pos][1]]
            for c in chars
        }
        action = assembler.multi(mapping, tag=None)
        previous = armed if pos == 0 else masks[pos - 1][1]
        assembler.add([assembler.rule(source, action, back=[previous])])
    end_rules = []
    for length in range(ENC_LEN + 1):
        tail = [end]
        for pos in range(length, LANE_COUNT):
            tail.extend((tokens[pos][tokenizer.PAD], masks[pos][0]))
        tail.extend(pair[int(length > i * CHUNK_SIZE)] for i, pair in enumerate(chunks))
        tail.append(state_start)
        tail.extend(trit[0] for trit in trits)
        tail.append(bos)
        action = assembler.multi({end: tail}, tag=None)
        previous = armed if length == 0 else masks[length - 1][1]
        end_rules.append(assembler.rule(end, action, back=[previous]))
    assembler.add(end_rules)
    assembler.single({armed: trigger}, tag="rlig")
    return InputGlyphs(tokens, masks, chunks, state_start, trits, bos)


def install_state(
    assembler: Assembler,
    trits: Sequence[Mapping[int, str]],
    trigger: str,
    end: str,
    *,
    prefix: str = "llm.state",
    tag: FeatureTags = "rlig",
) -> dict[int, str]:
    """Install packing for ``trigger trit0 ... trit5 end``.

    Replace the trigger with the glyph indexed by sum((trit[i] + 1) * 3**i).
    The trits, end marker and all surrounding glyphs remain in the stream.
    An incomplete or invalid sequence leaves the trigger unchanged. Glyph maps
    may share names between positions, but each map must distinguish its values.
    """
    if len(trits) != CONTEXT_SIZE:
        raise ValueError("exactly six trit maps are required")
    if not prefix:
        raise ValueError("prefix must be nonempty")
    for glyphs in trits:
        if set(glyphs) != {-1, 0, 1} or len(set(glyphs.values())) != 3:
            raise ValueError("each trit map must contain distinct glyphs for -1, 0 and 1")
    trit_glyphs = {glyph for glyphs in trits for glyph in glyphs.values()}
    if trigger == end or trigger in trit_glyphs or end in trit_glyphs:
        raise ValueError("trigger and end must be distinct from each other and the trits")
    inputs = {trigger, end, *trit_glyphs}
    missing = inputs - assembler.glyphs.keys()
    if missing:
        raise ValueError(f"input glyphs are not registered: {sorted(missing)}")
    stages = [
        [f"{prefix}.{length}.{number}" for number in range(3**length)]
        for length in range(1, CONTEXT_SIZE + 1)
    ]
    generated = {glyph for stage in stages for glyph in stage}
    if generated & assembler.glyphs.keys():
        raise ValueError("state glyph names collide with registered glyphs")
    for stage in stages:
        for glyph in stage:
            assembler.glyph(glyph)
    classes = [tuple(glyphs[value] for value in (-1, 0, 1)) for glyphs in trits]
    prior = [trigger]
    for position, stage in enumerate(stages):
        rules = []
        for digit in range(3):
            action = assembler.single(
                {glyph: stage[number + digit * 3**position] for number, glyph in enumerate(prior)}
            )
            ahead = [*classes[:position], classes[position][digit], *classes[position + 1 :], end]
            rules.append(assembler.rule(prior, action, ahead=ahead))
        assembler.add(rules, tag=tag)
        prior = stage
    return dict(enumerate(stages[-1]))


@dataclass(frozen=True)
class ThresholdGlyphs:
    """The three trit outputs and the installed lookup."""

    trits: dict[int, str]
    lookup: int


def install_threshold(
    assembler: Assembler,
    values: Mapping[int, str],
    *,
    negative: int = -16,
    positive: int = 16,
    prefix: str = "llm.threshold",
    tag: FeatureTags = "rlig",
) -> ThresholdGlyphs:
    """Map each registered Q5 scalar to -1, 0, or 1.

    Values at or below ``negative`` become -1, values at or above
    ``positive`` become 1, and values between them become 0. The defaults
    match the integer reference encoder threshold at scale 32. The source
    glyph is replaced, so callers should reserve this pass for a completed
    projection output lane.
    """
    if not isinstance(prefix, str) or not prefix:
        raise ValueError("prefix must be a nonempty string")
    if set(values) != set(range(-127, 128)):
        raise ValueError("values must contain every signed Q5 value")
    if not isinstance(negative, int) or not isinstance(positive, int) or negative >= positive:
        raise ValueError("negative must be less than positive")
    check_sources(assembler, values.values())
    trit_names = {value: f"{prefix}.{value}" for value in (-1, 0, 1)}
    if set(trit_names.values()) & assembler.glyphs.keys():
        raise ValueError("threshold prefix collides with registered glyphs")
    trits = {value: assembler.glyph(name) for value, name in trit_names.items()}
    mapping = {}
    for value, glyph in values.items():
        result = -1 if value <= negative else 1 if value >= positive else 0
        mapping[glyph] = trits[result]
    lookup = assembler.single(mapping, tag=tag)
    return ThresholdGlyphs(trits, lookup)


@dataclass(frozen=True)
class AttentionBudget:
    """Source and Q/K table sizes for the dense reference and compact encoder."""

    context_positions: int
    token_positions: int
    context_options: int
    token_options: int
    source_options: tuple[int, ...]
    qk_pairs_per_head: int
    heads: int
    qk_pairs_all_heads: int
    compact_pairs_all_heads: int


def attention_budget(
    *,
    context_positions: int = CONTEXT_SIZE,
    token_positions: int = CHUNK_SIZE,
    context_options: int = 3,
    token_options: int = ASCII_COUNT,
    heads: int = HEADS,
) -> AttentionBudget:
    """Count needed scores, excluding masked PAD keys and decoder-only BOS/EOS.

    The dense encoder pools the six context rows of a single layer. The compact
    encoder queries with the last character and applies position weights after QK.
    """
    fields = (context_positions, token_positions, context_options, token_options, heads)
    if any(not isinstance(value, int) or isinstance(value, bool) or value <= 0 for value in fields):
        raise ValueError("all budget dimensions must be positive integers")
    source_options = (context_options,) * context_positions + (token_options,) * token_positions
    context_keys = context_positions * context_options
    per_head = context_keys * sum(source_options)
    return AttentionBudget(
        context_positions,
        token_positions,
        context_options,
        token_options,
        source_options,
        per_head,
        heads,
        per_head * heads,
        token_options * (context_keys + token_options) * heads,
    )
