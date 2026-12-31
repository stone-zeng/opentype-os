"""A self-contained variable-font treasure radar."""

from typing import TYPE_CHECKING

from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib.tables.TupleVariation import TupleVariation

from src.display.games.radar_art import fireworks, label, rings
from src.display.games.variations import ink_glyph, ink_variations
from src.font.color import gradient, rgba
from src.font.outlines import rectangle

if TYPE_CHECKING:
    from src.display.framebuffer import Framebuffer
    from src.machine.native import NativeMachine

TARGET = (190, 94)
TARGETS = (
    TARGET,
    *((x, y) for y in range(54, 195, 20) for x in range(50, 191, 20) if (x, y) != TARGET),
)
EXTENT = 12800
PITCH = 36
X_ORIGIN, Y_ORIGIN = 1800, 1300
CURSOR_AXES = ("CURX", "CURY")
METER_START = 3700
METER_END = 12100
RADII = (4, 12, 28, 50, 80)
METER_STEP = (METER_END - METER_START) // len(RADII)
METER_SEGMENTS = 80
METER_COLORS_START = 256
METER_COLORS = [
    *gradient(("165DB0", "00A8C6", "1F9D55", "E8B223", "F27126"), METER_SEGMENTS),
    rgba("DCE4EC"),
]
HIT_RADIUS = RADII[0]
LABEL_UNIT = 82
SIGNAL_X = 400


def meter_layers(video: Framebuffer) -> list[tuple[str, int]]:
    """Make overlapping strips shared by every radar screen."""
    layers = []
    top = video.top(0)
    for index in range(METER_SEGMENTS):
        glyph = video.cpu.g(f"radar.gradient{index}", internal=False)
        left = max(
            METER_START, METER_START + index * (METER_END - METER_START) // METER_SEGMENTS - 60
        )
        pen = TTGlyphPen(None)
        rectangle(pen, left, top - 11750, METER_END, top - 11250)
        video.outlines[glyph] = pen.glyph()
        layers.append((glyph, METER_COLORS_START + index))
    return layers


def install_meter(
    video: Framebuffer,
    index: int,
    target: tuple[int, int],
    gradient: list[tuple[str, int]],
    variations: dict[str, list[TupleVariation]],
) -> str:
    """Move the fill's right edge and the empty track's left edge in sync."""
    top = video.top(0)
    distance = max(abs(coord - 128) for coord in target)
    boundary = METER_START + METER_STEP * sum(distance <= radius for radius in RADII)

    def bar(name: str, left: int, right: int, padding: int = 0) -> str:
        glyph = video.cpu.g(f"radar.{name}{index}", internal=False)
        pen = TTGlyphPen(None)
        rectangle(pen, left, top - 11750 - padding, right, top - 11250 + padding)
        outline = pen.glyph()
        video.outlines[glyph] = outline
        deltas = [(METER_STEP if x == boundary else 0, 0) for x, _ in outline.coordinates]
        variations[glyph] = [
            variation for radius in RADII for variation in ink_variations(deltas, target, radius)
        ]
        return glyph

    signal = bar("signal", METER_START, boundary)
    # Cover the unused colors, including antialiased pixels at the outer edges.
    track = bar("track", boundary, METER_END + 40, padding=40)
    video.layers[signal] = [*gradient, (track, METER_COLORS_START + METER_SEGMENTS)]
    return signal


class Radar:
    def __init__(self, cpu: NativeMachine) -> None:
        self.cpu = cpu
        self.starts = tuple(cpu.g(f"radar.start{i}") for i in range(len(TARGETS)))

    def scanout(self, video: Framebuffer) -> None:
        top = video.top(0)
        panel = self.cpu.g("radar.panel", internal=False)
        end = self.cpu.g("radar.end", width=EXTENT, internal=False)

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
        gradient_layers = meter_layers(video)
        colors = (14, 233, 244)
        for index, target in enumerate(TARGETS):
            target_x, target_y = target
            cursor = self.cpu.g(f"radar.cursor{index}", internal=False)
            video.outlines[cursor] = cursor_outline
            video.layers[cursor] = [(cursor, 233)]
            self.variations[cursor] = cursor_motion + ink_variations(
                cursor_deltas, target, HIT_RADIUS
            )
            signal = install_meter(video, index, target, gradient_layers, self.variations)
            bursts = fireworks(X_ORIGIN + target_x * PITCH, Y_ORIGIN + target_y * PITCH)
            row = []
            for layer, (color, burst) in enumerate(zip(colors, bursts, strict=True)):
                glyph = self.cpu.g(f"radar.ink{index}_{layer}", internal=False)
                outline, deltas = ink_glyph(ring_contours if layer == 0 else (), burst, top)
                video.outlines[glyph] = outline
                self.variations[glyph] = ink_variations(deltas, target, HIT_RADIUS)
                video.layers[glyph] = [(glyph, color)]
                row.append(glyph)
            screens[self.starts[index]] = [
                video.margin,
                panel,
                cursor,
                *row,
                signal,
                end,
                video.tail,
            ]
        self.cpu.multi(screens)
