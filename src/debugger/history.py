"""Replay an input prefix and pause after a number of user bytecode fetches."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.machine.native import NativeMachine

from collections.abc import Iterable, Sequence

from fontTools.ttLib import TTFont
from fontTools.varLib import featureVars

from src.display.browser.markup import protect_entities

# Each replay axis reserves its maximum for unrestricted execution.
ALL = 33


def install(font: TTFont, extra: Iterable[object] = ()) -> None:
    """Select one or both rvrn lookups, sharing the entire machine across axes."""
    gsub = font["GSUB"].table
    features = gsub.FeatureList.FeatureRecord
    index = next(i for i, record in enumerate(features) if record.FeatureTag == "rvrn")
    feature = features[index].Feature
    selections = []

    def axis(number: int, indices: Sequence[int]) -> Iterable[tuple[object, int]]:
        # The default is the maximum, so the axis normalizes to [-1, 0].
        # Both ends are inclusive. Stop one F2DOT14 unit below the next
        # half-step so ties round up, including the unrestricted position.
        limit = len(indices)
        for n, lookup in enumerate(indices):
            low = max(-1, (n - 0.5) / limit - 1)
            high = (n + 0.5) / limit - 1 - 1 / 16384
            yield featureVars.buildConditionTable(number, low, high), lookup

    def select(conditions: list[object], lookups: list[int]) -> None:
        substitute = featureVars.buildFeatureTableSubstitutionRecord(index, lookups)
        selections.append(featureVars.buildFeatureVariationRecord(conditions, [substitute]))

    # FeatureVariations uses the first match. Test pairs before falling back
    # to a single axis, then leave the default feature empty for normal runs.
    indices = feature.LookupListIndex
    tags = [a.axisTag for a in font["fvar"].axes]
    histories = list(axis(tags.index("HIST"), indices[:ALL]))
    steps = list(axis(tags.index("STEP"), indices[ALL:]))
    for h, prefix in histories:
        for s, budget in steps:
            select([h, s], [prefix, budget])
        select([h], [prefix])
    for s, budget in steps:
        select([s], [budget])
    feature.LookupListIndex = []
    selections.extend(extra)
    gsub.Version = 0x00010001
    gsub.FeatureVariations = featureVars.buildFeatureVariations(selections)


def select_input(cpu: NativeMachine) -> None:
    """Recognize the boot marker and remove everything past the selected ';'."""
    raw = cpu.raw
    prompt, separator = raw[ord(cpu.PROMPT)], raw[ord(";")]
    remaining = cpu.field("history", range(ALL))
    counts = cpu.vals(remaining)
    choices = cpu.field("stepChoice", cpu.budget)
    for count in counts:
        cpu.a.single({prompt: count}, tag="rvrn")
    # Independent single substitutions let the two selections coexist.
    # No user program can start without at least one command terminator.
    for choice in choices.values():
        cpu.a.single({separator: choice}, tag="rvrn")

    # Only the first non-space character can boot. Undo rvrn on literal dollar signs.
    nonspace = [v for k, v in raw.items() if k != 32]
    triggers = [prompt, *counts]
    visible = cpu.vis(nonspace, counts, cpu.start, choices)
    cpu.a.add(
        [
            cpu.a.rule(triggers, cpu.const(triggers, prompt), back=[[*visible, ".notdef"]]),
            cpu.a.rule(prompt, cpu.const(prompt, cpu.start)),
        ],
        visible,
    )

    # Latch the selection once, then restore every separator before HIST
    # counts them. The budget follows the boot marker, outside either process.
    cpu.a.multi({v: [v, cpu.unlimited] for v in (cpu.start, *counts)})
    cpu.a.add(
        [
            cpu.a.rule(cpu.unlimited, cpu.const(cpu.unlimited, cpu.budget[n]), ahead=[choice])
            for n, choice in choices.items()
        ],
        cpu.vis(cpu.unlimited, choices),
    )
    cpu.a.single(dict.fromkeys(choices.values(), separator), tag="rlig")
    protect_entities(cpu, [cpu.start, *counts])
    lock_shutdown(cpu, counts)

    # With other keys filtered out, each separator sees the previous count.
    # At zero, discard the suffix before boot allocates the input FIFO.
    cpu.a.add(
        [
            cpu.a.rule(separator, cpu.const(separator, remaining[n - 1]), back=[remaining[n]])
            for n in range(1, ALL)
        ],
        cpu.vis(counts, separator),
    )
    keys = cpu.vis(raw, cpu.inp[59], cpu.caret)
    drop = cpu.a.multi({key: [] for key in keys}, tag=None)
    cpu.a.add([cpu.a.rule(keys, drop, back=[remaining[0]])], cpu.vis(keys, remaining[0]))

    # The first count was the boot marker. All subsequent counts were ';'.
    cpu.a.add(
        [
            cpu.a.rule(counts, cpu.const(counts, separator), back=[[cpu.start, separator]]),
            cpu.a.rule(counts, cpu.const(counts, cpu.start)),
        ],
        cpu.vis(counts, cpu.start, separator),
    )


def lock_shutdown(cpu: NativeMachine, counts: tuple[str, ...]) -> None:
    """Run a line containing a complete bye command with both axes disabled.

    The guest still has to reach and execute the command to power off. Only
    replay is disabled here, so an earlier exit still preserves its output.
    """
    raw = cpu.raw
    b, y, e, end = (raw[ord(ch)] for ch in "bye;")
    candidate, shutdown = cpu.g("byeCandidate"), cpu.g("byeCommand")
    # The letters must be adjacent. Ignore spaces only at the two ends.
    cpu.a.add([cpu.a.rule(b, cpu.const(b, candidate), ahead=[y, e])], cpu.vals(raw))
    boundaries = [cpu.start, *counts, end]
    cpu.a.add(
        [
            cpu.a.rule(
                candidate, cpu.const(candidate, shutdown), back=[boundaries], ahead=[y, e, end]
            )
        ],
        cpu.vis(boundaries, candidate, shutdown, [v for k, v in raw.items() if k != 32]),
    )
    cpu.a.add(
        [cpu.a.rule(counts, cpu.const(counts, cpu.start), ahead=[shutdown])],
        cpu.vis(counts, shutdown),
    )
    cpu.a.add(
        [cpu.a.rule(cpu.vals(cpu.budget), cpu.const(cpu.budget, cpu.unlimited), ahead=[shutdown])],
        cpu.vis(cpu.budget, shutdown),
    )
    cpu.a.single({candidate: b, shutdown: b}, tag="rlig")
