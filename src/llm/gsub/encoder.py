"""GSUB compiler for the saturated version-three bigram encoder."""

from collections.abc import Mapping
from typing import Final

from src.font.ot import Assembler, ot, record
from src.llm.model import ENC_LEN, BigramEncoder

_CLASS_COUNT: Final[int] = 49
_WEIGHT_VALUES: Final[tuple[int, ...]] = (-3, -2, -1, 0, 1, 2, 3)


def _check_sources(assembler: Assembler, names: tuple[str, ...]) -> None:
    if any(not isinstance(name, str) or not name or name == ".notdef" for name in names):
        raise ValueError("source glyph names must be nonempty and cannot be .notdef")
    if len(set(names)) != len(names) or set(names) - assembler.glyphs.keys():
        raise ValueError("source glyphs must be distinct and registered")


def _input_glyphs(
    assembler: Assembler, owned: Mapping[str, str], trigger: str, end: str
) -> tuple[str, ...]:
    if set(owned) != {chr(code) for code in range(32, 127)}:
        raise ValueError("owned must map every printable ASCII character")
    source = tuple(owned[chr(code)] for code in range(32, 127))
    _check_sources(assembler, (*source, trigger, end))
    if {trigger, end, *source} & assembler.marks:
        raise ValueError("record markers and source glyphs must be bases")
    return source


def _saturated_scan(assembler: Assembler, runs: tuple[str, ...], terms: tuple[str, ...]) -> int:
    """Compile one reusable forward scan over ``[-32, 31]``."""
    rules = []
    for state, state_glyph in zip(range(-32, 32), runs, strict=True):
        mapping = {
            term: runs[max(-32, min(31, state + weight)) + 32]
            for term, weight in zip(terms, _WEIGHT_VALUES, strict=True)
        }
        rules.append(assembler.rule(terms, assembler.single(mapping), back=[state_glyph]))
    return assembler.add(rules, visible=(*runs, *terms))


def install_encoder(
    assembler: Assembler,
    owned: Mapping[str, str],
    model: BigramEncoder,
    *,
    trigger: str = "llmStart",
    end: str = "llmEnd",
    prefix: str = "llm",
    consume: bool = False,
) -> tuple[tuple[str, str], ...]:
    """Compile a version-three encoder without duplicating bigram glyphs."""
    if not isinstance(model, BigramEncoder):
        raise TypeError("model must be a BigramEncoder")
    if not isinstance(prefix, str) or not prefix:
        raise ValueError("prefix must be a nonempty string")
    if any(name.startswith(prefix + ".") for name in assembler.glyphs):
        raise ValueError("prefix is already in use")
    source = _input_glyphs(assembler, owned, trigger, end)
    chars = tuple(chr(code) for code in range(32, 127))
    stem = prefix + ".v3"
    armed = assembler.glyph(f"{stem}.armed")
    saved = {name: assembler.glyph(f"{stem}.saved.{code}") for code, name in enumerate(source, 32)}
    classes = tuple(assembler.glyph(f"{stem}.class.{index}") for index in range(_CLASS_COUNT))
    bigrams = tuple(
        assembler.glyph(f"{stem}.bg.{index}") for index in range(model.weights.shape[0])
    )
    terms = tuple(assembler.glyph(f"{stem}.term.{weight}") for weight in _WEIGHT_VALUES)
    runs = tuple(assembler.glyph(f"{stem}.run.{state}") for state in range(-32, 32))
    bits = tuple(
        (
            assembler.glyph(f"{stem}.bit.{channel}.0"),
            assembler.glyph(f"{stem}.bit.{channel}.1"),
        )
        for channel in range(model.channels)
    )
    eos = classes[0]

    arm_action = assembler.single({trigger: armed})
    assembler.add(
        [
            assembler.rule(
                trigger,
                arm_action,
                ahead=[source] * length + [[end]],
            )
            for length in range(1, ENC_LEN + 1)
        ]
    )

    classify = assembler.multi(
        {
            name: [saved[name], classes[model.fold(character)]]
            for character, name in zip(chars, source, strict=True)
        },
        tag=None,
    )
    append_eos = assembler.multi({end: [eos, end]}, tag=None)
    assembler.add([assembler.rule(source, classify, back=[armed])], visible=(armed, *source))
    assembler.repeat(len(assembler.features["rlig"]) - 1, len(assembler.features["rlig"]), ENC_LEN)
    assembler.add([assembler.rule(end, append_eos, back=[armed])], visible=(armed, end))

    pair_rules = []
    for previous in range(_CLASS_COUNT):
        previous_glyphs = (armed, classes[0]) if previous == 0 else (classes[previous],)
        mapping = {
            classes[current]: bigrams[int(model.bg_table[previous, current])]
            for current in range(_CLASS_COUNT)
        }
        pair_rules.append(
            record(
                ot.ReverseChainSingleSubst,
                Format=1,
                Coverage=assembler.cov(classes),
                BacktrackCoverage=[assembler.cov(previous_glyphs)],
                LookAheadCoverage=[],
                Substitute=[mapping[glyph] for glyph in classes],
            )
        )
    assembler.add(pair_rules, visible=(*classes, armed))

    scan_lookup = _saturated_scan(assembler, runs, terms)
    drop_work = assembler.multi({glyph: [] for glyph in (*terms, *runs)}, tag=None)
    neg_runs = runs[:32]
    pos_runs = runs[32:]
    seeds: dict[int, int] = {}
    for channel in range(model.channels):
        expansion = {
            bigram: [terms[int(model.weights[index, channel]) + 3], bigram]
            for index, bigram in enumerate(bigrams)
            if model.weights[index, channel] != 0
        }
        expand = assembler.multi(expansion, tag=None) if expansion else None
        bias = int(model.bias[channel])
        seed = seeds.get(bias)
        if seed is None:
            seed = assembler.multi({armed: [armed, runs[bias + 32]]}, tag=None)
            seeds[bias] = seed
        if expand is not None:
            assembler.replay(expand)
        assembler.replay(seed)
        assembler.replay(scan_lookup)
        emit_zero = assembler.multi({end: [bits[channel][0], end]}, tag=None)
        emit_one = assembler.multi({end: [bits[channel][1], end]}, tag=None)
        assembler.add(
            [
                assembler.rule(end, emit_zero, back=[neg_runs]),
                assembler.rule(end, emit_one, back=[pos_runs]),
            ],
            visible=(*runs, end),
        )
        assembler.replay(drop_work)

    temporary = tuple(
        name
        for name in assembler.glyphs
        if name.startswith(stem + ".") and not name.startswith(stem + ".bit.")
    )
    cleanup = {name: [] for name in temporary}
    cleanup.update({glyph: [original] for original, glyph in saved.items()} if not consume else {})
    if not consume:
        cleanup.update({name: [name] for name in source})
    cleanup[armed] = [trigger]
    bit_coverage = tuple(g for row in bits for g in row)
    assembler.multi({**cleanup, **{glyph: [glyph] for glyph in bit_coverage}}, tag="rlig")
    return bits
