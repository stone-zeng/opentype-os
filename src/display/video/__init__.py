"""One screen per clip, with a shared timeline for pixel and vector sources."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Self

from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib.tables.TupleVariation import TupleVariation

from src import ROOT
from src.display.types import VideoPaths
from src.display.video import controls, naiwa, pixel, vector
from src.display.video.codec import outline, pixel_layers, select_frames
from src.font.color import Gradient, rgba

if TYPE_CHECKING:
    from src.display.framebuffer import Framebuffer
    from src.machine.native import NativeMachine


@dataclass(frozen=True)
class Clip:
    """A random-access source of layered paths on a 128 × 96 canvas.

    Raster sources, including future framebuffer captures, can convert rows
    with pixel_layers. Vector sources can provide their paths directly.
    """

    mode: str
    palette: Mapping[str, str | Gradient]
    ink: str | tuple[str, ...]
    frame: Callable[[int], Mapping[str, VideoPaths]]
    count: int = 48
    fps: int = 12
    title: str = ""

    def __post_init__(self) -> None:
        if not 1 <= self.count <= (1 << 14) or self.fps <= 0:
            raise ValueError("a clip needs a positive frame rate and a valid TIME range")

    @classmethod
    def pixels(
        cls,
        palette: Mapping[str, str | Gradient],
        ink: str | tuple[str, ...],
        rows: Callable[[int], Sequence[str]],
        count: int = 48,
        fps: int = 12,
    ) -> Self:
        """Adapt indexed rows, including a captured screen, to the path renderer."""
        return cls("pixel", palette, ink, lambda i: pixel_layers(rows(i)), count, fps)


def load_clips(assets: Path) -> dict[str, Clip]:
    card = Clip.pixels(pixel.CARD_PALETTE, pixel.CARD_INK, pixel.card, count=1)
    vector_card = Clip(
        "vector", vector.VECTOR_PALETTE, vector.VECTOR_INK, vector.vector_frame, count=1
    )
    path = assets / "bad-apple.mp4"
    if path.is_file():
        movie = pixel.PixelMovie(path)
        raster = Clip(
            "bad-apple",
            {"paper": "ffffff", "black": "000000"},
            ("black",),
            movie,
            movie.count,
            movie.fps,
            "Bad Apple!!",
        )
    else:
        raster = replace(card, mode="bad-apple")
    path = assets / "naiwa.mp4"
    if path.is_file():
        movie = naiwa.NaiwaMovie(path)
        animation = Clip(
            "naiwa",
            {"paper": "ffffff", **naiwa.PALETTE},
            (),
            movie,
            movie.count,
            movie.fps,
            "奶蛙大笑",
        )
    else:
        animation = replace(vector_card, mode="naiwa")
    return {"p": card, "v": vector_card, "b": raster, "n": animation}


CLIPS = load_clips(ROOT / "assets" / "videos")


class Player:
    def __init__(self, cpu: NativeMachine) -> None:
        self.starts = {ord(k): cpu.g("video.start." + clip.mode) for k, clip in CLIPS.items()}
        self.variations = {}

    def instructions(self, video: Framebuffer) -> list[int]:
        """Select a source by the guest's A register, replacing the old screen."""
        rules = []
        for code, start in self.starts.items():
            replace = video.cpu.multi({old: [start, video.reset] for old in video.screen}, tag=None)
            rules.append(
                video.cpu.chain([video.cpu.pc_all, video.cpu.A[code], video.screen], [(2, replace)])
            )
        rules.append(
            video.cpu.apply(video.cpu.pc_all, [video.cpu.const(video.cpu.pc_all, video.cpu.fault)])
        )
        return [video.cpu.action(rules, [video.cpu.A, video.screen])]

    def scanout(self, video: Framebuffer) -> None:
        screens, timelines = {}, {}
        for key, clip in CLIPS.items():
            ui = self._controls(video, clip)
            marker = video.cpu.g("video.select." + clip.mode)
            screens[self.starts[ord(key)]] = [video.margin, ui, marker, video.tail]
            timelines[clip.mode] = self._install(video, clip)
        video.cpu.multi(screens)
        self.selections = select_frames(video.cpu, timelines)

    def _controls(self, video: Framebuffer, clip: Clip) -> str:
        name = f"video.{clip.mode}.ui"
        mono = TTGlyphPen(video.outlines)
        layers = []
        mode = "pixel" if clip.mode in ("pixel", "bad-apple") else "vector"
        start = controls.layers(mode, clip.fps, 0)
        end = controls.layers(mode, clip.fps, 1)
        for key, color in controls.PALETTE.items():
            layer = video.cpu.g(f"{name}.{key}", internal=False)
            glyph = outline(start[key], video.top(0))
            video.outlines[layer] = glyph
            if start[key] != end[key]:
                final = outline(end[key], video.top(0))
                deltas = list(final.coordinates - glyph.coordinates) + [(0, 0)] * 4
                self.variations[layer] = [TupleVariation({"TIME": (0, 1, 1)}, deltas)]
            if key in controls.INK:
                mono.addComponent(layer, (1, 0, 0, 1, 0, 0))
            layers.append((layer, len(video.colors)))
            video.colors.append(rgba(color))
        video.cpu.g(name, internal=False)
        video.outlines[name] = mono.glyph()
        video.layers[name] = layers
        return name

    def _install(self, video: Framebuffer, clip: Clip) -> list[str]:
        """Store each distinct drawing once, sharing the pixel ink with COLR."""
        top = video.top(0) - 1400
        palette = {}
        for key, color in clip.palette.items():
            palette[key] = len(video.colors)
            video.colors.append(rgba(color) if isinstance(color, str) else color)
        background = []
        if "paper" in palette:
            paper = video.cpu.g("video.paper", internal=False)
            video.outlines[paper] = outline([[(0, 0), (128, 0), (128, 96), (0, 96)]], top)
            background.append((paper, palette["paper"]))

        seen, timeline = {}, []
        for i in range(clip.count):
            paths = clip.frame(i)
            drawing = {
                key: outline(contours, top)
                for key, contours in paths.items()
                if key in palette or key == "mono"
            }
            signature = tuple((key, glyph.compile(None)) for key, glyph in drawing.items())
            if signature in seen:
                timeline.append(seen[signature])
                continue
            name = video.cpu.g(f"video.{clip.mode}.frame{i}", width=12800, internal=False)
            seen[signature] = name
            timeline.append(name)
            ink = [key for key in palette if key in clip.ink and key in drawing]
            if "mono" in drawing:
                video.outlines[name] = drawing["mono"]
            elif len(ink) == 1:
                video.outlines[name] = drawing[ink[0]]
            else:
                video.outlines[name] = outline([path for key in ink for path in paths[key]], top)
            layers = background.copy()
            for key, index in palette.items():
                if key not in drawing:
                    continue
                if drawing[key] is video.outlines[name]:
                    layer = name
                elif paths[key]:
                    layer = video.cpu.g(f"{name}.{key}", internal=False)
                    video.outlines[layer] = drawing[key]
                else:
                    continue
                layers.append((layer, index))
            video.layers[name] = layers
        return timeline
