"""Color palettes and COLR layers for the terminal display."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import IntEnum

from fontTools.colorLib.builder import ColorPaletteType, populateCOLRv0
from fontTools.fontBuilder import FontBuilder
from fontTools.ttLib.tables._g_l_y_f import Glyph
from fontTools.ttLib.tables.otTables import PaintFormat


class Color(IntEnum):
    SEPARATOR = 0
    COMMAND = 1
    NUMBER = 2
    FILENAME = 3
    TEXT = 4
    SUCCESS = 5
    ERROR = 6
    CURSOR = 7


type RGBA = tuple[float, float, float, float]


@dataclass(frozen=True)
class ThemeColor:
    """One extra palette slot with different light and dark RGB values."""

    light: str
    dark: str


@dataclass(frozen=True)
class Gradient:
    """Three stops fitted to a layer, with the midtone as its COLRv0 fallback."""

    highlight: str
    midtone: str
    shadow: str
    radial: bool = False
    clip_above: bool = False

    def paint(self, glyph: Glyph, indices: Sequence[int]) -> dict[str, object]:
        stops = [
            {"StopOffset": i / 2, "PaletteIndex": index, "Alpha": 1.0}
            for i, index in enumerate(indices)
        ]
        line = {"ColorStop": stops}
        w, h = glyph.xMax - glyph.xMin, glyph.yMax - glyph.yMin
        x = glyph.xMin + round(w * 0.4)
        if self.radial:
            y = glyph.yMax - round(h * 0.25)
            return {
                "Format": PaintFormat.PaintRadialGradient,
                "ColorLine": line,
                "x0": x,
                "y0": y,
                "r0": 0,
                "x1": x,
                "y1": y,
                "r1": round(max(w, h) * 0.82),
            }
        return {
            "Format": PaintFormat.PaintLinearGradient,
            "ColorLine": line,
            "x0": x,
            "y0": glyph.yMax,
            "x1": x,
            "y1": glyph.yMin,
            "x2": glyph.xMax,
            "y2": glyph.yMax,
        }


type Fill = RGBA | ThemeColor | Gradient


def rgba(hex_color: str) -> RGBA:
    """Convert an RGB hex color to the normalized RGBA format used by FontTools."""
    rgb = bytes.fromhex(hex_color)
    if len(rgb) != 3:
        raise ValueError(f"Expected an RGB color, got {hex_color!r}")
    return (rgb[0] / 255, rgb[1] / 255, rgb[2] / 255, 1.0)


def gradient(stops: tuple[str, ...], count: int) -> list[RGBA]:
    """Sample equally spaced RGB stops for successive COLR v0 layers."""
    colors = [rgba(value) for value in stops]
    result = []
    for i in range(count):
        position = i * (len(colors) - 1) / (count - 1)
        left = min(int(position), len(colors) - 2)
        fraction = position - left
        pair = zip(colors[left], colors[left + 1], strict=True)
        result.append(tuple(a + (b - a) * fraction for a, b in pair))
    return result


# The palettes are based on the GitHub Light and Dark VS Code themes.
# Applications choose the palette, and uncolored text uses the foreground.
PALETTES: list[list[RGBA]] = [
    [
        rgba(c)
        for c in ("6E7781", "6F42C1", "005CC5", "E36209", "032F62", "22863A", "D73A49", "22863A")
    ],
    [
        rgba(c)
        for c in ("8B949E", "B392F0", "79B8FF", "FFAB70", "9ECBFF", "85E89D", "F97583", "85E89D")
    ],
]


def install(
    font: FontBuilder,
    semantic_colors: Mapping[str, Color],
    *,
    extra_colors: Sequence[Fill] | None = None,
    extra_layers: Mapping[str, Sequence[tuple[str, int]]] | None = None,
) -> None:
    """Share layer glyphs between gradient paints and flat-color fallbacks."""
    roles = {
        **dict.fromkeys(("prompt", "divider", "separator"), Color.SEPARATOR),
        **dict.fromkeys((f"value{i}" for i in range(256)), Color.NUMBER),
        **dict.fromkeys(
            ("overrun", "waiting", "full", "watchdog", "errorB", "invalid", "more"),
            Color.ERROR,
        ),
        **semantic_colors,
    }
    layers: dict[str, Sequence[tuple[str, int]]] = {
        name: [(name, int(role))] for name, role in roles.items()
    }
    # Integer video indices start at zero in VRAM, after the terminal
    # roles in CPAL. Explicit Color roles follow the chosen theme.
    offset = len(PALETTES[0])
    for glyph, parts in (extra_layers or {}).items():
        layers[glyph] = [
            (name, int(index) if isinstance(index, Color) else offset + index)
            for name, index in parts
        ]
    colors = [rgba(c.midtone) if isinstance(c, Gradient) else c for c in extra_colors or ()]
    gradients: dict[int, tuple[Gradient, tuple[int, int, int]]] = {}
    for i, fill in enumerate(extra_colors or []):
        if isinstance(fill, Gradient):
            first = offset + len(colors)
            gradients[offset + i] = (fill, (first, offset + i, first + 1))
            colors.extend((rgba(fill.highlight), rgba(fill.shadow)))
    palettes = [list(palette) for palette in PALETTES]
    for fill in colors:
        if isinstance(fill, ThemeColor):
            palettes[0].append(rgba(fill.light))
            palettes[1].append(rgba(fill.dark))
        else:
            for palette in palettes:
                palette.append(fill)
    font.setupCPAL(
        palettes,
        paletteTypes=[
            ColorPaletteType.USABLE_WITH_LIGHT_BACKGROUND,
            ColorPaletteType.USABLE_WITH_DARK_BACKGROUND,
        ],
    )
    if not gradients:
        font.setupCOLR(layers, version=0)
        return

    paints = {}
    for name, parts in layers.items():
        if not any(index in gradients for _, index in parts):
            continue
        stack = []
        # Walk from front to back so a silhouette can clip everything above
        # it in a single PaintGlyph, leaving the background outside the clip.
        for layer, index in reversed(parts):
            if index in gradients:
                fill, indices = gradients[index]
                paint = fill.paint(font.font["glyf"][layer], indices)
                if fill.clip_above and stack:
                    paint = {
                        "Format": PaintFormat.PaintColrLayers,
                        "Layers": [paint, *reversed(stack)],
                    }
                    stack = []
            else:
                paint = {"Format": PaintFormat.PaintSolid, "PaletteIndex": index, "Alpha": 1.0}
            stack.append({"Format": PaintFormat.PaintGlyph, "Glyph": layer, "Paint": paint})
        paints[name] = {"Format": PaintFormat.PaintColrLayers, "Layers": stack[::-1]}
    font.setupCOLR(paints, version=1)
    table = font.font["COLR"].table
    table.computeClipBoxes(font.font.getGlyphSet())
    # setupCOLR accepts only one entry per glyph. Add the v0 records separately
    # so the same frame also renders on clients that only read the v0 arrays.
    populateCOLRv0(table, layers, font.font.getReverseGlyphMap())
