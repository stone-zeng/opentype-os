"""A self-contained variable-font treasure radar."""

from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib.tables.TupleVariation import TupleVariation

from . import radar_meter
from .fireworks import fireworks
from .qr.scanout import rectangle
from .radar_ink import ink_glyph, ink_variations, rings

TARGET = (190, 94)
TARGETS = (
    TARGET,
    *((x, y) for y in range(54, 195, 20) for x in range(50, 191, 20) if (x, y) != TARGET),
)
EXTENT = 12800
PITCH = 36
X_ORIGIN, Y_ORIGIN = 1800, 1300
CURSOR_AXES = ("CURX", "CURY")
HIT_RADIUS = radar_meter.RADII[0]
LABEL_UNIT = 82
SIGNAL_X = 400

# A tiny single-stroke display alphabet, drawn as filled pixels.
FONT = {
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "D": ("11110", "10001", "10001", "10001", "10001", "10001", "11110"),
    "G": ("01111", "10000", "10000", "10111", "10001", "10001", "01111"),
    "I": ("111", "010", "010", "010", "010", "010", "111"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
}


def label_pixels(text, x, unit):
    for letter in text:
        rows = FONT[letter]
        for row, bits in enumerate(rows):
            for col, bit in enumerate(bits):
                if bit == "1":
                    yield x + col * unit, row * unit
        x += (len(rows[0]) + 1) * unit


def label(pen, text, x, y, unit):
    for left, down in label_pixels(text, x, unit):
        rectangle(pen, left, y - down - unit, left + unit, y - down)


class Radar:
    meter_colors = radar_meter.METER_COLORS

    def __init__(self, cpu):
        self.cpu = cpu
        self.starts = tuple(cpu.g(f"radar.start{i}") for i in range(len(TARGETS)))

    def setup_variations(self, font):
        """Install the cursor and game-specific winning outlines."""
        font.setupGvar(self.variations)

    def scanout(self, video):
        c = self.cpu
        top = video.top(0)
        panel = c.g("radar.panel", internal=False)
        end = c.g("radar.end", width=EXTENT, internal=False)

        pen = TTGlyphPen(None)
        # The background grid and rings are part of the game-specific ink.
        for x0, y0, x1, y1 in (
            (100, 100, 12700, 160),
            (100, 12640, 12700, 12700),
            (100, 160, 160, 12640),
            (12640, 160, 12700, 12640),
        ):
            rectangle(pen, x0, top - y1, x1, top - y0)
        label(pen, "RADAR", 400, top - 260, 80)
        label(pen, "SIGNAL", SIGNAL_X, top - (11500 - 7 * LABEL_UNIT // 2), LABEL_UNIT)
        # A thin blue outline leaves a clear gap around the fill.
        for x0, y0, x1, y1 in (
            (3500, 11050, 12300, 11140),
            (3500, 11860, 12300, 11950),
            (3500, 11140, 3590, 11860),
            (12210, 11140, 12300, 11860),
        ):
            rectangle(pen, x0, top - y1, x1, top - y0)
        video.outlines[panel] = pen.glyph()

        pen = TTGlyphPen(None)
        cx, cy = X_ORIGIN + 128 * PITCH, top - Y_ORIGIN - 128 * PITCH
        for x0, y0, x1, y1 in (
            (cx - 340, cy - 80, cx + 340, cy + 80),
            (cx - 80, cy - 340, cx + 80, cy + 340),
        ):
            rectangle(pen, x0, y0, x1, y1)
        cursor_outline = pen.glyph()
        cursor_deltas = [(cx - x, cy - y) for x, y in cursor_outline.coordinates]
        cursor_motion = []
        for tag, vector in zip(CURSOR_AXES, ((1, 0), (0, -1)), strict=True):
            for peak, distance in ((-1, -128 * PITCH), (1, 127 * PITCH)):
                delta = (vector[0] * distance, vector[1] * distance)
                cursor_motion.append(
                    TupleVariation(
                        {tag: (min(0, peak), peak, max(0, peak))},
                        [delta] * len(cursor_outline.coordinates) + [(0, 0)] * 4,
                    )
                )
        video.layers[panel] = [(panel, 14)]
        screens = {}
        self.variations = {}
        ring_contours = rings()
        gradient_layers = radar_meter.shared_layers(video)
        colors = (14, 233, 244)
        for index, target in enumerate(TARGETS):
            target_x, target_y = target
            cursor = c.g(f"radar.cursor{index}", internal=False)
            video.outlines[cursor] = cursor_outline
            video.layers[cursor] = [(cursor, 233)]
            self.variations[cursor] = cursor_motion + ink_variations(
                cursor_deltas, target, HIT_RADIUS
            )
            signal = radar_meter.install(video, index, target, gradient_layers, self.variations)
            bursts = fireworks(X_ORIGIN + target_x * PITCH, Y_ORIGIN + target_y * PITCH)
            row = []
            for layer, (color, burst) in enumerate(zip(colors, bursts, strict=True)):
                glyph = c.g(f"radar.ink{index}_{layer}", internal=False)
                outline, deltas = ink_glyph(ring_contours if layer == 0 else (), burst, top)
                video.outlines[glyph] = outline
                self.variations[glyph] = ink_variations(deltas, target, HIT_RADIUS)
                video.layers[glyph] = [(glyph, color)]
                row.append(glyph)
            screens[self.starts[index]] = [video.margin, panel, cursor, *row, signal, end]
        c.multi(screens)
