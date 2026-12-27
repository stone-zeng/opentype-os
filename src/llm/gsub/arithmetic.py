"""GSUB arithmetic for the bilinear decoder."""

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from src.font.ot import Assembler, ot, record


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

    def family[K: (int, tuple[int, int])](name: str, keys: Iterable[K]) -> dict[K, str]:
        return {
            key: a.glyph(
                f"{prefix}.{name}." + ".".join(map(str, key if isinstance(key, tuple) else (key,)))
            )
            for key in keys
        }

    inputs = {g: divmod(v, 32) for g, v in terms.items()}
    terminal = {g: divmod(v, 32) for g, v in first.items()}

    def possible_results(source: Iterable[tuple[int, int]]) -> list[tuple[int, int]]:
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

    def reverse_scan(
        groups: Sequence[tuple[Mapping[str, Any], Mapping[Any, str]]],
        offsets: Sequence[Sequence[str]],
        extra: Iterable[str] = (),
    ) -> None:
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
