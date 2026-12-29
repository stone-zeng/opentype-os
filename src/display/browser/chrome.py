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
from src.display.browser.routes import ABOUT, INLINE, LOCATIONS, PAGES
from src.display.quantum_art import ORANGE

if TYPE_CHECKING:
    from src.display.framebuffer import Framebuffer
    from src.font.color import Color

TAB_COUNT = 3
TAB_STEP = 2920
TITLES = {
    **{key: str(code) for key, code in PAGES.items()},
    **{key: site.title for key, site in sites.SITES.items()},
    **{name: "about:" + name for name in ABOUT},
    "file": "Local file",
    **dict.fromkeys(INLINE, "HTML"),
}


def frame(d: Drawing) -> list[str]:
    # Leave every text field and the entire viewport transparent. No ink
    # in a different glyph depends on this frame being painted first.
    d.box(65, 65, 12670, 12670, INK, radius=315, stroke=65)
    d.box(115, 2120, 12570, 52, MUTED)
    d.box(115, 11825, 12570, 50, MUTED)
    for i, color in enumerate((RED, GOLD, GREEN)):
        d.dot(530 + 480 * i, 590, 150, color)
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


def tab_name(title: str) -> str:
    return "tab." + title.replace(":", ".").replace(" ", "")


def tab(d: Drawing, key: str, kind: str) -> None:
    """Draw a movable title and icon without any of the page body."""
    title = TITLES[key]
    if key in sites.SITES:
        sites.SITES[key].icon.draw(d, 2305, 685, 430)
    else:
        color = {"HTML": PURPLE, "REDIRECT": ORANGE, "ERROR": ERROR}.get(kind, LINK)
        d.box(2170, 545, 275, 275, color, radius=69, stroke=65)
    d.text(title, 2640, 512, 470, INK, bold=True, max_width=TAB_STEP - 870)
    d.save(tab_name(title), layered=True, mark=True)


def strip(d: Drawing, count: int) -> list[str]:
    """Outline the newest tab, leaving a bottom rule below inactive tabs."""
    left = 1920 + (count - 1) * TAB_STEP
    right = left + (3440 if count == TAB_COUNT else 3920)
    d.line(
        [
            (105, 1050),
            (left, 1050),
            (left, 495),
            (left + 190, 305),
            (right - 190, 305),
            (right, 495),
            (right, 1050),
            (12700, 1050),
        ],
        44,
        MUTED,
    )
    for i in range(count - 1):
        d.box(1900 + i * TAB_STEP, 490, 38, 385, MUTED)
    x = right - 435
    d.line([(x - 130, 560), (x + 130, 820)], 53, MUTED)
    d.line([(x + 130, 560), (x - 130, 820)], 53, MUTED)
    x = right + (395 if count == TAB_COUNT else 600)
    d.box(x - 28, 470, 56, 370, INK)
    d.box(x - 185, 627, 370, 56, INK)
    for x in (12000, 12215, 12430):
        d.dot(x, 655, 57, INK)
    return d.save(f"strip.{count}")


def install(video: Framebuffer, status: dict[int, tuple[str, Color]]) -> dict[str, list[str]]:
    d = Drawing(video)
    common = frame(d)
    badges = {k: badge(d, k, reason) for k, (reason, _) in status.items()}
    modes = {k: mode(d, k) for k in ("HTTPS", "ABOUT", "FILE", "HTML", "REDIRECT", "ERROR")}
    bodies = sites.install(d) | errors.install(d)
    # Only the active marker expands into a page. Its title joins the
    # preceding tab marks so GPOS can place them in a single strip.
    pages = {}
    for key, code in PAGES.items():
        if key in sites.SITES:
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
        if video.browser.tabs[key] not in video.layers:
            tab(d, key, kind)
        pages[video.browser.pages[key]] = [
            video.browser.tabs[key],
            *common,
            *badges[code],
            *modes[kind],
            *bodies.get(key, []),
        ]
    return pages
