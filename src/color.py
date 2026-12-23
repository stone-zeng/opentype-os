"""Color palettes and COLR layers for the terminal display."""

from collections.abc import Mapping
from enum import IntEnum

from fontTools.colorLib.builder import ColorPaletteType
from fontTools.fontBuilder import FontBuilder


class Color(IntEnum):
    SEPARATOR = 0
    COMMAND = 1
    NUMBER = 2
    FILENAME = 3
    TEXT = 4
    SUCCESS = 5
    ERROR = 6


RGBA = tuple[float, float, float, float]


def rgba(hex_color: str) -> RGBA:
    """Convert an RGB hex color to the normalized RGBA format used by FontTools."""
    rgb = bytes.fromhex(hex_color)
    if len(rgb) != 3:
        raise ValueError(f"Expected an RGB color, got {hex_color!r}")
    return (rgb[0] / 255, rgb[1] / 255, rgb[2] / 255, 1.0)


# The palettes follow the GitHub Light and Dark VS Code themes. Applications
# may choose a palette based on the background; uncolored text uses the foreground.
PALETTES: list[list[RGBA]] = [
    [rgba(c) for c in ("6A737D", "6F42C1", "005CC5", "E36209", "032F62", "22863A", "D73A49")],
    [rgba(c) for c in ("6A737D", "B392F0", "79B8FF", "FFAB70", "9ECBFF", "85E89D", "F97583")],
]


def install(font: FontBuilder, semantic_colors: Mapping[str, Color]) -> None:
    """Add solid-color layers while retaining the original fallback outlines."""
    roles = {
        **dict.fromkeys(("prompt", "divider", "separator"), Color.SEPARATOR),
        **dict.fromkeys((f"value{i}" for i in range(256)), Color.NUMBER),
        **dict.fromkeys(
            ("overrun", "waiting", "full", "watchdog", "errorB", "invalid", "more"),
            Color.ERROR,
        ),
        **semantic_colors,
    }
    layers = {name: [(name, int(role))] for name, role in roles.items()}
    font.setupCPAL(
        PALETTES,
        paletteTypes=[
            ColorPaletteType.USABLE_WITH_LIGHT_BACKGROUND,
            ColorPaletteType.USABLE_WITH_DARK_BACKGROUND,
        ],
    )
    font.setupCOLR(layers, version=0)
