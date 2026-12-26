"""Compact pixel-lettered chrome for the 128 by 128 video display."""

PALETTE = {
    "background": "151d38",
    "track": "53617a",
    "white": "f5f8f3",
    "mint": "82e2c4",
}
# The background drops out on paper; the controls remain legible as ink.
INK = ("track", "white", "mint")

# Three by five pixels, with one pixel between glyphs.
_FONT = {
    "0": ("111", "101", "101", "101", "111"),
    "1": ("010", "110", "010", "010", "111"),
    "2": ("110", "001", "111", "100", "111"),
    "3": ("110", "001", "011", "001", "110"),
    "4": ("101", "101", "111", "001", "001"),
    "5": ("111", "100", "110", "001", "110"),
    "6": ("011", "100", "111", "101", "111"),
    "7": ("111", "001", "010", "010", "010"),
    "8": ("111", "101", "111", "101", "111"),
    "9": ("111", "101", "111", "001", "110"),
    "C": ("011", "100", "100", "100", "011"),
    "E": ("111", "100", "110", "100", "111"),
    "F": ("111", "100", "110", "100", "100"),
    "I": ("111", "010", "010", "010", "111"),
    "L": ("100", "100", "100", "100", "111"),
    "O": ("111", "101", "101", "101", "111"),
    "P": ("110", "101", "110", "100", "100"),
    "R": ("110", "101", "110", "101", "101"),
    "S": ("011", "100", "010", "001", "110"),
    "T": ("111", "010", "010", "010", "010"),
    "V": ("101", "101", "101", "101", "010"),
    "X": ("101", "101", "010", "101", "101"),
    " ": ("000",) * 5,
}


def layers(mode: str, fps: int, progress: float) -> dict[str, list[list[tuple[float, float]]]]:
    """Return compatible control contours for either end of the TIME axis."""
    title = mode.upper()
    layers = {name: [] for name in PALETTE}

    def rect(layer: str, x: float, y: float, width: float, height: float) -> None:
        if width > 0 and height > 0:
            layers[layer].append([(x, y), (x + width, y), (x + width, y + height), (x, y + height)])

    def text(layer: str, value: str, x: float, y: float) -> None:
        for char in value:
            for row, pixels in enumerate(_FONT[char]):
                for column, pixel in enumerate(pixels):
                    if pixel == "1":
                        rect(layer, x + column, y + row, 1, 1)
            x += 4

    rect("background", 0, 0, 128, 14)
    rect("background", 0, 110, 128, 18)
    # Film icon: two rails and a central aperture.
    rect("mint", 5, 4, 7, 1)
    rect("mint", 5, 9, 7, 1)
    for x in (5, 8, 11):
        rect("mint", x, 6, 1, 2)
    text("white", title, 17, 5)
    text("mint", f"{fps} FPS", 128 - 5 - len(f"{fps} FPS") * 4 + 1, 5)

    layers["mint"].append([(6, 115), (6, 123), (12, 119)])
    # Keep the progress contour even at zero width for compatible masters.
    rect("track", 18, 118, 105, 1)
    rect("track", 18, 121, 105, 1)
    rect("track", 18, 119, 1, 2)
    rect("track", 122, 119, 1, 2)
    end = 19 + 103 * max(0, min(1, progress))
    layers["mint"].append([(19, 119), (end, 119), (end, 121), (19, 121)])
    return layers
