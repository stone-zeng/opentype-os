"""Artwork for the three-qubit circuit and its probability display.

Coordinates are measured from the panel's top left. Gate outlines use the
column origin instead, so the same glyph can be placed in any of the ten slots.
"""

from math import cos, pi, sin
from typing import TYPE_CHECKING

from fontTools.pens.ttGlyphPen import TTGlyphPen

from src.display.games.radar_art import FONT as RADAR_FONT
from src.font.outlines import rectangle

if TYPE_CHECKING:
    from src.display.framebuffer import Framebuffer

# The display alphabet extends the pixel lettering used by the radar.
FONT = RADAR_FONT | {
    "0": ("01110", "10001", "10011", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00010", "00100", "01000", "11111"),
    "3": ("11110", "00001", "00001", "01110", "00001", "00001", "11110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "10000", "11110", "00001", "00001", "11110"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "B": ("11110", "10001", "10001", "11110", "10001", "10001", "11110"),
    "C": ("01111", "10000", "10000", "10000", "10000", "10000", "01111"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "H": ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    "M": ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "Q": ("01110", "10001", "10001", "10001", "10101", "10010", "01101"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "U": ("10001", "10001", "10001", "10001", "10001", "10001", "01110"),
    "X": ("10001", "10001", "01010", "00100", "01010", "10001", "10001"),
    "Y": ("10001", "10001", "01010", "00100", "00100", "00100", "00100"),
    "Z": ("11111", "00001", "00010", "00100", "01000", "10000", "11111"),
    "q": ("00000", "01101", "10011", "10001", "01111", "00001", "00001"),
    "+": ("00000", "00100", "00100", "11111", "00100", "00100", "00000"),
    "-": ("00000", "00000", "00000", "11111", "00000", "00000", "00000"),
    "i": ("010", "000", "110", "010", "010", "010", "111"),
    ".": ("0", "0", "0", "0", "0", "0", "1"),
    "%": ("11000", "11001", "00010", "00100", "01000", "10011", "00011"),
}

ROWS = (2100, 3200, 4300)
CHART_LEFT = 1550
CHART_STEP = 1350
CHART_TOP = 6700
CHART_BOTTOM = 10100
BAR_WIDTH = 800
# Existing RGB332 entries, shared with the framebuffer.
SLATE, BLUE, VIOLET, TEAL, ORANGE = 78, 47, 107, 17, 204


def install(video: Framebuffer, gates: tuple[str, ...]) -> None:
    """Install the panel, reusable circuit columns, and probability overlays."""
    top = video.top(0)

    def box(pen: TTGlyphPen, x0: int, y0: int, x1: int, y1: int) -> None:
        rectangle(pen, x0, top - y1, x1, top - y0)

    def text(pen: TTGlyphPen, value: str, x: int, y: int, unit: int) -> None:
        for char in value:
            if char == " ":
                x += 4 * unit
                continue
            rows = FONT[char]
            for row, bits in enumerate(rows):
                for col, bit in enumerate(bits):
                    if bit == "1":
                        box(
                            pen,
                            x + col * unit,
                            y + row * unit,
                            x + (col + 1) * unit,
                            y + (row + 1) * unit,
                        )
            x += (len(rows[0]) + 1) * unit

    def circle(pen: TTGlyphPen, y: int, radius: int, *, hole: bool = False) -> None:
        for i in range(32):
            angle = i * pi / 16 * (-1 if hole else 1)
            point = 550 + round(radius * cos(angle)), top - y - round(radius * sin(angle))
            (pen.lineTo if i else pen.moveTo)(point)
        pen.closePath()

    def save(name: str, pen: TTGlyphPen, color: int, width: int = 0) -> None:
        glyph = video.cpu.g(name, width=width, internal=False)
        video.outlines[glyph] = pen.glyph()
        video.layers[glyph] = [(glyph, color)]

    panel = TTGlyphPen(None)
    # Open framing keeps panel ink separate from all dynamic marks.
    for x0, y0, x1, y1 in (
        (100, 100, 12700, 160),
        (100, 12640, 12700, 12700),
        (100, 160, 160, 12640),
        (12640, 160, 12700, 12640),
        (400, 5500, 12400, 5560),
    ):
        box(panel, x0, y0, x1, y1)
    text(panel, "QUANTUM CIRCUIT", 400, 400, 80)
    text(panel, "3 QUBITS", 9850, 485, 58)
    for i, y in enumerate(ROWS):
        text(panel, f"q{i}", 390, y - 210, 60)
    text(panel, "PROBABILITY", 400, 5850, 65)
    for label, level in (
        ("100", CHART_TOP),
        ("50", (CHART_TOP + CHART_BOTTOM) // 2),
        ("0", CHART_BOTTOM),
    ):
        text(panel, label, 1200 - 300 * len(label), level - 175, 50)
    text(panel, "PHASE", 300, 11530, 38)
    for index in range(8):
        x = CHART_LEFT + index * CHART_STEP
        # A thin outline makes the full scale visible even for zero probability.
        for x0, y0, x1, y1 in (
            (x, CHART_TOP, x + BAR_WIDTH, CHART_TOP + 40),
            (x, CHART_BOTTOM - 40, x + BAR_WIDTH, CHART_BOTTOM),
            (x, CHART_TOP + 40, x + 40, CHART_BOTTOM - 40),
            (x + BAR_WIDTH - 40, CHART_TOP + 40, x + BAR_WIDTH, CHART_BOTTOM - 40),
        ):
            box(panel, x0, y0, x1, y1)
        text(panel, f"{index:03b}", x - 42, 10500, 52)
    save("qc.panel", panel, SLATE)

    # Stabilizer probabilities are uniform on the occupied basis states.
    for count, percent in ((1, "100"), (2, "50"), (4, "25"), (8, "12.5")):
        pen = TTGlyphPen(None)
        text(pen, f"{count} X {percent}%", 9100, 5850, 65)
        save(f"qc.probability.{count}", pen, TEAL)

    for gate in (*gates, "blank"):
        pen = TTGlyphPen(None)
        kind = gate.rstrip("012")
        affected = tuple(map(int, gate[len(kind) :]))
        for row, y in enumerate(ROWS):
            if row in affected:
                if kind == "swap":
                    edge = 350
                elif kind == "cz" or (kind == "c" and row == affected[0]):
                    edge = 400
                elif kind == "c":
                    edge = 250
                else:
                    edge = 180
                box(pen, 0, y - 35, edge, y + 35)
                box(pen, 1100 - edge, y - 35, 1100, y + 35)
            else:
                box(pen, 0, y - 35, 1100, y + 35)
        if len(affected) == 2:
            a, b = affected
            box(pen, 515, min(ROWS[a], ROWS[b]), 585, max(ROWS[a], ROWS[b]))
            for row in affected:
                y = ROWS[row]
                if kind == "swap":
                    pen.moveTo((320, top - y + 170))
                    for dx, dy in (
                        (-170, 230),
                        (0, 60),
                        (170, 230),
                        (230, 170),
                        (60, 0),
                        (230, -170),
                        (170, -230),
                        (0, -60),
                        (-170, -230),
                        (-230, -170),
                        (-60, 0),
                    ):
                        pen.lineTo((550 + dx, top - y + dy))
                    pen.closePath()
                elif kind == "c" and row == b:
                    circle(pen, y, 340)
                    circle(pen, y, 260, hole=True)
                    box(pen, 510, y - 300, 590, y + 300)
                    box(pen, 250, y - 40, 850, y + 40)
                else:
                    circle(pen, y, 160)
        elif affected:
            y = ROWS[affected[0]]
            for x0, y0, x1, y1 in (
                (180, y - 370, 920, y - 300),
                (180, y + 300, 920, y + 370),
                (180, y - 300, 250, y + 300),
                (850, y - 300, 920, y + 300),
            ):
                box(pen, x0, y0, x1, y1)
            text(pen, kind.upper(), 385, y - 230, 65)
        color = (SLATE, VIOLET, BLUE)[len(affected)]
        save(f"qc.gate.{gate}", pen, color, 1100)

    for index in range(8):
        x = CHART_LEFT + index * CHART_STEP
        for denominator in (1, 2, 4, 8):
            pen = TTGlyphPen(None)
            height = (CHART_BOTTOM - CHART_TOP - 120) // denominator
            box(pen, x + 80, CHART_BOTTOM - 60 - height, x + BAR_WIDTH - 80, CHART_BOTTOM - 60)
            save(f"qc.bar.{index}.{denominator}", pen, TEAL)
        for symbol, mark in (("plus", "+"), ("minus", "-"), ("i", "+i"), ("negi", "-i")):
            pen = TTGlyphPen(None)
            text(pen, mark, x + (85 if "i" in mark else 225), 11420, 70)
            save(f"qc.phase.{index}.{symbol}", pen, ORANGE if "-" in mark else VIOLET)
