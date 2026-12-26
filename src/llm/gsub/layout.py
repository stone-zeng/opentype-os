"""GSUB helpers for staging compact encoder input chunks."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from src.font.ot import Assembler
from src.llm.compact import CONTEXT_SIZE, ENC_LEN


def check_sources(assembler: Assembler, names: Iterable[str]) -> None:
    """Require distinct, registered glyphs that can serve as substitution inputs."""
    names = list(names)
    if any(not isinstance(name, str) or not name or name == ".notdef" for name in names):
        raise ValueError("source glyph names must be nonempty and cannot be .notdef")
    if len(set(names)) != len(names) or set(names) - assembler.glyphs.keys():
        raise ValueError("source glyphs must be distinct and registered")


def _input_names(
    assembler: Assembler, trigger: str, end: str, owned: Mapping[str, str], prefix: str
) -> tuple[list[str], list[str], str]:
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


def _arm(assembler: Assembler, trigger: str, end: str, source: Sequence[str], armed: str) -> None:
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


def stage_chunks(
    assembler: Assembler,
    trigger: str,
    end: str,
    owned: Mapping[str, str],
    prefix: str,
    *,
    consume: bool = False,
) -> ChunkInput:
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
