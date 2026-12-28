"""Shape complete browser sessions through the two mainline faces."""

import pytest

from src.font.color import Color
from tests.support.fonts import Machine, color_layers, instance
from tests.support.framebuffer import PALETTE_START
from tests.support.terminal import screen, shape


def viewport(machine: Machine, command: str) -> list[tuple[str, int, int, int, int]]:
    """Include every glyph in the shared display slot, even invisible leftovers."""
    run = shape(machine, command)
    margin = ("videoMargin", 28_800, 0, 1200, 0)
    assert run.count(margin) == 1
    assert sum(item[3] for item in run) == 42_800
    return run[run.index(margin) + 1 :]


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
    rows = ["$ " + command[:46], "  " + command[46:92], "  " + command[92:]]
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
        ("chatgpt.com", "ChatGPT"),
    ],
)
def test_sites(machine: Machine, path: str, title: str):
    for target in (path, f"HTTPS://WWW.{path.upper()}/"):
        command = f"$chrome {target};"
        assert screen(machine, command)[0][-2:] == ["> 200 OK", "$"]
        assert document(machine, command) == (target[:30], {})
        run = viewport(machine, command)
        assert ("web.chrome", 30_000, -6100, 0, 0) in run
        assert run[-1] == ("web.end", 30_000, 0, 12_800, 0)
        names = [name for name, *_ in run]
        assert {"web.mode.https", "web.tab." + title, "web.page." + title.lower()} <= set(names)
        assert names.count("web.more") == int(len(target) > 30)

    redirect = viewport(machine, f"$chrome http://www.{path}/;")
    assert ("web.status.302", 30_000, -6100, 0, 0) in redirect
    assert ("web.location." + path.replace("/", "."), 30_000, -6100, 0, 0) in redirect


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
    assert viewport(machine, text) == viewport(machine, "$chrome nope.xyz;")
    for n, target in enumerate(("google.com", "http://github.com", "nope.xyz"), 1):
        replay = instance(machine, HIST=n, STEP=0)
        assert screen(replay, text)[0] == [*rows[: 2 * n], "$"]
        assert viewport(replay, text) == viewport(machine, f"$chrome {target};")


def document(machine: Machine, command: str) -> tuple[str, dict[tuple[int, int], list[str]]]:
    """Verify the actual mark placements on both fonts, including decorations."""
    address = ""
    data = {}
    cell = None
    run = shape(machine, command)
    assert sum(a for _, _, _, a, _ in run) == 42_800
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
            assert (x, y, advance, vertical) == (32_530 + len(address) * 276, -1110, 0, 0)
            address += chr(int(name.split("_")[1]))
        elif name.startswith("web.cell."):
            cell = tuple(map(int, name.split(".")[2:]))
            assert cell not in data
            assert 0 <= cell[0] < 10 and 0 <= cell[1] < 32
            data[cell] = []
        elif cell and name.startswith("web.") and name != "web.end":
            r, col = cell
            assert (x, y, advance, vertical) == (30_400 + col * 375, -2350 - r * 950, 0, 0)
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
    assert viewport(machine, command) == viewport(machine, f"$chrome {source};")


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
                gid = machine[0].getGlyphID(name)
                plain = machine[0].getGlyphID(layer.name)
                assert machine[3].get_glyph_extents(plain) == machine[2].get_glyph_extents(gid)


@pytest.mark.parametrize(
    "other",
    ["vga", "vga 12 12 3", "qr Hi", "qc h0", "play pixel", "game radar", "game bow", "new A"],
)
def test_shared_screen(machine: Machine, other: str):
    web = "chrome <h2>Live</h2><input>"
    assert viewport(machine, f"${other};{web};") == viewport(machine, f"${web};")
    assert viewport(machine, f"${web};{other};") == viewport(machine, f"${other};")


def test_reset_and_failed_switch(machine: Machine):
    text = "$chrome <h2>Live</h2><input>;"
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
    assert run[-1] == ("web.end", left, 0, 12_800, 0)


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
    for tt in machine[:2]:
        for name, (axis, *_) in motion.items():
            assert any(axis in v.axes for v in tt["gvar"].variations[name])
    for y, time in ((0, 0), (128, 1000), (191.5, 500), (255, 0), (255, 1000)):
        varied = instance(machine, CURY=y, TIME=time)
        assert viewport(varied, command) == default
        for name, (axis, dx, dy) in motion.items():
            fraction = max(0, y - 128) / 127 if axis == "CURY" else time / 1000
            gid = machine[0].getGlyphID(name)
            for font, changed in zip(machine[2:], varied[2:], strict=True):
                rest = font.get_glyph_extents(gid)
                box = changed.get_glyph_extents(gid)
                assert rest and box
                assert box.x_bearing == rest.x_bearing + dx * fraction
                assert box.y_bearing == rest.y_bearing + dy * fraction
                assert (box.width, box.height) == (rest.width, rest.height)
                assert 200 <= box.x_bearing < box.x_bearing + box.width <= 12_600
                assert 2150 <= 6750 - box.y_bearing < 6750 - box.y_bearing - box.height <= 11_850
            layer = machine[1].getGlyphID(layers[name][0].name)
            assert varied[3].get_glyph_extents(layer) == varied[2].get_glyph_extents(gid)
