"""Shape complete browser sessions through the two mainline faces."""

import pytest

from tests.support.fonts import Machine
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
