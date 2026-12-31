"""Shape complete browser sessions through the two mainline faces."""

from unittest.mock import Mock

import pytest
from fontTools.pens.pointInsidePen import PointInsidePen

from src.display.browser.art import Drawing
from src.display.browser.chrome import TAB_STEP
from src.display.browser.sites import SITES
from src.font.color import Color
from tests.support.fonts import Machine, color_layers, instance
from tests.support.framebuffer import PALETTE_START
from tests.support.terminal import screen, shape


def viewport(machine: Machine, command: str) -> list[tuple[str, int, int, int, int]]:
    """Include every glyph in the shared display slot, even invisible leftovers."""
    run = shape(machine, command)
    margin = ("videoMargin", 19_200, 0, 1200, 0)
    assert run.count(margin) == 1
    assert sum(item[3] for item in run) == 33_200
    return run[run.index(margin) + 1 :]


def check_tabs(run: list[tuple[str, int, int, int, int]], *titles: str) -> None:
    """Check the visible tabs in order, including the GPOS shift on both faces."""
    left = next(x for name, x, *_ in run if name == "web.chrome")
    assert [item for item in run if item[0].startswith("web.tab.")] == [
        ("web.tab." + title, left + i * TAB_STEP, -6100, 0, 0) for i, title in enumerate(titles)
    ]
    assert [name for name, *_ in run if name.startswith("web.tabBase.")] == [
        f"web.tabBase.{i}" for i in range(len(titles))
    ]
    assert [name for name, *_ in run if name.startswith("web.strip.") and name.count(".") == 2] == [
        f"web.strip.{len(titles)}"
    ]


def active_page(machine: Machine, command: str) -> list[tuple[str, int, int, int, int]]:
    """The frame, address, status and body must still match a standalone request."""
    return [
        item
        for item in viewport(machine, command)
        if not item[0].startswith(("web.strip.", "web.tabBase.", "web.tab."))
    ]


def test_command_boundary(machine: Machine):
    assert screen(machine, "$url google.com;chromex;chr 41;calc 1 + 2;")[0] == [
        "$ url google.com",
        "> ERR",
        "$ chromex",
        "> ERR",
        "$ chr 41",
        "> A",
        "$ calc 1 + 2",
        "> 3",
        "$",
    ]
    for text in ("chrome google.com;", "$chrome google.com", "$echo chrome file://x;"):
        assert not any(name.startswith("web.") for name, *_ in shape(machine, text))
    assert screen(machine, "$chrome;")[0] == ["$ chrome", "> 400 Bad Request", "$"]
    assert viewport(machine, "$chrome google.com;chrome file://next") == viewport(
        machine, "$chrome google.com;"
    )


@pytest.mark.parametrize("opcode", ["t", "z", "f"])
def test_shell_only_device_calls(machine: Machine, opcode: str):
    # In writable bytecode these unknown sub-opcodes still open VRAM and fault.
    command = rf"$qr Hi;write p \{opcode}H;run p;"
    names = [name for name, *_ in shape(machine, command)]
    assert names.count("solid0") == 256 and "tty.ink.errorB" in names
    assert not any(name.startswith(("web.", "qr.")) for name in names)


@pytest.mark.parametrize("name", ["file://p", "file:///p", "FILE://p"])
def test_current_directory(machine: Machine, name: str):
    prefix = f"$write p root;mkdir d;cd d;write p local;chrome {name};"
    assert screen(machine, prefix + "cat p;")[0][-4:] == ["> 200 OK", "$ cat p", "> local", "$"]
    assert screen(machine, prefix + "rm p;chrome file://p;")[0][-2:] == ["> 404 Not Found", "$"]
    assert screen(machine, prefix + "cd;chrome file://d;")[0][-2:] == ["> 403 Forbidden", "$"]
    assert screen(machine, "$write p;chrome file://p;")[0][-2:] == ["> 200 OK", "$"]


@pytest.mark.parametrize("size, status", [(96, "404 Not Found"), (97, "400 Bad Request")])
def test_stream_limit_and_following_command(machine: Machine, size: int, status: str):
    command = "chrome " + "a" * size
    rows = ["$ " + command[:30], "  " + command[30:60], "  " + command[60:90], "  " + command[90:]]
    assert screen(machine, "$" + command)[0] == rows
    assert screen(machine, f"${command};pwd;")[0] == [*rows, "> " + status, "$ pwd", "> /", "$"]


@pytest.mark.parametrize(
    "target, response",
    [
        ("google.com", "200 OK"),
        ("HTTPS://WWW.GitHub.com/Stone-Zeng/OpenType-OS/", "200 OK"),
        ("www.WIKI.ORG/", "200 OK"),
        ("chat.deepseek.com", "200 OK"),
        ("youtu.be", "200 OK"),
        ("about:os", "200 OK"),
        ("<p>Hello</p>", "200 OK"),
        ("html:Test", "200 OK"),
        ("data:text/html,Test", "200 OK"),
        ("twitter.com", "301 Moved Permanently"),
        ("chat.openai.com", "302 Found"),
        ("openai.com", "302 Found"),
        ("http://google.com", "302 Found"),
        ("", "400 Bad Request"),
        ("https://", "400 Bad Request"),
        ("ftp://example.com", "400 Bad Request"),
        ("admin", "403 Forbidden"),
        ("github.com/admin", "403 Forbidden"),
        ("google.com.evil", "404 Not Found"),
        ("https://anyway.fm.evil", "404 Not Found"),
        ("thetype.com/typechat/ep-297/", "404 Not Found"),
        ("thetype.com/typechatx", "404 Not Found"),
        ("x.com/xiangdong_zeng/status/2136542240889774456", "404 Not Found"),
        ("x.com/xiangdong_zeng/status/2136542240889774455/extra", "404 Not Found"),
        ("http://google.com.evil", "404 Not Found"),
        ("https://www.github.com/stone-zeng/opentype-os/x", "404 Not Found"),
        ("notgoogle.com", "404 Not Found"),
        ("https://x.com/no:such", "404 Not Found"),
        ("about:unknown", "404 Not Found"),
        ("google.com/teapot", "418 I'm a teapot"),
        ("teapot", "418 I'm a teapot"),
    ],
)
def test_response(machine: Machine, target: str, response: str):
    command = f"$chrome {target};"
    assert screen(machine, command)[0][-2:] == ["> " + response, "$"]
    code = int(response[:3])
    role = {
        200: Color.SUCCESS,
        301: Color.FILENAME,
        302: Color.FILENAME,
        418: Color.NUMBER,
    }.get(code, Color.ERROR)
    layers = color_layers(machine[1])
    names = [name for name, *_ in shape(machine, command)]
    reply = [name for name in names if name.startswith("tty.ink.dout")]
    assert len(reply) == len(response)
    assert all(layers[name][0].colorID == role for name in reply)
    assert [name for name in names if name.startswith("web.status.")] == [f"web.status.{code}"]
    if code != 200:
        assert f"web.page.{code}" in names and f"web.tab.{code}" in names
    assert ("web.dino" in names) == (code == 404)


@pytest.mark.parametrize(
    "path, title",
    [
        ("google.com", "Google"),
        ("github.com", "GitHub"),
        ("github.com/stone-zeng/opentype-os", "GitHub"),
        ("wikipedia.org", "Wikipedia"),
        ("wiki.org", "Wikipedia"),
        ("example.com", "Example"),
        ("deepseek.com", "DeepSeek"),
        ("chat.deepseek.com", "DeepSeek"),
        ("youtube.com", "YouTube"),
        ("youtu.be", "YouTube"),
        ("x.com", "X"),
        ("x.com/xiangdong_zeng/status/2136542240889774455", "XPost"),
        ("chatgpt.com", "ChatGPT"),
        ("anyway.fm", "Anyway.FM"),
        ("thetype.com", "TheType"),
        ("thetype.com/typechat", "TheType"),
    ],
)
def test_sites(machine: Machine, path: str, title: str):
    for target in (path, f"HTTPS://WWW.{path.upper()}/"):
        command = f"$chrome {target};"
        assert screen(machine, command)[0][-2:] == ["> 200 OK", "$"]
        assert document(machine, command) == (target[:30], {})
        run = viewport(machine, command)
        check_tabs(run, title)
        assert ("web.chrome", 20_400, -6100, 0, 0) in run
        assert run[-2] == ("web.end", 20_400, 0, 12_800, 0)
        assert run[-1] == ("video.tail.32", 33_200, 0, 0, 0)
        names = [name for name, *_ in run]
        assert {"web.mode.https", "web.tab." + title, "web.page." + title.lower()} <= set(names)
        assert names.count("web.more") == int(len(target) > 30)

    redirect = viewport(machine, f"$chrome http://www.{path}/;")
    assert ("web.status.302", 20_400, -6100, 0, 0) in redirect
    assert ("web.location." + path.replace("/", "."), 20_400, -6100, 0, 0) in redirect
    assert not any(name.startswith("web.page." + title.lower()) for name, *_ in redirect)


@pytest.mark.parametrize(
    "site, colors",
    [
        ("google", ("4285F4", "EA4335", "FBBC05", "34A853")),
        ("github", ("24292E",)),
        ("wikipedia", ("000000",)),
        ("example", ("000000",)),
        ("deepseek", ("4D6BFE",)),
        ("x", ("000000",)),
        ("xpost", ("000000",)),
        ("chatgpt", ("000000",)),
        ("youtube", ("FF0033",)),
        ("anyway.fm", ("F60C3E",)),
    ],
)
def test_site_ink(machine: Machine, site: str, colors: tuple[str, ...]):
    mono, color, *_ = machine
    glyf, layers = mono["glyf"], color_layers(color)
    light, dark = color["CPAL"].palettes
    night = {"24292E": "FFFFFF", "000000": "FFFFFF", "4D6BFE": "6799FE"}
    # The movable favicon must travel with its title, never with the page.
    tab = "web.tab." + SITES[site].title.replace(" ", "")
    page = "web.page." + site
    for name in layers:
        if name == page or name.startswith(page + "."):
            assert glyf[name].yMax <= 5750
    parts = glyf[tab].getComponentNames(glyf)
    found = set()
    for ink in layers[tab]:
        glyph = glyf[ink.name]
        if ink.name not in parts or glyph.xMin > 2560:
            continue  # COLR underlay or title text
        assert all(2050 <= x <= 2560 and 5800 <= y <= 6350 for x, y in glyph.coordinates)
        rgb = light[ink.colorID].hex()[1:7]
        found.add(rgb)
        assert dark[ink.colorID].hex() == "#" + night.get(rgb, rgb) + "FF"
        assert ink.name not in layers
    assert found == set(colors)


@pytest.mark.parametrize(
    "site, opening, ink",
    [
        ("github", (1150, 3160), (1150, 2740)),  # Cat silhouette
        ("deepseek", (6521, 4070), (6429, 4070)),  # Eye
        ("chatgpt", (6400, 4520), (6760, 4520)),  # Inner hexagon
        ("youtube", (1480, 3285), (1000, 3285)),  # Play triangle
        ("thetype", (3440, 7300), (2650, 7900)),  # Reversed 字 in the black banner
    ],
)
def test_logo_cutouts(machine: Machine, site: str, opening: tuple[int, int], ink: tuple[int, int]):
    glyphs = machine[0].getGlyphSet()
    for (x, y), filled in ((opening, False), (ink, True)):
        pen = PointInsidePen(glyphs, (x, 6750 - y))
        glyphs["web.page." + site].draw(pen)
        assert pen.getResult() == filled


def test_globe_layers(machine: Machine):
    # Keep the shading behind the puzzle seams and off the monochrome face.
    color = machine[1]
    names = {n for n, *_ in viewport(machine, "$chrome wiki.org;") if n.startswith("web.page.")}
    layers = color_layers(color)
    (globe,) = (n for n in names if len(layers[n]) > 1)
    paper, highlight, shadow, seams = layers[globe]
    assert seams.name == globe
    assert names.isdisjoint({paper.name, highlight.name, shadow.name})
    for palette in color["CPAL"].palettes:
        assert [palette[layer.colorID].hex() for layer in layers[globe]] == [
            "#DDDFE2FF",
            "#F0F1F2FF",
            "#B4B8BEFF",
            "#85898EFF",
        ]


def test_x_timeline_and_post(machine: Machine):
    url = "https://x.com/xiangdong_zeng/status/2136542240889774455"
    session = f"$chrome x.com;chrome {url};chrome x.com;"
    assert screen(machine, session)[0].count("> 200 OK") == 3
    for n, target in enumerate(("x.com", url, "x.com"), 1):
        replay = instance(machine, HIST=n)
        assert document(replay, session) == (target[:30], {})
        run = viewport(replay, session)
        check_tabs(run, *("X", "XPost", "X")[:n])
        assert active_page(replay, session) == active_page(machine, f"$chrome {target};")
        names = {name for name, *_ in run}
        assert ("web.page.x" in names) == (target == "x.com")
        assert ("web.page.xpost" in names) == (target == url)
        assert ("web.more" in names) == (target == url)


def test_x_post_text():
    def body(page: str) -> list[str]:
        drawing = Mock(spec=Drawing)
        SITES[page].draw(drawing)
        labels = [call.args[0] for call in drawing.text.call_args_list]
        return labels[labels.index("Dec 25, 2026") + 1 : labels.index("OpenType OS")]

    intro = ["Introducing OpenType OS, a full-", "fledged OS in a single font."]
    assert body("x") == intro
    assert body("xpost") == [
        *intro,
        "CPU, RAM, filesystem, shell,",
        "brainfuck, qr-code, video player,",
        "games, font editor, and even an LLM:",
        "it’s just a font!",
    ]


def test_x_action_colors(machine: Machine):
    mono, color, *_ = machine
    layers = color_layers(color)
    for page in ("x", "xpost"):
        # Both the heart and its count are pink in either theme. The other
        # three actions occupy a separate, palette-sensitive layer.
        actions = {}
        for name, parts in layers.items():
            if not name.startswith(f"web.page.{page}."):
                continue
            glyph = mono["glyf"][name]
            if glyph.yMax < 6750 - 10800:
                colors = tuple(
                    palette[parts[0].colorID].hex() for palette in color["CPAL"].palettes
                )
                actions[colors] = glyph
        like = actions["#F91880FF", "#F91880FF"]
        other = actions["#536471FF", "#8B98A5FF"]
        assert 7300 < like.xMin < 7600  # Heart
        assert 8500 < like.xMax < 8900  # Three digits
        assert all(x < 7300 or x > 8900 for x, _ in other.coordinates)


def test_typechat_banner(machine: Machine):
    mono, color, *_ = machine
    root = "$chrome thetype.com;"
    url = "https://www.thetype.com/typechat/"
    session = root + f"chrome {url};"
    assert document(machine, session) == (url[:30], {})
    assert viewport(instance(machine, HIST=1), session) == viewport(machine, root)
    page = "web.page.thetype"
    layers = color_layers(color)
    for command in (root, session, "$chrome thetype.com/typechat/;"):
        run = viewport(machine, command)
        check_tabs(run, *(["TheType"] * (2 if command == session else 1)))
        names = {name for name, *_ in run}
        assert page in names and names.isdisjoint(layer.name for layer in layers[page])

    # Back the apertures in the banner with white lettering and yellow credits.
    # The colored paper and icon fills must not cover the monochrome artwork.
    glyf = mono["glyf"]
    light, dark = color["CPAL"].palettes
    for palette, paper, ink, time in (
        (light, "EDEAE4", "000000", "544F47"),
        (dark, "0E0E0D", "EDEAE4", "D3D0C9"),
    ):
        for x, y, expected in (
            (630, 4800, paper),
            (2305, 710, "FBE16A"),  # Stay off the rim's curve endpoints
            (1050, 3100, "F2D056"),
            (8547, 3114, ink),  # 简 on the selected language chip
            (9404, 10900, time),
            (3440, 7300, "FFFFFF"),
            (2650, 7900, "000000"),
            (6800, 6603, "FFFFFF"),  # Crossing strokes in 全
            (6800, 7428, "FFFFFF"),  # Crossing strokes in 字
            (6612, 8510, "F2D056"),  # E in Eric
            (9215, 8642, "F2D056"),  # 钱
        ):
            target = "web.tab.TheType" if y < 1050 else page
            for layer in reversed(layers[target]):
                pen = PointInsidePen(glyf, (x, 6750 - y))
                glyf[layer.name].draw(pen, glyf)
                if pen.getResult():
                    assert palette[layer.colorID].hex() == f"#{expected}FF", (x, y)
                    break
            else:
                pytest.fail(f"Missing TypeChat ink at {(x, y)}")


def test_anyway_cover(machine: Machine):
    mono, color, *_ = machine
    command = "$chrome https://anyway.fm;"
    names = [name for name, *_ in viewport(machine, command)]
    page = "web.page.anyway.fm"
    assert page in names
    white, red = color_layers(color)[page]
    assert white.name not in names and red.name == page
    for palette in color["CPAL"].palettes:
        assert palette[white.colorID].hex() == "#FFFFFFFF"

    # The top arrow and the record have real cutouts in the monochrome cover.
    glyf = mono["glyf"]
    for x, y, filled in ((340, 54, False), (340, 91, True), (239, 365, False), (275, 365, True)):
        pen = PointInsidePen(glyf, (650 + x * 8, 6750 - 2760 - y * 8))
        glyf[page].draw(pen, glyf)
        assert pen.getResult() == filled
    session = command + "chrome google.com;"
    check_tabs(viewport(machine, session), "Anyway.FM", "Google")
    assert active_page(machine, session) == active_page(machine, "$chrome google.com;")


@pytest.mark.parametrize(
    "target, code, destination",
    [
        ("twitter.com", 301, "x.com"),
        ("chat.openai.com", 302, "chatgpt.com"),
        ("https://OPENAI.COM/", 302, "chatgpt.com"),
    ],
)
def test_redirect_card(machine: Machine, target: str, code: int, destination: str):
    names = [name for name, *_ in viewport(machine, f"$chrome {target};")]
    assert {"web.mode.redirect", "web.redirect", f"web.page.{code}"} <= set(names)
    assert [n for n in names if n.startswith("web.location.")] == ["web.location." + destination]
    assert ("web.page.x" not in names) and ("web.page.chatgpt" not in names)


@pytest.mark.parametrize("page", ["blank", "help", "os"])
def test_system_pages(machine: Machine, page: str):
    command = f"$chrome about:{page};"
    assert document(machine, command) == ("about:" + page, {})
    names = [name for name, *_ in viewport(machine, command)]
    assert {"web.status.200", "web.mode.about", "web.tab.about." + page} <= set(names)
    if page == "blank":
        assert not any(name.startswith("web.page.") for name in names)
    else:
        assert "web.page." + page in names


def test_tab_history(machine: Machine):
    command = (
        "$chrome google.com;pwd;chrome github.com;chrome thetype.com/typechat/;"
        "chrome www.wikipedia.org;"
    )
    for n, titles in (
        (1, ("Google",)),
        (2, ("Google",)),
        (3, ("Google", "GitHub")),
        (4, ("Google", "GitHub", "TheType")),
        (5, ("GitHub", "TheType", "Wikipedia")),
    ):
        check_tabs(viewport(instance(machine, HIST=n), command), *titles)
    assert active_page(machine, command) == active_page(machine, "$chrome www.wikipedia.org;")
    # A draft only opens a preview at the end of the input.
    check_tabs(viewport(machine, "$chrome x.com;new A;chrome wiki.org;"), "X", "Wikipedia")
    # An unfinished command and a failed screen switch leave the strip alone.
    for suffix in ("chrome x.com", "qr;", "qc bad;"):
        assert viewport(machine, command + suffix) == viewport(machine, command)
    compact = shape(machine, command, {"calt": False})
    left = next(x for name, x, *_ in compact if name == "web.chrome")
    assert [(x - left, y) for g, x, y, *_ in compact if g.startswith("web.tab.")] == [
        (0, 0),
        (TAB_STEP, 0),
        (2 * TAB_STEP, 0),
    ]


def test_local_tabs(machine: Machine):
    command = "$write p <b>Hi</b>;chrome about:help;chrome <h1>Old</h1>;chrome file:///p;"
    check_tabs(viewport(machine, command), "about.help", "HTML", "Localfile")
    assert document(machine, command) == ("file://p", {(0, 0): ["b_72"], (0, 1): ["b_105"]})
    session = command + "chrome file://missing;chrome about:blank;"
    check_tabs(viewport(machine, session), "Localfile", "404", "about.blank")
    assert active_page(machine, session) == active_page(machine, "$chrome about:blank;")


def test_independent_responses(machine: Machine):
    text = "$chrome google.com;chrome http://github.com;chrome nope.xyz;"
    rows = [
        "$ chrome google.com",
        "> 200 OK",
        "$ chrome http://github.com",
        "> 302 Found",
        "$ chrome nope.xyz",
        "> 404 Not Found",
        "$",
    ]
    assert screen(machine, text)[0] == rows
    check_tabs(viewport(machine, text), "Google", "302", "404")
    assert active_page(machine, text) == active_page(machine, "$chrome nope.xyz;")
    for n, target in enumerate(("google.com", "http://github.com", "nope.xyz"), 1):
        replay = instance(machine, HIST=n, STEP=0)
        assert screen(replay, text)[0] == [*rows[: 2 * n], "$"]
        check_tabs(viewport(replay, text), *("Google", "302", "404")[:n])
        assert active_page(replay, text) == active_page(machine, f"$chrome {target};")


def document(machine: Machine, command: str) -> tuple[str, dict[tuple[int, int], list[str]]]:
    """Verify the actual mark placements on both fonts, including decorations."""
    address = ""
    data = {}
    cell = None
    run = shape(machine, command)
    assert sum(a for _, _, _, a, _ in run) == 33_200
    for name, x, y, advance, vertical in run:
        assert not name.startswith(
            (
                "transfer",
                "send_",
                "recv",
                "httpStatus",
                "web.tag.",
                "web.state.",
                "web.slot",
                "web.clip",
                "web.body",
            )
        )
        if name.startswith("web.address_"):
            assert (x, y, advance, vertical) == (22_930 + len(address) * 276, -1110, 0, 0)
            address += chr(int(name.split("_")[1]))
        elif name.startswith("web.cell."):
            cell = tuple(map(int, name.split(".")[2:]))
            assert cell not in data
            assert 0 <= cell[0] < 10 and 0 <= cell[1] < 32
            data[cell] = []
        elif cell and name.startswith("web.") and name != "web.end":
            r, col = cell
            assert (x, y, advance, vertical) == (20_800 + col * 375, -2350 - r * 950, 0, 0)
            data[cell].append(name.removeprefix("web."))
    assert len(address) <= 30
    return address, data


def test_blocks_and_controls(machine: Machine):
    address, cells = document(
        machine,
        '$chrome <h1>A</h1><h2>B</h2><p>C<br/>D</p><hr><li>E</li><div><input name="x"><button>Go</button></div>;',
    )
    assert address == "about:srcdoc"
    assert [cells[i, 0] for i in range(5)] == [
        ["h1_65"],
        ["h2_66"],
        ["text_67"],
        ["text_68"],
        ["rule"],
    ]
    assert cells[5, 1] == ["bullet"] and cells[5, 3] == ["text_69"]
    assert cells[6, 0] == ["input.left"] and cells[6, 7] == ["input.right"]
    assert cells[6, 8] == ["button.left"] and cells[6, 11] == ["button.right"]
    assert cells[6, 9] == ["button.mid", "b_71"]


@pytest.mark.parametrize("prefix", ["", "HTML:", "data:text/html,"])
def test_styles_and_attributes(machine: Machine, prefix: str):
    source = '<span>A</span><b>B</b><a href="x>y">C</a><code>D</code><mark>E</mark>'
    address, cells = document(machine, f"$chrome {prefix}{source};")
    assert address == "about:srcdoc"
    assert list(cells.values()) == [
        ["text_65"],
        ["b_66"],
        ["a_67"],
        ["code.left"],
        ["code.mid", "text_68"],
        ["code.right"],
        ["mark_69"],
    ]


def test_wrap_and_clip(machine: Machine):
    source = "<strong>" + "x" * 32 + "Y</strong>" + "<br>" * 8 + "Z<hr/>hidden"
    _, cells = document(machine, f"$chrome {source};")
    assert len(cells) == 34
    assert cells[0, 31] == ["b_120"] and cells[1, 0] == ["b_89"]
    assert cells[9, 0] == ["text_90"]


def test_entities_and_delimiters(machine: Machine):
    source = "<html><body><P>&lt;B&gt;&amp;&nbsp;X</p></body></html>"
    command = f"$chrome {source};pwd;"
    assert screen(machine, command)[0][-4:] == ["> 200 OK", "$ pwd", "> /", "$"]
    for n in (1, 2):
        address, cells = document(instance(machine, HIST=n, STEP=1), command)
        assert address == "about:srcdoc"
        assert list(cells.values()) == [[f"text_{ord(ch)}"] for ch in "<B>& X"]
    assert screen(instance(machine, HIST=0), command)[0] == ["$"]
    assert screen(machine, "$echo &amp;pwd;")[0] == ["$ echo &amp", "> &amp", "$ pwd", "> /", "$"]


def test_file_snapshot(machine: Machine):
    source = "$write p <h1>Hi</h1><p>A&amp;B</p>;chrome file:///p;write p other;"
    address, cells = document(machine, source)
    assert address == "file://p"
    assert list(cells.values()) == [["h1_72"], ["h1_105"], ["text_65"], ["text_38"], ["text_66"]]
    assert document(machine, "$write p;chrome file://p;") == ("file://p", {})
    assert document(machine, "$write p " + "x" * 31 + ";chrome file://p;")[1][0, 30] == ["text_120"]


def test_file_case_and_process(machine: Machine):
    command = "$write Alpha123 <h1>Hi</h1>;run sh;chrome FILE:///Alpha123;exit;rm Alpha123;"
    assert document(machine, command) == (
        "file://Alpha123",
        {(0, 0): ["h1_72"], (0, 1): ["h1_105"]},
    )
    assert screen(machine, command)[0][-5:] == ["> 200 OK", "$ exit", "$ rm Alpha123", "> OK", "$"]
    assert document(machine, "$write P x;chrome file://p;") == ("file://p", {})
    assert screen(machine, "$write P x;chrome file://p;")[0][-2] == "> 404 Not Found"


@pytest.mark.parametrize(
    "command, code",
    [("chrome file://missing", 404), ("mkdir d;chrome file:///d", 403)],
)
def test_file_error_replaces_page(machine: Machine, command: str, code: int):
    text = f"$chrome <h1>Old</h1>;{command};"
    names = {name for name, *_ in viewport(machine, text)}
    assert {"web.mode.file", f"web.page.{code}", f"web.status.{code}"} <= names
    assert not any(name.startswith(("web.cell.", "web.h1_")) for name in names)
    assert ("web.dino" in names) == (code == 404)


def test_full_html_request_and_overflow(machine: Machine):
    source = "html:" + "x" * 90 + "Z"
    assert len(source) == 96
    _, cells = document(machine, f"$chrome {source};")
    assert len(cells) == 91 and cells[2, 26] == ["text_90"]
    for suffix in ("x", "x" * 128, "x" * 4096):
        command = f"$chrome {source + suffix};pwd;"
        assert screen(machine, command)[0][-4:] == ["> 400 Bad Request", "$ pwd", "> /", "$"]
        assert document(machine, command) == (source[:30], {})
    # Repeated full requests should not exhaust HarfBuzz's operation budget.
    command = "$" + f"chrome {source};" * 16
    check_tabs(viewport(machine, command), "HTML", "HTML", "HTML")
    assert active_page(machine, command) == active_page(machine, f"$chrome {source};")


def test_attribute_quotes_and_explicit_breaks(machine: Machine):
    source = "<X class='>'>A</X><br><br/><A href=x>B</A><input value='>'/><hr/>C"
    _, cells = document(machine, f"$chrome {source};")
    assert cells[0, 0] == ["text_65"]
    assert (1, 0) not in cells
    assert cells[2, 0] == ["a_66"]
    assert cells[2, 1] == ["input.left"] and cells[2, 8] == ["input.right"]
    assert cells[3, 0] == ["rule"] and cells[4, 0] == ["text_67"]


def test_entity_at_end_of_command(machine: Machine):
    text = "$chrome html:&lt;&amp;&gt;"
    assert screen(machine, text)[0] == ["$ " + text[1:]]
    assert not any(name.startswith("web.") for name, *_ in shape(machine, text))
    assert document(machine, text + ";")[1] == {
        (0, 0): ["text_60"],
        (0, 1): ["text_38"],
        (0, 2): ["text_62"],
    }
    assert screen(machine, "$echo chrome html:&lt;pwd;")[0][-3:] == ["$ pwd", "> /", "$"]


def test_markup_colors_and_mono_outlines(machine: Machine):
    mono, color, *_ = machine
    layers = color_layers(color)
    assert [(layer.name, layer.colorID) for layer in layers["web.mark_65"]] == [
        ("web.highlight", PALETTE_START + 252),
        ("web.text_65", PALETTE_START),
    ]
    assert layers["web.text_65"][0].colorID == Color.TEXT
    assert layers["web.a_65"][0].colorID == Color.NUMBER
    assert layers["web.address_65"][0].colorID == Color.TEXT
    glyf = mono["glyf"]
    assert glyf["web.h1_65"].yMax > glyf["web.h2_65"].yMax > glyf["web.text_65"].yMax
    assert glyf["web.mark_65"].yMin < glyf["web.a_65"].yMin < glyf["web.text_65"].yMin
    for control in ("button", "code", "input"):
        for part in ("left", "mid", "right"):
            assert glyf[f"web.{control}.{part}"].numberOfContours >= 2


def test_browser_palette_layers(machine: Machine):
    # A color base used as its own layer can force the light palette in Firefox.
    text = "$chrome google.com;chrome http://github.com;chrome nope.xyz;"
    layers = color_layers(machine[1])
    run = shape(machine, text)
    assert not any(name.startswith("transfer") for name, *_ in run)
    names = {name for name, *_ in run if name in layers}
    names.update(n for n in layers if n.startswith("web."))
    for name in names:
        for layer in layers[name]:
            if layer.colorID < PALETTE_START:
                assert layer.name not in layers, name
                if name.startswith("web.tab."):
                    # Only the text or icon uses this ink, not the whole composite.
                    glyf = machine[0]["glyf"]
                    assert layer.name in glyf[name].getComponentNames(glyf)
                    continue
                gid = machine[0].getGlyphID(name)
                plain = machine[0].getGlyphID(layer.name)
                assert machine[3].get_glyph_extents(plain) == machine[2].get_glyph_extents(gid)


@pytest.mark.parametrize(
    "other",
    ["vga", "vga 12 12 3", "qr Hi", "qc h0", "play pixel", "game radar", "game bow", "new A;show"],
)
def test_shared_screen(machine: Machine, other: str):
    web = "chrome <h2>Live</h2><input>"
    assert viewport(machine, f"${other};{web};") == viewport(machine, f"${web};")
    session = f"$chrome x.com;{web};{other};"
    assert viewport(machine, session) == viewport(machine, f"${other};")
    assert viewport(machine, session + web + ";") == viewport(machine, f"${web};")


def test_reset_and_failed_switch(machine: Machine):
    text = "$chrome x.com;chrome <h2>Live</h2><input>;"
    assert viewport(machine, text + "cls;chrome x.com;") == viewport(machine, "$chrome x.com;")
    assert viewport(machine, text + "qr;qc bad;") == viewport(machine, text)
    assert viewport(machine, "$cls;" + text[1:]) == viewport(machine, text)
    assert screen(machine, text + "cls;")[0] == ["$"]
    for suffix in ("bye;", "cls;"):
        assert not any(
            n.startswith(("videoMargin", "web.", "tty.ink.dout"))
            for n, *_ in shape(machine, text + suffix)
        )
    for view in ("ss01", "ss02", "ss03", "ss04", "ss05"):
        run = shape(machine, text, {view: True})
        assert sum(item[3] for item in run) == 28_800
        assert not any(n.startswith(("web.", "videoMargin")) for n, *_ in run)


def test_compact_view(machine: Machine):
    run = shape(machine, "$chrome <h1>Hi</h1>;", {"calt": False})
    left = next(x for n, x, *_ in run if n == "web.chrome")
    assert ("web.chrome", left, 0, 0, 0) in run
    assert ("web.address_97", left + 2530, 4990, 0, 0) in run
    assert ("web.h1_72", left + 400, 3750, 0, 0) in run
    assert run[-2] == ("web.end", left, 0, 12_800, 0)
    assert run[-1] == ("video.tail", left + 12_800, 0, 0, 0)


def test_missing_page_motion(machine: Machine):
    command = "$chrome unknown.xyz;"
    default = viewport(machine, command)
    motion = {
        "web.dino": ("CURY", 0, 1820),
        "web.dino.1": ("CURY", 0, 1820),
        "web.dino.2": ("CURY", 0, 1820),
        "web.cactus": ("TIME", -9600, 0),
        "web.cloud": ("TIME", -2050, 0),
        "web.ground": ("TIME", -1830, 0),
    }
    assert motion.keys() <= {name for name, *_ in default}
    layers = color_layers(machine[1])
    gvar = machine[0]["gvar"].variations
    for name, (axis, *_) in motion.items():
        assert any(axis in v.axes for v in gvar[name])
    for name in (
        "radar.cursor0",
        "radar.signal0",
        "bow.trail90_220.1",
        "bow.trail240_10.2",
        "video.pixel.ui.mint",
        "video.vector.ui.mint",
        *motion,
    ):
        assert gvar[name]
        assert all(
            -1 <= start <= peak <= end <= 1
            for variation in gvar[name]
            for start, peak, end in variation.axes.values()
        )
    for y, time in ((0, 0), (128, 1000), (191.5, 500), (255, 0), (255, 1000)):
        varied = instance(machine, CURY=y, TIME=time)
        assert viewport(varied, command) == default
        for name, (axis, dx, dy) in motion.items():
            fraction = max(0, y - 128) / 127 if axis == "CURY" else time / 1000
            gid = machine[0].getGlyphID(name)
            rest = machine[2].get_glyph_extents(gid)
            box = varied[2].get_glyph_extents(gid)
            assert rest and box
            assert box.x_bearing == rest.x_bearing + dx * fraction
            assert box.y_bearing == rest.y_bearing + dy * fraction
            assert (box.width, box.height) == (rest.width, rest.height)
            assert 200 <= box.x_bearing < box.x_bearing + box.width <= 12_600
            assert 2150 <= 6750 - box.y_bearing < 6750 - box.y_bearing - box.height <= 11_850
            layer = machine[1].getGlyphID(layers[name][0].name)
            assert varied[3].get_glyph_extents(layer) == box
