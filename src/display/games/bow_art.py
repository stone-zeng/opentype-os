"""Pixel scenery, archer and targets on a 128 × 128 grid."""

from collections.abc import Sequence
from itertools import groupby

from fontTools.pens.ttGlyphPen import TTGlyphPen

from src.font.outlines import rectangle

PIXEL = 100
# Back to front. The same colors are shared by every round.
PALETTE = {
    "sky": "84CFEE",
    "haze": "ACE4F5",
    "mist": "D6F3F7",
    "sun": "FFE478",
    "cloud": "FFFEF1",
    "peak": "98C6D9",
    "snow": "F2FCFB",
    "ridge": "75AABE",
    "pine": "488D89",
    "grass": "8DD463",
    "leaf": "408B5B",
    "earth": "A6684E",
    "rock": "754D49",
    "K": "1D2945",
    "G": "148567",
    "L": "71DC84",
    "R": "E23B4C",
    "O": "ED7729",
    "Y": "FFCE38",
    "W": "FFFBE0",
}

ARCHER = (
    "...RRR.................",
    "....RRR..KKKKK....KK...",
    ".....RRKKLLLLGKK..KOK..",
    "......KLLGGGGGGK..KKOK.",
    ".....KLGGGGGGGGGK.K.KOK",
    "....KGGGGGKKKKKKK.K.KOK",
    "....KKKGGKWWWWK..K...KO",
    "......KGKWWWKWK..K...KO",
    "......KGKWWWKYK..K...KO",
    ".......KKYYYYKKKKKKKKKK",
    "....RRRRRRRRKLLLLLKYYKK",
    "..RRR..KGGGGKKKKKKKKKKK",
    ".RR...KLGGGGGK...K...KO",
    ".....KLGGGGGGK...K...KO",
    ".....KGGGGGGGK...K...KO",
    ".....KKKKYYKKK....K.KOK",
    ".....KGGGGGGGK....K.KOK",
    "....KGGGGGGGGGK...KKOK.",
    "....KKKKKKKKKKK...KOK..",
    ".....KOK...KOK....KK...",
    "....KOK.....KOK........",
    "....KOK.....KOK........",
    "...KKOK.....KOKK.......",
    "...KKKKK....KKKKK......",
)

TARGET = (
    ".....KKKKKK.....",
    "...KKRRRRRRKK...",
    "..KRRRRRRRRRRK..",
    ".KRRRWWWWWWRRRK.",
    ".KRRWWWWWWWWRRK.",
    "KRRWWWRRRRWWWRRK",
    "KRRWWRRRRRRWWRRK",
    "KRRWWRRYYRRWWRRK",
    "KRRWWRRYYRRWWRRK",
    "KRRWWRRRRRRWWRRK",
    "KRRWWWRRRRWWWRRK",
    ".KRRWWWWWWWWRRK.",
    ".KRRRWWWWWWRRRK.",
    "..KRRRRRRRRRRK..",
    "...KKRRRRRRKK...",
    ".....KKKKKK.....",
)

RING = (
    "....KKKKKK....",
    "..KKWYYYYYKK..",
    ".KWYYYOOOOYYK.",
    ".KYYK....KYYK.",
    "KYYK......KYYK",
    "KYOK......KOYK",
    "KYOK......KOYK",
    "KYOK......KOYK",
    "KYOK......KOYK",
    "KYYK......KYYK",
    ".KYYK....KYYK.",
    ".KOYYYYYYYYOK.",
    "..KKOOOOOOKK..",
    "....KKKKKK....",
)


class Pixels:
    """Collect runs by paint and keep a separate, legible one-bit silhouette."""

    def __init__(self, top: int) -> None:
        self.top = top
        self.mono = TTGlyphPen(None)
        self.layers: dict[str, TTGlyphPen] = {}

    def box(self, color: str | None, x: int, y: int, w: int, h: int, ink: bool = False) -> None:
        bounds = x * PIXEL, self.top - (y + h) * PIXEL, (x + w) * PIXEL, self.top - y * PIXEL
        if color:
            if color not in self.layers:
                self.layers[color] = TTGlyphPen(None)
            rectangle(self.layers[color], *bounds)
        if ink:
            rectangle(self.mono, *bounds)

    def sprite(self, image: Sequence[str], x: int, y: int, ink: str = "KR") -> None:
        for row, line in enumerate(image):
            left = x
            for color, pixels in groupby(line):
                width = len(list(pixels))
                if color != ".":
                    self.box(color, left, y + row, width, 1, color in ink)
                left += width


def landscape(top: int) -> Pixels:
    art = Pixels(top)
    box = art.box
    for color, y in (("sky", 0), ("haze", 31), ("mist", 56)):
        box(color, 0, y, 128, 128 - y)
    prev = 0
    for offset, width in enumerate((4, 6, 8, 9, 10, 10, 11, 11, 11, 11, 11)):
        for y in (10 + offset, 31 - offset):
            box("sun", 104 - width, y, width * 2, 1)
            edge = max(1, width - prev)
            box(None, 104 - width, y, edge, 1, True)
            box(None, 104 + width - edge, y, edge, 1, True)
        prev = width
    for x, y, size in ((7, 21, 2), (82, 44, 1), (26, 49, 1)):
        for dx, dy, width in ((5, 0, 5), (2, 2, 10), (0, 4, 16)):
            box("cloud", x + dx * size, y + dy * size, width * size, 2 * size)
            box(None, x + dx * size, y + dy * size, width * size, 1, True)
            for edge in (dx * size, (dx + width) * size - 1):
                box(None, x + edge, y + dy * size, 1, 2 * size, True)
        box(None, x, y + 6 * size - 1, 16 * size, 1, True)

    # Stepped mountain silhouettes and a snow line behind the range.
    for x in range(0, 128, 2):
        y = min(h + abs(x - cx) for cx, h in ((8, 60), (44, 74), (94, 55), (124, 67)))
        box("peak", x, y, 2, 108 - y)
        if y < 66:
            box("snow", x, y, 2, 67 - y + (x // 2 % 3) * 2)
        box(None, x, y, 2, 2, True)
        ridge = min(99, 78 + abs(x - 66) // 2, 72 + abs(x - 120) // 2, 85 + x // 3)
        box("ridge", x, ridge, 2, 108 - ridge)
    for x in range(3, 128, 6):
        height = 6 + (x * 7 % 11)
        for i in range(3):
            box("pine", x - i - 1, 107 - height + 3 * i, 2 + 2 * i, height - 3 * i + 1)
    box("grass", 0, 107, 128, 21)
    box("leaf", 0, 111, 128, 17)
    box("earth", 0, 115, 128, 13)
    box("rock", 0, 124, 128, 4)
    box(None, 0, 107, 128, 2, True)
    for x in range(2, 125, 7):
        box("leaf", x, 114, 4, x % 4 + 2)
        box("rock", x + 1, 119 + x % 4, 3, 2, True)
        box("grass", x, 105 - x % 2, 1, 3)
    for x in (31, 35, 53, 119):
        box("leaf", x, 104, 1, 4, True)
        box("W", x - 1, 103, 3, 2, True)
        box("Y", x, 102, 1, 2)
    art.sprite(ARCHER, 2, 83)
    return art


def target(top: int, launch: tuple[int, int], reach: int) -> Pixels:
    art = Pixels(top)
    x, y = launch
    cx, cy = (x + reach) // PIXEL, y // PIXEL
    for i in range(4):
        for left in (cx - 3 - i, cx + 1 + i):
            art.box("K", left, cy + 8 + 2 * i, 2, 2, True)
    art.sprite(TARGET, cx - 8, cy - 8)
    return art


def ring(top: int, launch: tuple[int, int], height: int) -> tuple[Pixels, Pixels]:
    """Only the left wall beside the open center passes behind the arrow.

    Keep both caps intact in front, even when the shot grazes the rim.
    """
    back, front = Pixels(top), Pixels(top)
    y = (launch[1] - height) // PIXEL - 7
    for row, line in enumerate(RING):
        split = 4 if 4 <= row < 10 else 0
        back.sprite((line[:split],), -7, y + row, "KO")
        front.sprite((line[split:],), split - 7, y + row, "KO")
    return back, front
