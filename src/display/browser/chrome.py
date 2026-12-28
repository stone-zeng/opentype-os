"""Open browser frame and page-dependent chrome in the shared display slot."""

from math import cos, pi, sin
from typing import TYPE_CHECKING

from src.display.browser import errors, sites
from src.display.browser.art import (
    ERROR,
    GOLD,
    GREEN,
    INK,
    LINK,
    MUTED,
    POSITIVE,
    PURPLE,
    RED,
    Drawing,
)
from src.display.browser.routes import ABOUT, INLINE, LOCATIONS, PAGES, SITES
from src.display.quantum_art import ORANGE

if TYPE_CHECKING:
    from src.display.framebuffer import Framebuffer
    from src.font.color import Color

TITLES = {
    "google": "Google",
    "github": "GitHub",
    "wikipedia": "Wikipedia",
    "example": "Example",
    "deepseek": "DeepSeek",
    "youtube": "YouTube",
    "x": "X",
    "chatgpt": "ChatGPT",
    **{name: "about:" + name for name in ABOUT},
    "file": "Local file",
    **dict.fromkeys(INLINE, "HTML"),
}


def frame(d: Drawing) -> list[str]:
    # Leave every text field and the entire viewport transparent. No ink
    # in a different glyph depends on this frame being painted first.
    d.box(65, 65, 12670, 12670, INK, radius=315, stroke=65)
    d.line(
        [
            (105, 1050),
            (1920, 1050),
            (1920, 495),
            (2110, 305),
            (6270, 305),
            (6460, 495),
            (6460, 1050),
            (12700, 1050),
        ],
        44,
        MUTED,
    )
    d.box(115, 2120, 12570, 52, MUTED)
    d.box(115, 11825, 12570, 50, MUTED)
    for i, color in enumerate((RED, GOLD, GREEN)):
        d.dot(530 + 480 * i, 590, 150, color)
    d.line([(5870, 560), (6130, 820)], 53, MUTED)
    d.line([(6130, 560), (5870, 820)], 53, MUTED)
    d.box(7080, 440, 60, 410, INK)
    d.box(6905, 615, 410, 60, INK)
    for x in range(11740, 12420, 255):
        d.dot(x, 605, 65, INK)
    # Toolbar arrows and a circular reload icon.
    for x, sign in ((525, -1), (1050, 1)):
        d.line([(x - sign * 85, 1410), (x + sign * 95, 1595), (x - sign * 85, 1780)], 60, INK)
        d.line([(x - sign * 225, 1595), (x + sign * 75, 1595)], 60, INK)
    arc = [i * pi / 18 for i in range(-5, -35, -1)]
    d.line([(1535 + 175 * cos(t), 1595 + 175 * sin(t)) for t in arc], 49, INK)
    d.polygon([(1690, 1350), (1690, 1555), (1485, 1555)], INK)
    d.box(1925, 1210, 9140, 760, MUTED, radius=300, stroke=38)
    d.label("OPENTYPE WEB", 10650, 12105, 44, MUTED, center=True)
    d.box(8780, 12075, 44, 390, MUTED)
    return d.save("chrome")


def mode(d: Drawing, key: str) -> list[str]:
    # A small, distinct silhouette accompanies the explicit footer label.
    color = {"HTTPS": POSITIVE, "HTML": PURPLE, "REDIRECT": ORANGE, "ERROR": ERROR}.get(key, LINK)
    d.box(2170, 545, 275, 275, color, radius=69, stroke=65)
    x, y = 2260, 1580
    if key == "HTTPS":
        d.box(x - 107, y - 203, 214, 225, POSITIVE, radius=108, stroke=47)
        d.box(x - 147, y - 55, 294, 235, POSITIVE, radius=44)
    elif key == "HTML":
        for s in (-1, 1):
            d.line([(x + s * 110, y - 106), (x + s * 193, y), (x + s * 110, y + 106)], 46, PURPLE)
        d.line([(x + 46, y - 152), (x - 46, y + 152)], 42, PURPLE)
    elif key == "FILE":
        d.line(
            [
                (x - 140, y - 168),
                (x + 30, y - 168),
                (x + 137, y - 61),
                (x + 137, y + 172),
                (x - 140, y + 172),
                (x - 140, y - 192),
            ],
            48,
            LINK,
        )
        d.box(x - 65, y + 40, 130, 40, LINK)
    elif key == "ABOUT":
        d.dot(x, y, 188, LINK, stroke=44)
        d.dot(x, y - 73, 32, LINK)
        d.box(x - 25, y - 12, 50, 116, LINK)
    elif key == "REDIRECT":
        d.line([(x - 151, y + 130), (x - 151, y - 57), (x + 131, y - 57)], 59, ORANGE)
        d.line([(x + 35, y - 175), (x + 153, y - 57), (x + 35, y + 61)], 55, ORANGE)
    else:
        d.line([(x - 132, y - 132), (x + 132, y + 132)], 70, ERROR)
        d.line([(x + 132, y - 132), (x - 132, y + 132)], 70, ERROR)
    d.text(key, 7520, 12110, 395, MUTED, center=True, bold=True)
    return d.save("mode." + key.lower())


def badge(d: Drawing, code: int, reason: str) -> list[str]:
    color = {200: POSITIVE, 301: ORANGE, 302: ORANGE, 418: PURPLE}.get(code, ERROR)
    d.box(11265, 1220, 1200, 745, color, radius=190, stroke=48)
    d.label(str(code), 11865, 1410, 51, color, center=True)
    value = f"HTTP/1.1 {code} {reason}"
    d.text(value, 425, 12110, min(410, 9730 // len(value)), color, bold=True)
    return d.save(f"status.{code}")


def tab(d: Drawing, title: str) -> list[str]:
    d.text(title, 2650, 503, 498, INK, bold=True, max_width=2970)
    return d.save("tab." + title.replace(":", ".").replace(" ", ""))


def install(video: Framebuffer, status: dict[int, tuple[str, Color]]) -> dict[str, list[str]]:
    d = Drawing(video)
    common = frame(d)
    badges = {k: badge(d, k, reason) for k, (reason, _) in status.items()}
    titles = {k: TITLES.get(k, str(code)) for k, code in PAGES.items()}
    tabs = {title: tab(d, title) for title in dict.fromkeys(titles.values())}
    modes = {k: mode(d, k) for k in ("HTTPS", "ABOUT", "FILE", "HTML", "REDIRECT", "ERROR")}
    bodies = sites.install(d) | errors.install(d)
    # Make the page marker expand in the existing final pass. Motion is
    # entirely in gvar and does not select another lookup or page.
    pages = {}
    for key, code in PAGES.items():
        if key in SITES:
            kind = "HTTPS"
        elif key in ABOUT:
            kind = "ABOUT"
        elif key in INLINE:
            kind = "HTML"
        elif key in ("file", "absent", "directory"):
            kind = "FILE"
        elif key in LOCATIONS:
            kind = "REDIRECT"
        else:
            kind = "ERROR"
        pages[video.browser.pages[key]] = [
            *common,
            *badges[code],
            *modes[kind],
            *tabs[titles[key]],
            *bodies.get(key, []),
        ]
    return pages
