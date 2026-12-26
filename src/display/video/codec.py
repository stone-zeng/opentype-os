"""Convert video frames to layered TrueType outlines and TIME variations."""

from collections import defaultdict
from collections.abc import Hashable, Iterator, Sequence
from itertools import groupby, pairwise
from math import isqrt
from typing import TYPE_CHECKING

from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables._g_l_y_f import Glyph
from fontTools.varLib import featureVars

from src.display.types import Contour, VideoPaths

if TYPE_CHECKING:
    from src.machine.native import NativeMachine

TIME_MAX = 1000
_F2DOT14 = 1 << 14


def pixel_layers[T: Hashable](rows: Sequence[Sequence[T]]) -> dict[T, list[Contour]]:
    """Merge equal horizontal runs on consecutive rows into rectangles."""
    layers = defaultdict(list)
    active = {}
    for y, row in enumerate(rows):
        runs = []
        x = 0
        for color, group in groupby(row):
            end = x + sum(1 for _ in group)
            runs.append((color, x, end))
            x = end
        current = set(runs)
        for run in sorted(active.keys() - current):
            color, left, right = run
            layers[color].append([(left, active[run]), (right, active[run]), (right, y), (left, y)])
            del active[run]
        for run in runs:
            active.setdefault(run, y)
    for (color, left, right), start in active.items():
        layers[color].append([(left, start), (right, start), (right, len(rows)), (left, len(rows))])
    return dict(layers)


def time_windows(samples: Sequence[str]) -> Iterator[tuple[int, int, str]]:
    """Map frames or VM replay checkpoints to inclusive normalized TIME ranges."""
    if not 1 <= len(samples) <= _F2DOT14:
        raise ValueError("timeline must fit the normalized TIME axis")
    start = 0
    for sample, run in groupby(samples):
        end = start + sum(1 for _ in run)
        left = round(start * _F2DOT14 / len(samples))
        right = round(end * _F2DOT14 / len(samples))
        yield left, right - 1 if end < len(samples) else right, sample
        start = end


def select_frames(
    cpu: NativeMachine, timelines: dict[str, list[str]]
) -> dict[int, tuple[int, ...]]:
    """Register frame lookups and return their relative feature indices by time.

    Create cpu.g("video.select." + mode) markers first and call after the rlig
    scanout that emits them. Feature indices survive assembler lookup remapping.
    """
    if not timelines:
        raise ValueError("at least one timeline is required")
    if any(not 1 <= len(frames) <= _F2DOT14 for frames in timelines.values()):
        raise ValueError("timeline must fit the normalized TIME axis")
    base = len(cpu.a.features.get("rclt", ()))
    events = defaultdict(dict)
    for mode, frames in timelines.items():
        indices = {name: i for i, name in enumerate(dict.fromkeys(frames))}
        radix = isqrt(len(indices) - 1) + 1
        marker = cpu.g("video.select." + mode)
        groups = [
            cpu.g(f"video.select.{mode}.{i}") for i in range((len(indices) + radix - 1) // radix)
        ]
        offset = len(cpu.a.features.get("rclt", ()))
        for group in groups:
            cpu.a.single({marker: group}, tag="rclt")
        for slot in range(radix):
            mapping = {
                groups[index // radix]: frame
                for frame, index in indices.items()
                if index % radix == slot
            }
            cpu.a.single(mapping, tag="rclt")
        for left, _, frame in time_windows(frames):
            index = indices[frame]
            events[left][mode] = (offset + index // radix, offset + len(groups) + index % radix)
    current = {}
    selections = {}
    for left, changes in sorted(events.items()):
        current.update(changes)
        selections[left] = (
            *range(base),
            *(lookup for mode in timelines for lookup in current[mode]),
        )
    return selections


def playback_variations(font: TTFont, selections: dict[int, tuple[int, ...]]) -> list[object]:
    """Build TIME variations after assembler lookup indices have been remapped."""
    features = font["GSUB"].table.FeatureList.FeatureRecord
    index = next(i for i, record in enumerate(features) if record.FeatureTag == "rclt")
    feature = features[index].Feature
    lookups = feature.LookupListIndex
    feature.LookupListIndex = [lookups[i] for i in selections[0]]
    axis = next(i for i, entry in enumerate(font["fvar"].axes) if entry.axisTag == "TIME")
    boundaries = [*sorted(selections), _F2DOT14]
    records = []
    for left, end in pairwise(boundaries):
        # Leave the default selection in FeatureList. Sharing it with a
        # variation would put its Offset16 target beyond the packed LookupList.
        if selections[left] == selections[0]:
            continue
        high = end - 1 if end < _F2DOT14 else end
        condition = featureVars.buildConditionTable(axis, left / _F2DOT14, high / _F2DOT14)
        substitute = featureVars.buildFeatureTableSubstitutionRecord(
            index, [lookups[i] for i in selections[left]]
        )
        records.append(featureVars.buildFeatureVariationRecord([condition], [substitute]))
    return records


def outline(paths: VideoPaths, top: float) -> Glyph:
    """Draw one frame's line and quadratic paths as a static TrueType glyph."""
    pen = TTGlyphPen(None, outputImpliedClosingLine=True)

    def point(segment: tuple[float, ...], offset: int = 0) -> tuple[int, int]:
        return round(segment[offset] * 100), round(top - segment[offset + 1] * 100)

    for path in paths:
        if len(path) < 2 or len(path[0]) != 2:
            raise ValueError("contours need a starting point and at least one segment")
        pen.moveTo(point(path[0]))
        for segment in path[1:]:
            if len(segment) == 2:
                pen.lineTo(point(segment))
            elif len(segment) == 4:
                pen.qCurveTo(point(segment), point(segment, 2))
            else:
                raise ValueError("segments must be lines or quadratic curves")
        pen.closePath()
    return pen.glyph()
