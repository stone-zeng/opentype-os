"""Assemble the resident shell. All parsing and filesystem work runs on the guest CPU."""

from isa import BASE, Image


def assemble() -> Image:
    sh = Image()
    emit, label, jump = sh.emit, sh.mark, sh.branch

    # Skip an inline help string. Its first character is at file offset BASE+3.
    commands = (
        "ls",
        "pwd",
        "cd",
        "mkdir",
        "write",
        "cat",
        "rm",
        "echo",
        "run",
        "exec",
        "help",
        "exit",
    )
    jump("J", "input")
    emit(" ".join(commands) + "|")

    # Read one whole line. NUL separates the filename and payload, so keep a
    # second NUL after short lines, including an argument-less "write name".
    label("input")
    emit("{")
    label("read")
    emit("I.`")
    jump("T", "endline")
    emit("}")
    jump("|", "read")
    emit("I.`")
    jump("T", "parse")
    label("drain")
    emit("I`")
    jump("|", "drain")
    jump("J", "error")
    label("endline")
    emit("}.")
    label("parse")
    emit("{,`")
    jump("T", "input")

    # Shared prefixes cost one comparison each. Every leaf checks its
    # delimiter, so "runaway" cannot accidentally invoke "run".
    actions = {
        "cat": "a",
        "rm": "r",
        "mkdir": "m",
        "write": "w",
        "run": "p",
        "exec": "x",
        "cd": "d",
    }

    def dispatch(prefix: str) -> None:
        if prefix in commands:
            if prefix not in actions:
                if prefix != "echo":
                    emit("`")
                    jump("|", "error")
                jump("J", prefix)
                return
            if prefix == "cd":
                emit("`")
                jump("T", "root")
            emit("= ")
            jump("|", "error")
            emit('"' + actions[prefix] + "W")
            jump("J", "arg")
            return
        letters = sorted({cmd[len(prefix)] for cmd in commands if cmd.startswith(prefix)})
        for c in letters[:-1]:
            emit("=" + c)
            jump("T", "prefix_" + prefix + c)
        emit("=" + letters[-1])
        jump("|", "error")
        for c in reversed(letters):
            label("prefix_" + prefix + c)
            emit("},")
            dispatch(prefix + c)

    dispatch("")
    label("exit")
    emit("H")

    label("help")
    emit("GB)>>>")
    label("help_byte")
    emit("@=|")
    jump("T", "newline")
    emit("E>")
    jump("J", "help_byte")

    label("echo")
    emit("`")
    jump("T", "newline")
    emit("= ")
    jump("|", "error")
    label("echo_byte")
    emit("},`")
    jump("T", "newline")
    emit("E")
    jump("J", "echo_byte")

    # A single-level path is either root (0) or a bank ID encoded as 48+b.
    label("root")
    emit("_q")
    jump("J", "ok")
    label("pwd")
    emit('"/EQ`')
    jump("T", "newline")
    emit("B(")
    jump("J", "display")
    label("ls")
    emit("[")
    label("ls_next")
    emit("(@`")
    jump("T", "ls_skip")
    emit(")<<<<<<<Q%")
    jump("|", "ls_skip")
    emit("(")
    jump("&", "print")
    emit(")<<<<<<@=/")
    jump("|", "ls_space")
    emit("E")
    label("ls_space")
    emit('" E')
    label("ls_skip")
    emit("]")
    jump("|", "ls_next")
    jump("J", "newline")

    # R identifies the operation. The saved RAM cursor always points at the
    # start of NAME. The temporary byte initially counts filename characters.
    label("arg")
    emit("}YR=m")
    jump("|", "not_mkdir")
    emit("Q`")
    jump("|", "error")
    jump("J", "dots")
    label("not_mkdir")
    emit("R=d")
    jump("|", "name")
    emit(",=/")
    jump("T", "root_end")
    label("dots")
    emit(",=.")
    jump("|", "name")
    emit("},=.")
    jump("|", "name")
    label("root_end")
    emit("},`")
    jump("T", "special")
    emit("= ")
    jump("|", "name")
    jump("J", "error")
    label("special")
    emit("R=d")
    jump("T", "root")
    jump("J", "error")
    label("name")
    emit('y"0t')
    label("name_byte")
    emit(",`")
    jump("T", "name_end")
    emit("= ")
    jump("T", "split")
    emit("=/")
    jump("T", "error")
    emit("C=8")
    jump("T", "error")
    emit("+t}")
    jump("J", "name_byte")
    label("split")
    emit("_.")
    label("name_end")
    emit("C=0")
    jump("T", "error")
    emit("}R=w")
    jump("T", "check_write")
    emit(",`")
    jump("|", "error")
    jump("J", "lookup")

    # Validate before allocating a slot or truncating an existing file.
    label("check_write")
    emit(")")
    label("check_byte")
    emit(",`")
    jump("T", "lookup")
    emit("}>")
    jump("|", "check_byte")
    emit(",`")
    jump("|", "error")

    # Scan each slot once, remembering the first vacant one in temp. Match
    # the parent and every byte of the filename including its terminator.
    label("lookup")
    emit("_t[")
    label("slot")
    emit("(@`")
    jump("T", "vacant")
    emit(")<<<<<<<R=d")
    jump("T", "root_parent")
    emit("Q")
    jump("J", "parent")
    label("root_parent")
    emit("_")
    label("parent")
    emit("%")
    jump("|", "next")
    emit("(y")
    label("compare")
    emit(",%")
    jump("|", "next")
    emit("`")
    jump("T", "found")
    emit(">}")
    jump("J", "compare")
    label("vacant")
    emit("C`")
    jump("|", "next")
    emit("Vt")
    label("next")
    emit("]")
    jump("|", "slot")

    emit("R=m")
    jump("T", "create")
    emit("=w")
    jump("|", "missing")
    label("create")
    emit("C`")
    jump("T", "full")
    emit("B(y")
    label("copy_name")
    emit(",$`")
    jump("T", "header")
    emit(">}")
    jump("J", "copy_name")
    label("header")
    emit(")<<<<<<<Q$>R=m")
    jump("T", "make_dir")
    emit("_$")
    jump("J", "write")
    label("make_dir")
    emit('"/$')
    jump("J", "ok")

    # Both lookup and allocation leave Y on the name terminator.
    label("found")
    emit(")<<<<<<@=/")
    jump("T", "directory")
    emit("R=a")
    jump("T", "cat")
    emit("=p")
    jump("T", "run")
    emit("=x")
    jump("T", "exec")
    emit("=w")
    jump("T", "replace")
    emit("=r")
    jump("|", "error")
    emit("K")
    jump("T", "busy")
    label("unlink")
    emit("(_$")
    jump("J", "ok")
    label("replace")
    emit("K")
    jump("T", "busy")
    label("write")
    emit(")}")
    label("copy_data")
    emit(",$`")
    jump("T", "ok")
    emit(">}")
    jump("J", "copy_data")

    label("directory")
    emit("R=d")
    jump("|", "error")
    emit("Vq")
    jump("J", "ok")
    label("run")
    emit("P")
    # Successful launch is silent so the child has the terminal for output.
    jump("T", "input")
    jump("J", "busy")
    label("exec")
    emit("_X")
    label("cat")
    emit(")")
    label("display")
    jump("&", "print")
    jump("J", "newline")
    label("print")
    emit("@`")
    jump("T", "return")
    emit("E>")
    jump("J", "print")
    label("return")
    emit("~")

    for tag, text in [
        ("ok", "OK"),
        ("busy", "BUSY"),
        ("full", "FULL"),
        ("missing", "NOT FOUND"),
        ("error", "ERR"),
    ]:
        label(tag)
        for c in text:
            emit('"' + c + "E")
        if tag != "error":
            jump("J", "newline")
    label("newline")
    emit("#")
    jump("J", "input")
    return sh


def image(sh: Image | None = None) -> dict[int, str]:
    return {0: "sh".ljust(BASE, "\0") + (sh or assemble()).link()}
