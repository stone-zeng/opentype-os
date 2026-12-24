"""A self-contained variable-font treasure radar."""

from math import cos, pi, sin

from fontTools.otlLib.builder import buildLookup, buildSinglePosSubtable, buildValue
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib.tables.TupleVariation import TupleVariation
from fontTools.varLib import featureVars

from .qr.scanout import rectangle

# Target is deliberately fixed: only the cursor and signal are visible.
TARGET = (190, 94)
EXTENT = 12800
PITCH = 36
X_ORIGIN, Y_ORIGIN = 1800, 1300
METER_START, METER_STEP = 3700, 1280
CURSOR_AXES = ("CURX", "CURY")
THRESHOLDS = ((4, 5), (12, 4), (28, 3), (50, 2), (80, 1))
LABEL_UNIT = 82
SIGNAL_X, LOCK_X = 400, 10400

# A tiny single-stroke display alphabet, drawn as filled pixels.
FONT = {
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "C": ("01111", "10000", "10000", "10000", "10000", "10000", "01111"),
    "D": ("11110", "10001", "10001", "10001", "10001", "10001", "11110"),
    "G": ("01111", "10000", "10000", "10111", "10001", "10001", "01111"),
    "I": ("111", "010", "010", "010", "010", "010", "111"),
    "K": ("10001", "10010", "10100", "11000", "10100", "10010", "10001"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
}


def label(pen, text, x, y, unit):
    for letter in text:
        rows = FONT[letter]
        for row, bits in enumerate(rows):
            for col, bit in enumerate(bits):
                if bit == "1":
                    rectangle(
                        pen,
                        x + col * unit,
                        y - (row + 1) * unit,
                        x + (col + 1) * unit,
                        y - row * unit,
                    )
        x += (len(rows[0]) + 1) * unit


def label_width(text):
    return (sum(len(FONT[letter][0]) + 1 for letter in text) - 1) * LABEL_UNIT


def setup_variations(font):
    """Translate the cross while leaving its advance unchanged."""
    glyph = font.font["glyf"]["radar.cursor"]
    count = len(glyph.coordinates)
    variations = []
    for tag, vector in zip(CURSOR_AXES, ((1, 0), (0, -1)), strict=True):
        for peak, distance in ((-1, -128 * PITCH), (1, 127 * PITCH)):
            delta = (vector[0] * distance, vector[1] * distance)
            variations.append(
                TupleVariation(
                    {tag: (min(0, peak), peak, max(0, peak))},
                    [delta] * count + [(0, 0)] * 4,
                )
            )
    font.setupGvar({"radar.cursor": variations})


def normalize(value):
    return (value - 128) / (128 if value < 128 else 127)


class Radar:
    def __init__(self, cpu):
        self.cpu = cpu
        self.start = cpu.g("radar.start")

    def scanout(self, video):
        c = self.cpu
        top = video.top(0)
        panel = c.g("radar.panel", internal=False)
        cursor = c.g("radar.cursor", internal=False)
        signal = c.g("radar.signal", internal=False)
        status = c.g("radar.status", internal=False)
        end = c.g("radar.end", width=EXTENT, internal=False)
        self.signal = signal
        self.status = status
        signal_center = SIGNAL_X + label_width("SIGNAL") // 2
        lock_center = LOCK_X + label_width("LOCK") // 2
        self.status_offset = lock_center - signal_center

        pen = TTGlyphPen(None)
        # Frame and dashed range rings leave the moving cross legible in mono.
        for x0, y0, x1, y1 in (
            (100, 100, 12700, 160),
            (100, 12640, 12700, 12700),
            (100, 160, 160, 12640),
            (12640, 160, 12700, 12640),
        ):
            rectangle(pen, x0, top - y1, x1, top - y0)
        for x in range(2000, 11001, 1500):
            for y in range(2000, 10001, 1600):
                rectangle(pen, x - 65, top - y - 65, x + 65, top - y + 65)
        for radius in (1900, 3200, 4500):
            for n in range(24):
                angle = n * pi / 12
                x, y = 6400 + radius * cos(angle), top - 5900 + radius * sin(angle)
                dx, dy = -sin(angle), cos(angle)
                nx, ny = cos(angle), sin(angle)
                points = [
                    (round(x + along * dx + across * nx), round(y + along * dy + across * ny))
                    for along, across in ((-150, -50), (150, -50), (150, 50), (-150, 50))
                ]
                pen.moveTo(points[0])
                for point in points[1:]:
                    pen.lineTo(point)
                pen.closePath()
        label(pen, "RADAR", 400, top - 260, 80)
        label(pen, "SIGNAL", SIGNAL_X, top - 10920, LABEL_UNIT)
        label(pen, "LOCK", LOCK_X, top - 10920, LABEL_UNIT)
        # The marker moves from left to right as the cursor approaches.
        meter_end = METER_START + len(THRESHOLDS) * METER_STEP
        rectangle(pen, METER_START, top - 11860, meter_end, top - 11780)
        for x in range(METER_START, meter_end + 1, METER_STEP):
            rectangle(pen, x - 35, top - 12000, x + 35, top - 11640)
        video.outlines[panel] = pen.glyph()

        pen = TTGlyphPen(None)
        cx, cy = X_ORIGIN + 128 * PITCH, top - Y_ORIGIN - 128 * PITCH
        for x0, y0, x1, y1 in (
            (cx - 340, cy - 80, cx + 340, cy + 80),
            (cx - 80, cy - 340, cx + 80, cy + 340),
        ):
            rectangle(pen, x0, y0, x1, y1)
        video.outlines[cursor] = pen.glyph()
        pen = TTGlyphPen(None)
        # The pointer moves across the scale as the cursor approaches.
        rectangle(pen, METER_START - 240, top - 12430, METER_START + 240, top - 12100)
        pen.moveTo((METER_START - 240, top - 12100))
        pen.lineTo((METER_START, top - 11870))
        pen.lineTo((METER_START + 240, top - 12100))
        pen.closePath()
        video.outlines[signal] = pen.glyph()
        pen = TTGlyphPen(None)
        rectangle(pen, signal_center - 800, top - 11680, signal_center + 800, top - 11550)
        video.outlines[status] = pen.glyph()
        for glyph, color in ((panel, 14), (cursor, 233), (signal, 233), (status, 233)):
            video.layers[glyph] = [(glyph, color)]
        c.multi({self.start: [video.margin, panel, cursor, signal, status, end]})

    def install_position(self, font):
        gpos = font["GPOS"].table
        features = gpos.FeatureList.FeatureRecord
        index = next(i for i, feature in enumerate(features) if feature.FeatureTag == "mark")
        baseline = features[index].Feature.LookupListIndex[:]
        choices = []
        # Nested rectangular bands use first-match precedence. Even the
        # initial (128,128) location gives a visible intermediate signal.
        for radius, level in THRESHOLDS:
            positions = {self.signal: buildValue({"XPlacement": METER_STEP * level})}
            if level == len(THRESHOLDS):
                positions[self.status] = buildValue({"XPlacement": self.status_offset})
            lookup = buildLookup(
                [
                    buildSinglePosSubtable(
                        positions,
                        font.getReverseGlyphMap(),
                    )
                ],
                table="GPOS",
            )
            lookup_index = len(gpos.LookupList.Lookup)
            gpos.LookupList.Lookup.append(lookup)
            conditions = []
            for tag, center in zip(CURSOR_AXES, TARGET, strict=True):
                axis = next(i for i, item in enumerate(font["fvar"].axes) if item.axisTag == tag)
                lo, hi = max(0, center - radius), min(255, center + radius)
                conditions.append(
                    featureVars.buildConditionTable(axis, normalize(lo), normalize(hi))
                )
            sub = featureVars.buildFeatureTableSubstitutionRecord(index, baseline + [lookup_index])
            choices.append(featureVars.buildFeatureVariationRecord(conditions, [sub]))
        gpos.Version = 0x00010001
        gpos.FeatureVariations = featureVars.buildFeatureVariations(choices)
