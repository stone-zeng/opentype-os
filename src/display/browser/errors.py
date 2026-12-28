"""HTTP cards and an original pixel dinosaur on the missing-page horizon."""

from fontTools.ttLib.tables.TupleVariation import TupleVariation

from src.display.browser.art import ERROR, INK, LINK, MUTED, PURPLE, Drawing
from src.display.browser.routes import LOCATIONS, PAGES
from src.display.quantum_art import ORANGE, TEAL


def landscape(d: Drawing) -> list[str]:
    """Translate separate pieces of the scene without altering the pen advance."""
    scene = []

    def move(name: str, axis: str, dx: int, dy: int) -> None:
        for glyph in d.save(name):
            count = len(d.video.outlines[glyph].coordinates)
            motion = TupleVariation({axis: (0, 1, 1)}, [(dx, dy)] * count + [(0, 0)] * 4)
            d.video.browser.variations[glyph] = [motion]
            scene.append(glyph)

    # A crested, two-tone theropod. Independent neckerchief and belly
    # contours share the same axis delta as the feet and tail.
    rex = (
        "................1..1.........",
        "...............11.111.1......",
        "...............11111111......",
        "..............11111111111....",
        "..............111..1111111...",
        "..............111..111111111.",
        "..............111111111111.1.",
        "...............1111111111111.",
        "...............11111..1..1...",
        "..............111111.........",
        ".............111111111111....",
        "............11111111111......",
        "...........111111111.........",
        "1.........11111111.111.......",
        "11......1111111111...1.......",
        ".1111111111111111............",
        "..11111111111111.............",
        "....11111111111..............",
        "......1111..111..............",
        ".....111.....11..............",
        "....111......1111............",
        "....11111....1111............",
    )
    d.pixels(rex, 2190, 4450, 90)
    d.pixels(("..11111", "1111111", "111....", "..111.."), 2820, 5350, 90, ORANGE)
    d.pixels(("....1", "...11", "..11.", ".11.."), 3450, 5710, 90, TEAL)
    move("dino", "CURY", 0, 1820)

    cactus = (
        ".....11.....",
        "....1111....",
        "....1111....",
        "....1111..1.",
        ".1..1111.111",
        "111.1111.111",
        "111.1111.111",
        "111.1111111.",
        "111.111111..",
        "11111111....",
        ".1111111....",
        "..111111....",
        "....1111....",
        "....1111....",
        "....1111....",
        "....1111....",
    )
    d.pixels(cactus, 10280, 4990, 90, TEAL)
    move("cactus", "TIME", -9600, 0)
    cloud = (
        ".....11111......",
        "...11.....11....",
        "..1.........11..",
        ".1............1.",
        "1111111111111111",
    )
    d.pixels(cloud, 7550, 3100, 106, MUTED)
    d.pixels(cloud, 10140, 3730, 70, MUTED)
    move("cloud", "TIME", -2050, 0)
    # Keep the horizon fixed. The pebbles scroll within its two ends.
    for i in range(17):
        d.box(2580 + 553 * i, 6630 + (i * 157) % 357, 83 + i * 71 % 202, 53, MUTED)
    move("ground", "TIME", -1830, 0)
    d.box(620, 6430, 11560, 68, INK)
    d.label("404 NOT FOUND", 6400, 7740, 122, center=True)
    d.text("DNS_PROBE_FINISHED_NXDOMAIN", 6400, 9150, 488, MUTED, center=True)
    d.button("RELOAD", 4830, 10120, 3140)
    return [*d.save("page.404"), *scene]


def redirects(d: Drawing) -> dict[str, list[str]]:
    d.box(810, 3640, 11180, 6480, MUTED, radius=405, stroke=54)
    d.line([(1790, 5380), (1790, 4630), (3240, 4630)], 118, ORANGE)
    d.line([(2820, 4180), (3270, 4630), (2820, 5080)], 118, ORANGE)
    d.label("REDIRECT", 3730, 4410, 94, ORANGE)
    d.box(1570, 6890, 9630, 38, MUTED)
    d.text("Location:", 1560, 7460, 531, bold=True)
    common = d.save("redirect")
    titles = {}
    for code, title in ((301, "301 Moved Permanently"), (302, "302 Found")):
        d.text(title, 1540, 5820, 708, bold=True)
        titles[code] = d.save(f"page.{code}")
    # A domain upgrade and a redirect from an alias can share a destination.
    links = {}
    for path in dict.fromkeys(LOCATIONS.values()):
        url = "https://" + path
        size = min(541, 16_000 // len(url))
        d.text(url, 1560, 8330, size, LINK, bold=True)
        d.box(1570, 8330 + size, len(url) * size * 0.6, 42, LINK)
        links[path] = d.save("location." + path.replace("/", "."))
    return {page: [*common, *titles[PAGES[page]], *links[path]] for page, path in LOCATIONS.items()}


def error(d: Drawing, code: int, title: str, hint: str) -> list[str]:
    d.box(1250, 3710, 10300, 6500, MUTED, radius=375, stroke=54)
    d.label(str(code), 6400, 4560, 228, ERROR, center=True)
    d.text(title, 6400, 7000, 871, bold=True, center=True)
    d.text(hint, 6400, 8350, 461, MUTED, center=True)
    d.text("chrome about:help", 6400, 9170, 454, LINK, center=True)
    return d.save(f"page.{code}")


def teapot(d: Drawing) -> list[str]:
    d.dot(8300, 5510, 890, PURPLE, stroke=235)
    d.polygon(
        [(4930, 5340), (3670, 5000), (3400, 4570), (2620, 4570), (3250, 6010), (5010, 6530)], PURPLE
    )
    d.box(4500, 4690, 3800, 2430, PURPLE, radius=1180)
    d.box(5240, 4260, 2320, 268, PURPLE, radius=135)
    d.dot(6400, 4030, 183, PURPLE)
    d.label("418", 6400, 5480, 111, PURPLE, center=True)
    d.box(5270, 5360, 2260, 1000, PURPLE, hole=True, radius=165)
    for x in (5540, 6400, 7260):
        d.line([(x, 3560), (x + 120, 3330), (x - 107, 3090), (x, 2850)], 67, ORANGE)
    d.box(3540, 7360, 5720, 90, MUTED)
    d.text("I'm a teapot", 6400, 8450, 936, center=True, bold=True)
    d.text("Tea only. No coffee.", 6400, 9860, 564, MUTED, center=True)
    return d.save("page.418")


def install(d: Drawing) -> dict[str, list[str]]:
    missing = landscape(d)
    forbidden = error(d, 403, "Forbidden", "Access denied to this resource.")
    return {
        **redirects(d),
        "missing": missing,
        "absent": missing,
        "forbidden": forbidden,
        "directory": forbidden,
        "bad": error(d, 400, "Bad Request", "Check the scheme or input length."),
        "teapot": teapot(d),
    }
