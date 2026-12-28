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
