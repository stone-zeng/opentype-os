"""One screen per clip, with a shared timeline for pixel and vector sources."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from fontTools.pens.ttGlyphPen import TTGlyphPen

from ...font.color import rgba
from . import controls, patterns
from .codec import TIME_MAX, encode_layer, pixel_layers


@dataclass(frozen=True)
class Clip:
    """A random-access source of layered paths on a 128 × 96 canvas.

    Raster sources, including future framebuffer captures, can convert rows
    with pixel_layers. Vector sources can provide their paths directly.
    """

    mode: str
    palette: Mapping[str, str]
    ink: str
    frame: Callable[[int], dict[str, list]]
    count: int = 48
    fps: int = 12

    def __post_init__(self):
        if not 1 <= self.count <= TIME_MAX + 1 or self.fps <= 0:
            raise ValueError("a clip needs a positive frame rate and a valid TIME range")

    @classmethod
    def pixels(cls, palette, ink, rows: Callable[[int], Sequence[str]], count=48, fps=12):
        """Adapt indexed rows, including a captured screen, to the path renderer."""
        return cls("pixel", palette, ink, lambda i: pixel_layers(rows(i)), count, fps)


CLIPS = {
    "p": Clip.pixels(patterns.PIXEL_PALETTE, patterns.PIXEL_INK, patterns.pixel_frame),
    "v": Clip("vector", patterns.VECTOR_PALETTE, patterns.VECTOR_INK, patterns.vector_frame),
}


class Player:
    def __init__(self, cpu):
        self.starts = {ord(k): cpu.g("video.start." + clip.mode) for k, clip in CLIPS.items()}
        self.variations = {}

    def instructions(self, video):
        """Select a source by the guest's A register, replacing the old screen."""
        c, screen = video.cpu, video.screen
        rules = []
        for code, start in self.starts.items():
            replace = c.multi({old: [start, video.reset] for old in screen}, tag=None)
            rules.append(c.chain([c.pc_all, c.A[code], screen], [(2, replace)]))
        rules.append(c.apply(c.pc_all, [c.const(c.pc_all, c.fault)]))
        return [c.action(rules, [c.A, screen])]

    def scanout(self, video):
        screens = {}
        for key, clip in CLIPS.items():
            board = self._install(video, clip)
            screens[self.starts[ord(key)]] = [video.margin, board]
        video.cpu.multi(screens)

    def _install(self, video, clip):
        """Paint all moving layers in one COLR glyph with a composite fallback."""
        name = "video." + clip.mode
        mono = TTGlyphPen(video.outlines)
        layers = []

        def paint(group, frames, palette, ink, top):
            for key, value in palette.items():
                paths = [frame.get(key, ()) for frame in frames]
                if not any(paths):
                    continue
                glyph = video.cpu.g(f"{name}.{group}.{key}", internal=False)
                outline, motion = encode_layer(paths, top)
                video.outlines[glyph] = outline
                if motion:
                    self.variations[glyph] = motion
                if key in ink:
                    mono.addComponent(glyph, (1, 0, 0, 1, 0, 0))
                layers.append((glyph, len(video.colors)))
                video.colors.append(rgba(value))

        frames = [clip.frame(i) for i in range(clip.count)]
        paint("image", frames, clip.palette, clip.ink, video.top(0) - 1400)
        bars = [
            controls.layers_for_frame(clip.mode.upper(), i, clip.count, clip.fps)
            for i in range(clip.count)
        ]
        paint("ui", bars, controls.PALETTE, controls.INK, video.top(0))
        board = video.cpu.g(name, width=12800, internal=False)
        video.outlines[board] = mono.glyph()
        video.layers[board] = layers
        return board
