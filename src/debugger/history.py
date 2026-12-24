"""Replay an input prefix and pause after a number of user bytecode fetches."""

from types import ModuleType

from fontTools.fontBuilder import FontBuilder
from fontTools.ttLib import TTFont
from fontTools.varLib import featureVars

from ..display.video.codec import TIME_MAX

# Each axis reserves its maximum for unrestricted execution.
ALL = 33


def setup_axes(font: FontBuilder, user_steps: int) -> None:
    axes = [
        ("HIST", ALL, ALL, "History"),
        ("STEP", user_steps + 1, user_steps + 1, "User steps"),
        ("CURX", 255, 128, "Cursor X"),
        ("CURY", 255, 128, "Cursor Y"),
        ("TIME", TIME_MAX, 0, "Playback time"),
    ]
    font.setupFvar([(tag, 0, default, limit, name) for tag, limit, default, name in axes], [])
    font.setupStat([{"tag": tag, "name": name} for tag, _, _, name in axes])


def install(font: TTFont) -> None:
    """Select one or both rvrn lookups, sharing the entire machine across axes."""
    gsub = font["GSUB"].table
    features = gsub.FeatureList.FeatureRecord
    index = next(i for i, record in enumerate(features) if record.FeatureTag == "rvrn")
    feature = features[index].Feature
    selections = []

    def axis(number, indices):
        # The default is the maximum, so the axis normalizes to [-1, 0].
        # Both ends are inclusive. Stop one F2DOT14 unit below the next
        # half-step so ties round up, including the unrestricted position.
        limit = len(indices)
        for n, lookup in enumerate(indices):
            low = max(-1, (n - 0.5) / limit - 1)
            high = (n + 0.5) / limit - 1 - 1 / 16384
            yield featureVars.buildConditionTable(number, low, high), lookup

    def select(conditions, lookups):
        substitute = featureVars.buildFeatureTableSubstitutionRecord(index, lookups)
        selections.append(featureVars.buildFeatureVariationRecord(conditions, [substitute]))

    # FeatureVariations uses the first match. Test pairs before falling back
    # to a single axis, then leave the default feature empty for normal runs.
    indices = feature.LookupListIndex
    histories = list(axis(0, indices[:ALL]))
    steps = list(axis(1, indices[ALL:]))
    for h, prefix in histories:
        for s, budget in steps:
            select([h, s], [prefix, budget])
        select([h], [prefix])
    for s, budget in steps:
        select([s], [budget])
    feature.LookupListIndex = []
    gsub.Version = 0x00010001
    gsub.FeatureVariations = featureVars.buildFeatureVariations(selections)


def select_input(c: ModuleType) -> None:
    """Recognize the boot marker and remove everything past the selected ';'."""
    a, raw = c.a, c.raw
    prompt, separator = raw[ord(c.PROMPT)], raw[ord(";")]
    remaining = c.field("history", range(ALL))
    counts = c.vals(remaining)
    choices = c.field("stepChoice", c.budget)
    for count in counts:
        a.single({prompt: count}, tag="rvrn")
    # Independent single substitutions let the two selections coexist.
    # No user program can start without at least one command terminator.
    for choice in choices.values():
        a.single({separator: choice}, tag="rvrn")

    # Only the first non-space character can boot. Undo rvrn on literal dollar signs.
    nonspace = [v for k, v in raw.items() if k != 32]
    triggers = [prompt, *counts]
    visible = c.vis(nonspace, counts, c.start, choices)
    a.add(
        [
            a.rule(triggers, c.const(triggers, prompt), back=[[*visible, ".notdef"]]),
            a.rule(prompt, c.const(prompt, c.start)),
        ],
        visible,
    )

    # Latch the selection once, then restore every separator before HIST
    # counts them. The budget follows the boot marker, outside either process.
    a.multi({v: [v, c.unlimited] for v in (c.start, *counts)})
    a.add(
        [
            a.rule(c.unlimited, c.const(c.unlimited, c.budget[n]), ahead=[choice])
            for n, choice in choices.items()
        ],
        c.vis(c.unlimited, choices),
    )
    a.single(dict.fromkeys(choices.values(), separator), tag="rlig")
    lock_shutdown(c, counts)

    # With other keys filtered out, each separator sees the previous count.
    # At zero, discard the suffix before boot allocates the input FIFO.
    a.add(
        [
            a.rule(separator, c.const(separator, remaining[n - 1]), back=[remaining[n]])
            for n in range(1, ALL)
        ],
        c.vis(counts, separator),
    )
    drop = a.multi({key: [] for key in raw.values()}, tag=None)
    a.add([a.rule(c.vals(raw), drop, back=[remaining[0]])], c.vis(raw, remaining[0]))

    # The first count was the boot marker. All subsequent counts were ';'.
    a.add(
        [
            a.rule(counts, c.const(counts, separator), back=[[c.start, separator]]),
            a.rule(counts, c.const(counts, c.start)),
        ],
        c.vis(counts, c.start, separator),
    )


def lock_shutdown(c: ModuleType, counts: tuple[str, ...]) -> None:
    """Run a line containing a complete bye command with both axes disabled.

    The guest still has to reach and execute the command to power off. Only
    replay is disabled here, so an earlier exit still preserves its output.
    """
    a, raw = c.a, c.raw
    b, y, e, end = (raw[ord(ch)] for ch in "bye;")
    candidate, shutdown = c.g("byeCandidate"), c.g("byeCommand")
    # The letters must be adjacent. Ignore spaces only at the two ends.
    a.add([a.rule(b, c.const(b, candidate), ahead=[y, e])], c.vals(raw))
    boundaries = [c.start, *counts, end]
    a.add(
        [a.rule(candidate, c.const(candidate, shutdown), back=[boundaries], ahead=[y, e, end])],
        c.vis(boundaries, candidate, shutdown, [v for k, v in raw.items() if k != 32]),
    )
    a.add([a.rule(counts, c.const(counts, c.start), ahead=[shutdown])], c.vis(counts, shutdown))
    a.add(
        [a.rule(c.vals(c.budget), c.const(c.budget, c.unlimited), ahead=[shutdown])],
        c.vis(c.budget, shutdown),
    )
    a.single({candidate: b, shutdown: b}, tag="rlig")
