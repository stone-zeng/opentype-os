"""Shape complete browser sessions through the two mainline faces."""

import pytest

from tests.support.fonts import Machine, instance
from tests.support.terminal import screen, shape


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
        ("ftp://example.com", "400 Bad Request"),
        ("admin", "403 Forbidden"),
        ("github.com/admin", "403 Forbidden"),
        ("google.com.evil", "404 Not Found"),
        ("notgoogle.com", "404 Not Found"),
        ("https://x.com/no:such", "404 Not Found"),
        ("about:unknown", "404 Not Found"),
        ("google.com/teapot", "418 I'm a teapot"),
        ("teapot", "418 I'm a teapot"),
    ],
)
def test_response(machine: Machine, target: str, response: str):
    assert screen(machine, f"$chrome {target};")[0][-2:] == ["> " + response, "$"]


def test_independent_responses(machine: Machine):
    text = "$chrome google.com;chrome http://github.com;chrome nope.xyz;"
    assert screen(machine, text)[0] == [
        "$ chrome google.com",
        "> 200 OK",
        "$ chrome http://github.com",
        "> 302 Found",
        "$ chrome nope.xyz",
        "> 404 Not Found",
        "$",
    ]


def document(machine: Machine, command: str) -> tuple[str, dict[tuple[int, int], list[str]]]:
    """Verify the actual mark placements on both fonts, including decorations."""
    address = ""
    data = {}
    cell = None
    run = shape(machine, command)
    assert sum(a for _, _, _, a, _ in run) == 42_800
    for name, x, y, advance, vertical in run:
        assert not name.startswith(("transfer", "web.tag.", "web.slot", "web.clip", "web.body"))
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
