"""Built-in offline pages. All coordinates are in the common browser viewport."""

from math import cos, pi, sin, sqrt

from src.display.browser.art import GOLD, INK, LINK, MUTED, POSITIVE, PURPLE, RED, Drawing
from src.display.quantum_art import BLUE, ORANGE, TEAL, VIOLET
from src.display.types import Point


def search(d: Drawing, y: int, w: int = 9160) -> None:
    x = 6400 - w // 2
    d.box(x, y, w, 1110, MUTED, radius=555, stroke=48)
    d.dot(x + 551, y + 480, 190, INK, stroke=60)
    d.line([(x + 669, y + 616), (x + 855, y + 802)], 68, INK)
    d.box(x + 1165, y + 255, 43, 595, LINK)
    d.box(x + w - 765, y + 215, 244, 461, BLUE, radius=121)
    d.line(
        [
            (x + w - 893, y + 457),
            (x + w - 893, y + 618),
            (x + w - 753, y + 770),
            (x + w - 531, y + 770),
            (x + w - 390, y + 618),
            (x + w - 390, y + 457),
        ],
        45,
        POSITIVE,
    )
    d.box(x + w - 663, y + 764, 45, 145, POSITIVE)


def google(d: Drawing) -> None:
    d.text("Gmail   Images", 7430, 2690, 416)
    for i in range(3):
        for j in range(3):
            d.dot(11400 + 172 * i, 2650 + 172 * j, 53)

    # Build the wordmark from round counters and an open G and e.
    def arc(cx: int, cy: int, r: int, weight: int, angle: float, end: float, color: int) -> None:
        outer, inner = r + weight / 2, r - weight / 2
        steps = [angle + (end - angle) * i / 40 for i in range(41)]
        d.polygon(
            [
                (cx + rad * cos(t), cy + rad * sin(t))
                for rad, angles in ((outer, steps), (inner, steps[::-1]))
                for t in angles
            ],
            color,
        )

    arc(3530, 4890, 855, 268, -0.82, -2 * pi + 0.04, BLUE)
    d.box(3520, 4820, 995, 239, BLUE)
    for x, color in ((5360, RED), (6790, GOLD)):
        d.dot(x, 5200, 670, color, stroke=253)
    d.dot(8220, 5200, 670, BLUE, stroke=250)
    d.box(8650, 4550, 245, 1340, BLUE)
    arc(8220, 5880, 550, 245, 0, 2.73, BLUE)
    d.box(9130, 3890, 260, 1940, POSITIVE)
    arc(10280, 5200, 544, 248, -0.20, -2 * pi + 0.55, RED)
    d.polygon([(9780, 5270), (10816, 4867), (10934, 5067), (9864, 5479)], RED)
    search(d, 7020)
    d.button("Google Search", 1230, 8760, 4420, INK)
    d.button("I'm Feeling Lucky", 6010, 8760, 5560, LINK)
    d.box(570, 10630, 11660, 37, MUTED)
    d.text("About    Store", 650, 11040, 406, MUTED)
    d.text("Privacy    Terms", 8130, 11040, 406, MUTED)


def github(d: Drawing) -> None:
    # Branch junction in an octagonal repository seal.
    d.polygon(
        [
            (630, 2920),
            (915, 2635),
            (1390, 2635),
            (1675, 2920),
            (1675, 3395),
            (1390, 3680),
            (915, 3680),
            (630, 3395),
        ]
    )
    for x, y in ((991, 2915), (991, 3420), (1330, 2995)):
        d.dot(x, y, 94, hole=True)
    d.box(953, 2995, 76, 344, hole=True)
    d.box(1292, 3080, 76, 171, hole=True)
    d.box(1029, 3175, 263, 76, hole=True)
    d.text("GitHub", 1990, 2790, 905, bold=True)
    d.text("Issues   Pull requests", 6580, 3020, 408, MUTED)
    d.box(555, 4120, 11690, 40, MUTED)
    d.text("stone-zeng /", 650, 4610, 541, LINK)
    d.text("opentype-os", 4870, 4610, 541, LINK, bold=True)
    d.box(9610, 4450, 2360, 680, MUTED, radius=335, stroke=41)
    d.text("Public", 10790, 4640, 428, MUTED, center=True)
    d.text("<> Code", 700, 5710, 505, bold=True)
    d.text("Actions   Security   Insights", 3500, 5710, 475, MUTED)
    d.box(580, 6390, 11640, 38, MUTED)
    d.box(670, 6310, 2250, 118, ORANGE)
    d.box(650, 6880, 11500, 2340, MUTED, radius=175, stroke=41)
    for i, (label, note) in enumerate(
        (("main", "Latest commit"), ("src/", "OpenType machine"), ("docs/", "User guide"))
    ):
        y = 7100 + 765 * i
        if i:
            d.box(665, y - 230, 11470, 32, MUTED)
            d.box(1080, y + 60, 475, 310, BLUE, radius=42)
            d.box(1080, y - 12, 229, 135, BLUE, radius=24)
        else:
            d.line([(1070, y + 170), (1550, y + 170)], 52, POSITIVE)
            d.dot(1310, y + 170, 130, POSITIVE)
        d.text(label, 1900, y, 490, bold=True)
        d.text(note, 5500, y + 30, 425, MUTED)
    d.text("README.md", 710, 9770, 445, POSITIVE, bold=True)
    d.text("An operating system inside a font.", 710, 10510, 520)


def wikipedia(d: Drawing) -> None:
    d.text("WIKIPEDIA", 6400, 2810, 1190, center=True, width=1.08)
    d.text("The Free Encyclopedia", 6400, 3950, 450, MUTED, center=True)
    # The globe's middle band is open so that the W reads on both faces.
    x, y, radius = 6400, 6720, 1740
    d.dot(x, y, radius, INK, stroke=68)
    for sign in (-1, 1):
        for k in (0, 0.53):
            for side in (1,) if not k else (-1, 1):
                points = [
                    (x + side * k * sqrt(radius**2 - h**2), y + sign * h)
                    for h in [*range(800, radius, 65), radius]
                ]
                d.line(points, 42, MUTED)
        d.line([(x - 1310, y + 1100 * sign), (x + 1310, y + 1100 * sign)], 43, MUTED)
    d.line([(5240, 6110), (5750, 7300), (6400, 6110), (7010, 7300), (7570, 6110)], 145)
    for i, (lang, other) in enumerate(
        (("English", "Deutsch"), ("Español", "Italiano"), ("Français", "Português"))
    ):
        for cx, name in ((2380, lang), (10420, other)):
            d.text(name, cx, 5100 + 1420 * i, 560, LINK, bold=True, center=True)
            d.box(cx - 810, 5730 + 1420 * i, 1620, 37, MUTED)
    search(d, 9140, 8280)
    d.text("Read in your language", 6400, 10840, 476, LINK, center=True)


def example(d: Drawing) -> None:
    d.box(1000, 4110, 10800, 5510, MUTED, radius=430, stroke=50)
    d.box(1660, 4850, 1190, 100, BLUE)
    d.text("Example Domain", 1640, 5440, 1010, bold=True)
    d.text("This domain is for use in", 1680, 6870, 527)
    d.text("documentation examples.", 1680, 7620, 527)
    d.text("Learn more  ->", 1680, 8650, 510, LINK, bold=True)
    d.box(1680, 9140, 3650, 43, LINK)


def composer(d: Drawing, prompt: str, color: int) -> None:
    d.box(1110, 7880, 10580, 2040, MUTED, radius=490, stroke=54)
    d.text(prompt, 1630, 8350, 554, MUTED)
    d.box(1795, 9150, 55, 425, color)
    d.box(1610, 9335, 425, 55, color)
    d.dot(10920, 9170, 440, color, stroke=63)
    d.line([(10920, 9410), (10920, 8940)], 73, color)
    d.line([(10722, 9130), (10920, 8930), (11118, 9130)], 73, color)


def deepseek(d: Drawing) -> None:
    # Curved whale, a split tail and a small negative eye and belly.
    pen = d.pen(BLUE)

    def pt(x: int, y: int) -> Point:
        return x, d.top - y

    pen.moveTo(pt(4620, 4070))
    pen.qCurveTo(pt(4950, 2960), pt(6210, 3640))
    pen.qCurveTo(pt(7700, 4400), pt(7820, 3700))
    pen.qCurveTo(pt(7400, 3510), pt(7440, 2980))
    pen.qCurveTo(pt(8000, 2990), pt(8140, 3410))
    pen.qCurveTo(pt(8360, 3080), pt(8830, 3190))
    pen.qCurveTo(pt(8750, 3670), pt(8200, 3790))
    pen.qCurveTo(pt(7700, 5450), pt(5910, 5010))
    pen.qCurveTo(pt(5080, 4770), pt(4620, 4070))
    pen.closePath()
    d.dot(5360, 3900, 85, BLUE, hole=True)
    d.polygon(
        [(4930, 4300), (5710, 4530), (6450, 4740), (7000, 4780), (6390, 4870), (5740, 4700)],
        BLUE,
        hole=True,
    )
    d.polygon([(6040, 3640), (6150, 3070), (6790, 3970)], BLUE)
    d.text("deepseek", 6400, 5510, 1050, LINK, center=True, bold=True)
    d.text("How can I help you today?", 6400, 6820, 523, center=True)
    composer(d, "Message DeepSeek", LINK)
    for left, label in ((1460, "DeepThink"), (5220, "Search")):
        d.box(left, 10320, 3380, 755, LINK, radius=380, stroke=46)
        d.text(label, left + 1690, 10542, 445, LINK, center=True)


def youtube(d: Drawing) -> None:
    def play(x: int, y: int, size: int, color: int, *, hole: bool = False) -> None:
        d.polygon(
            [(x - size, y - size), (x + 0.75 * size, y), (x - size, y + size)], color, hole=hole
        )

    d.box(690, 2730, 1580, 1105, RED, radius=335)
    play(1570, 3285, 312, RED, hole=True)
    d.text("YouTube", 2520, 2930, 935, bold=True, width=0.86)
    d.box(6770, 2840, 5250, 900, MUTED, stroke=43, radius=450)
    d.text("Search", 7150, 3100, 469, MUTED)
    d.dot(11440, 3220, 160, MUTED, stroke=48)
    d.line([(11545, 3325), (11703, 3483)], 50, MUTED)
    d.box(620, 4270, 11560, 42, MUTED)
    d.text("All    Music    Gaming    Live", 800, 4720, 520, bold=True)
    d.box(750, 5300, 1040, 84, RED)
    for i, (title, color, length) in enumerate(
        (("Font tour", PURPLE, "3:14"), ("Pixel art", TEAL, "6:40"))
    ):
        x, y = 740 + 5910 * i, 5840
        d.box(x, y, 5400, 3180, color, stroke=59, radius=234)
        if not i:
            d.text("Aa", x + 520, y + 590, 2080, PURPLE, bold=True)
            d.box(x + 430, y + 2250, 2960, 57, VIOLET)
        else:
            d.pixels(
                (
                    "01100000000",
                    "01100001000",
                    "00000011100",
                    "00010110110",
                    "00111000011",
                    "01101110111",
                    "11000111111",
                    "11111111111",
                ),
                x + 575,
                y + 660,
                226,
                TEAL,
            )
        d.dot(x + 4190, y + 1360, 633, color, stroke=63)
        play(x + 4310, y + 1360, 323, color)
        d.text(length, x + 3800, y + 2450, 488, bold=True)
        d.box(x + 160, y + 3121, 3470 - i * 2000, 75, RED)
        d.dot(x + 320, 9830, 310, color)
        d.text(title, x + 880, 9640, 580, bold=True)
        d.text("OpenType OS", x + 890, 10470, 445, MUTED)


def timeline(d: Drawing) -> None:
    d.polygon([(5050, 2560), (5790, 2560), (7750, 4990), (7010, 4990)])
    d.polygon([(5340, 2705), (5720, 2705), (7460, 4845), (7080, 4845)], hole=True)
    d.line([(5210, 4990), (6230, 3830)], 183)
    d.line([(6530, 3550), (7430, 2570)], 183)
    d.text("For you", 3480, 5600, 532, center=True, bold=True)
    d.text("Following", 9290, 5600, 532, MUTED, center=True)
    d.box(730, 6250, 11340, 42, MUTED)
    d.box(2380, 6195, 2200, 110, BLUE)
    d.dot(1460, 7330, 538, MUTED, stroke=74)
    d.label("OS", 1460, 7155, 48, MUTED, center=True)
    d.text("OpenType OS", 2420, 6890, 555, bold=True)
    d.dot(6530, 7080, 196, BLUE)
    d.text("@stone_zeng", 7020, 6940, 439, MUTED)
    d.text("This post lives in a font.", 2420, 7950, 566)
    d.text("#OpenType  #GSUB", 2420, 8820, 537, LINK)
    d.box(2390, 10080, 515, 358, MUTED, radius=120, stroke=46)
    d.line([(2550, 10420), (2480, 10587), (2740, 10412)], 42, MUTED)
    d.text("12", 3100, 10080, 426, MUTED)
    d.line([(5150, 10200), (5150, 10080), (5670, 10080), (5670, 10460), (5150, 10460)], 54, TEAL)
    d.text("32", 5900, 10080, 426, TEAL)
    d.polygon(
        [
            (8190, 10540),
            (7920, 10240),
            (7920, 10080),
            (8030, 9980),
            (8190, 10090),
            (8350, 9980),
            (8460, 10080),
            (8460, 10240),
        ],
        RED,
    )
    d.text("128", 8680, 10080, 426, RED)


def chatgpt(d: Drawing) -> None:
    # Six interlocking lobes leave a regular, open hexagon at the center.
    for i in range(6):
        angle = i * pi / 3

        def rotate(x: float, y: float, a: float = angle) -> Point:
            return 6400 + x * cos(a) - y * sin(a), 4520 + x * sin(a) + y * cos(a)

        path = [rotate(-390, 225), rotate(-390, -780), rotate(49, -1034)]
        for j in range(1, 17):
            t = (j / 8 - 0.5) * pi / 3
            path.append(rotate(323 + 548 * sin(t), -559 - 548 * cos(t)))
        path.append(rotate(871, 52))
        d.line(path, 136, INK)
    d.text("ChatGPT", 6400, 2520, 490, MUTED, center=True, bold=True)
    d.text("What can I help with?", 6400, 6260, 762, center=True, bold=True)
    composer(d, "Ask anything", INK)
    d.text("Explain    Write    Code", 6400, 10680, 493, LINK, center=True)


def help_page(d: Drawing) -> None:
    d.label("WEB GUIDE", 705, 2720, 90, center=False)
    rows = (
        (
            "Sites",
            "google.com   github.com   x.com",
            "wikipedia.org   example.com",
            "deepseek.com  youtube.com  chatgpt.com",
        ),
        ("Local", "file://name   <p>Hi</p>   html:Hello", "about:blank   about:help   about:os"),
        ("HTML", "h1 h2 p div br hr li b strong a", "code mark button input"),
        ("HTTP", "200  301  302  400  403  404  418"),
    )
    y = 3760
    for row in rows:
        d.box(675, y, 11450, 38, MUTED)
        d.text(row[0], 720, y + 308, 505, LINK, bold=True)
        for value in row[1:]:
            d.text(value, 2720, y + 355, 414)
            y += 687
        y += 435
    d.text("Tip  Try chrome teapot", 720, 11070, 440, PURPLE, bold=True)


def system(d: Drawing) -> None:
    d.box(960, 3350, 10880, 7100, MUTED, radius=350, stroke=50)
    d.box(1650, 4140, 1810, 1810, LINK, radius=263, stroke=78)
    d.label("OS", 2555, 4650, 112, LINK, center=True)
    d.text("OpenType OS", 4040, 4280, 934, bold=True)
    d.text("Built-in web browser", 4050, 5360, 475, MUTED)
    d.box(1670, 6660, 9450, 39, MUTED)
    for i, (label, value) in enumerate(
        (
            ("Renderer", "GSUB + GPOS"),
            ("Viewport", "32 x 10 cells"),
            ("Input", "96 ASCII bytes"),
            ("Network", "Offline"),
        )
    ):
        d.text(label, 1710, 7210 + i * 741, 523, bold=True)
        d.text(value, 5640, 7210 + i * 741, 523, POSITIVE if i == 3 else LINK)


def install(d: Drawing) -> dict[str, list[str]]:
    result = {}
    for name, draw in (
        ("google", google),
        ("github", github),
        ("wikipedia", wikipedia),
        ("example", example),
        ("deepseek", deepseek),
        ("youtube", youtube),
        ("x", timeline),
        ("chatgpt", chatgpt),
        ("help", help_page),
        ("os", system),
    ):
        draw(d)
        result[name] = d.save("page." + name)
    return result
