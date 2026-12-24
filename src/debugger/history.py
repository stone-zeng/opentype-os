"""Select a prefix of the input before the machine sees any keystrokes."""

from types import ModuleType

from fontTools.fontBuilder import FontBuilder
from fontTools.ttLib import TTFont
from fontTools.varLib import featureVars

# Positions 0..32 select the boot prompt or a semicolon. The default leaves
# the entire input alone, including unfinished commands and longer sessions.
ALL = 33


def setup_axis(font: FontBuilder) -> None:
    font.setupFvar([("HIST", 0, ALL, ALL, "History")], [])
    font.setupStat([{"tag": "HIST", "name": "History"}])
    # Only GSUB varies. Keep the TrueType outlines constant.
    font.setupGvar({})


def install(font: TTFont) -> None:
    """Turn the compacted rvrn lookups into alternatives to an empty default."""
    gsub = font["GSUB"].table
    features = gsub.FeatureList.FeatureRecord
    index = next(i for i, record in enumerate(features) if record.FeatureTag == "rvrn")
    feature = features[index].Feature
    selections = []
    # The default is the maximum, so the axis normalizes to [-1, 0].
    # Both ends are inclusive. Stop one F2DOT14 unit below the next
    # half-step so ties round up, including 32.5 returning to full input.
    for n, lookup in enumerate(feature.LookupListIndex):
        low = max(-1, (n - 0.5) / ALL - 1)
        high = (n + 0.5) / ALL - 1 - 1 / 16384
        condition = featureVars.buildConditionTable(0, low, high)
        substitute = featureVars.buildFeatureTableSubstitutionRecord(index, [lookup])
        selections.append(featureVars.buildFeatureVariationRecord([condition], [substitute]))
    feature.LookupListIndex = []
    gsub.Version = 0x00010001
    gsub.FeatureVariations = featureVars.buildFeatureVariations(selections)


def select_input(c: ModuleType) -> None:
    """Recognize the boot marker and remove everything past the selected ';'."""
    a, raw = c.a, c.raw
    tilde, separator = raw[ord("~")], raw[ord(";")]
    remaining = c.field("history", range(ALL))
    counts = c.vals(remaining)
    for count in counts:
        a.single({tilde: count}, tag="rvrn")

    # Only the first non-space character can boot. Undo rvrn on literal tildes.
    nonspace = [v for k, v in raw.items() if k != 32]
    triggers = [tilde, *counts]
    visible = c.vis(nonspace, counts, c.start)
    a.add(
        [
            a.rule(triggers, c.const(triggers, tilde), back=[[*visible, ".notdef"]]),
            a.rule(tilde, c.const(tilde, c.start)),
        ],
        visible,
    )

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
