"""Assemble the resident shell. All parsing and filesystem work runs on the guest CPU."""

from typing import Literal, NamedTuple

from src.machine import brainfuck
from src.machine.isa import BASE, BF_BANK, BRANCH, HIABC, ROM_BRANCHES, Image
from src.machine.shell import draw, files, glyphs

VECTORS = {branch: byte for byte, branch in ROM_BRANCHES.items()}

type OutputRole = Literal["success", "error", "number"]


class OutputTag(NamedTuple):
    role: OutputRole
    characters: str


class ShellImage(Image):
    """Shell bytecode with display metadata indexed by instruction offset."""

    def __init__(self) -> None:
        super().__init__()
        self.output_roles: dict[int, OutputTag] = {}
        self.compact_targets: dict[str, list[str]] = {op: [] for op in BRANCH}

    def branch(self, op: str, name: str) -> None:
        """Use one-byte vectors or index the targets of this opcode."""
        if (op, name) in VECTORS:
            self.emit(VECTORS[op, name])
            return
        targets = self.compact_targets[op]
        if name not in targets:
            if len(targets) == len(HIABC):
                raise ValueError(f"Too many compact {op} branch targets")
            targets.append(name)
        self.emit(op + HIABC[targets.index(name)])

    def link(self, origin: int = 0) -> str:
        for targets in self.compact_targets.values():
            for name in targets:
                self.labels[name]  # Reject unresolved vector targets.
        return super().link(origin)

    def emit_output(self, code: str, role: OutputRole, characters: str) -> None:
        """Record the final output instruction without changing the bytecode."""
        if not code.endswith("E"):
            raise ValueError("An annotated output must end with an E instruction")
        self.output_roles[len(self.code) + len(code) - 1] = OutputTag(role, characters)
        self.emit(code)

    def suffix(self, text: str, fallback: str = "error") -> None:
        """Consume a command suffix, optionally branching at its first byte."""
        if fallback != "error":
            self.emit("9=" + text[0])
            self.branch("|", fallback)
            text = text[1:]
        for c in text:
            self.emit("0" + c)
        self.emit("9")

    def coordinates(self, targets: str) -> None:
        """Parse decimal operands into GPU registers in sequence."""
        # The decimal parser clobbers T, so only the final operand can use \Y.
        for target in targets:
            self.branch("&", "draw_number")
            self.emit("\\" + target + ",")


def assemble() -> ShellImage:
    """Emit the resident routines in link order."""
    sh = ShellImage()
    command_loop(sh)
    files.directory(sh)
    files.names(sh)
    files.operations(sh)
    output(sh)
    arithmetic(sh)
    draw.play(sh)
    number_parser(sh)
    glyphs.help_text(sh)
    whitespace(sh)
    files.cd(sh)
    draw.video_and_characters(sh)
    axes_and_operands(sh)
    draw.shapes(sh)
    draw.games(sh)
    glyphs.glyph(sh)
    glyphs.typesetting(sh)
    glyphs.editor(sh)
    glyphs.edit(sh)
    glyphs.lookup(sh)
    draw.session(sh)
    files.launch(sh)
    first_byte(sh)
    files.browser(sh)
    return sh


def command_loop(sh: ShellImage) -> None:
    emit, label, jump = sh.emit, sh.mark, sh.branch
    commands = (
        "ls",
        "pwd",
        "cd",
        "cc",
        "mkdir",
        "write",
        "cat",
        "rm",
        "echo",
        "calc",
        "run",
        "exec",
        "help",
        "exit",
    )
    jump("J", "input")
    label("help")
    sh.puts("Files   ls;write f hi;cat f;")
    sh.puts("Math    calc 13 * 12;")
    jump("J", "help_video")

    # Read one whole line. NUL separates the filename and payload, so keep a
    # second NUL after short lines, including an argument-less "write name".
    label("input")
    emit("{")
    label("read")
    emit("I.")
    jump("J", "first_byte")
    label("read_more")
    emit("I.")
    label("read_check")
    emit("`")
    jump("T", "endline")
    emit("}")
    jump("|", "read_more")
    label("read_limit")
    emit("I.`")
    jump("T", "parse")
    jump("J", "drain")
    label("endline")
    emit("}.")
    label("parse")
    jump("J", "skip_leading")
    label("parse_dispatch")

    # Shared prefixes cost one comparison each. Every leaf checks its
    # delimiter, so "runaway" cannot accidentally invoke "run".
    actions = {
        "cat": "a",
        "cc": "c",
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
                if prefix == "calc":
                    jump("J", "calc")
                    return
                if prefix != "echo":
                    jump("&", "require_end")
                    emit("U")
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
        fallback = {
            "": "video",
            "l": "check_llm",
            "p": "check_pal",
            "m": "check_master",
            "w": "check_wall",
            "r": "check_row",
            "e": "check_edit",
            "c": "check_clear",
        }.get(prefix, "error")
        jump("|", fallback)
        for c in reversed(letters):
            label("prefix_" + prefix + c)
            emit("9")  # NEXT LOAD advances Y and reads the next command byte.
            dispatch(prefix + c)

    dispatch("")
    label("exit")
    emit("H")

    label("help_video")
    sh.puts("Video   vga;")
    jump("J", "help_glyph")

    # LS already tested the second letter. Route other L commands to LIGA.
    # Four command bytes leave at most 35 prompt bytes and a NUL in RAM.
    label("check_llm")
    emit("=l")
    jump("|", "check_liga")
    emit("0m0 ")
    jump("&", "next_operand")
    jump("T", "error")
    label("llm_request")
    emit(r"\M")
    jump("|", "error")
    jump("J", "echo_byte")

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


def output(sh: ShellImage) -> None:
    emit, label, jump = sh.emit, sh.mark, sh.branch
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
            sh.emit_output('"' + c + "E", "success" if tag == "ok" else "error", c)
        if tag != "error":
            jump("J", "newline")
    label("newline")
    emit("#")
    jump("J", "input")


def whitespace(sh: ShellImage) -> None:
    emit, label, jump = sh.emit, sh.mark, sh.branch
    label("skip_leading")
    emit("{")
    label("skip_leading_next")
    emit(",= ")
    jump("|", "skip_leading_done")
    emit("}")
    jump("J", "skip_leading_next")
    label("skip_leading_done")
    emit("Y`")
    jump("T", "input")
    jump("J", "parse_dispatch")

    label("require_end")
    emit(",= ")
    jump("|", "require_end_done")
    emit("}")
    jump("J", "require_end")
    label("require_end_done")
    emit("`")
    jump("|", "error")
    emit("~")


def first_byte(sh: ShellImage) -> None:
    emit, label, jump = sh.emit, sh.mark, sh.branch
    # Stream long device arguments directly from the FIFO. Check the rest
    # of "chrome" before consuming anything shared with cat, chr, cc, etc.
    label("first_byte")
    emit("= ")
    jump("T", "leading_space")
    emit("=c")
    jump("T", "chrome_probe")
    emit("=q")
    jump("|", "read_check")
    emit("I=c")
    jump("T", "quantum")
    emit("=r")
    jump("|", "bad_qr")
    emit("I= ")
    jump("|", "bad_qr")
    emit(r"\Q")
    label("stream_result")
    jump("|", "drain")
    emit("I")  # Consume the delimiter and start the command's output row.
    jump("J", "ok")
    label("bad_qr")
    emit("`")
    jump("T", "error")
    label("drain")
    emit("I`")
    jump("|", "drain")
    jump("J", "error")
    label("leading_space")
    emit("}")
    jump("|", "read")
    jump("J", "read_limit")
    label("quantum")
    emit(r"\g")
    jump("J", "stream_result")

    label("chrome_probe")
    emit(r"\t")
    jump("|", "read_check")
    emit("=f")
    jump("T", "chrome_file")
    label("chrome_request")
    emit(r"\z")
    # The transfer leaves the terminator for INPUT. Drain excess bytes
    # on a 400 response without losing the next command or T's status.
    label("chrome_end")
    emit("I`")
    jump("|", "chrome_end")
    label("chrome_status")
    emit("E")
    jump("J", "newline")


def image(sh: Image | None = None, bf: Image | None = None) -> dict[int, str]:
    code = (sh or assemble()).link()
    return {
        0: "sh".ljust(BASE, "\0") + code,
        BF_BANK: "bf".ljust(BASE, "\0") + (bf or brainfuck.assemble()).link(len(code) + 1),
    }


def arithmetic(sh: ShellImage) -> None:
    """Guest code only. The CPU sees bytes, flags, addresses and two words."""
    emit, label, jump = sh.emit, sh.mark, sh.branch

    def expect(c: str) -> None:
        emit("=" + c)
        jump("|", "error")

    # Evaluate a signed binary integer expression.
    label("calc")
    jump("&", "draw_number")
    emit("w,")
    expect(" ")
    emit("},")
    emit("=+")
    jump("T", "calc_operand")
    emit("=-")
    jump("T", "calc_operand")
    emit("=*")
    jump("T", "calc_operand")
    emit("=/")
    jump("|", "error")
    label("calc_operand")
    # The number parser uses T and B, so save the operator's RAM address
    # in S and reread it after validating the second operand.
    emit("Y},")
    jump("&", "draw_number")
    emit("W")
    jump("&", "require_end")
    emit("y,=+")
    jump("T", "do_add")
    emit("=-")
    jump("T", "do_sub")
    emit("=/")
    jump("T", "do_div")
    emit("v")
    jump("J", "multiply")

    # Divide unsigned magnitudes, then restore the sign. B counts negative
    # operands, so exactly one negative operand produces a negative quotient.
    label("do_div")
    emit("[R`")
    jump("T", "error")
    emit("M")
    jump("|", "divisor_positive")
    emit("NW]")
    label("divisor_positive")
    emit("vM")
    jump("|", "dividend_positive")
    emit("N]")
    label("dividend_positive")
    emit(r"\!WV=1R")
    jump("|", "decimal")
    emit("N")
    jump("J", "decimal")

    label("multiply")
    emit("*")
    jump("J", "decimal")
    label("do_add")
    emit("vu")
    jump("J", "decimal")
    label("do_sub")
    emit("vs")

    # Print signed 32-bit decimal. The magnitude of INT_MIN is handled
    # as unsigned, and zero goes through the loop once.
    label("decimal")
    emit("M")
    jump("|", "digits")
    sh.emit_output('NW"-E', "number", "-")
    emit("R")
    label("digits")
    emit("{")
    label("divide")
    emit("/WCr.}R`")
    jump("|", "divide")
    label("backwards")
    sh.emit_output("',E", "number", "0123456789")
    jump("|", "backwards")
    jump("J", "newline")


def number_parser(sh: ShellImage) -> None:
    """Emit the shared signed decimal parser."""
    emit, label, jump = sh.emit, sh.mark, sh.branch

    # Validate the delimiter before falling through to the decimal parser.
    label("draw_number")
    emit("= ")
    jump("|", "error")

    # Consume at least one digit after an optional sign. The caller checks
    # the byte at Y when this routine returns. B holds the sign bit.
    label("number")
    emit("[9=-")
    jump("|", "positive")
    emit("]9")
    jump("J", "digit")
    label("positive")
    emit("=+")
    jump("|", "digit")
    emit("9")
    label("digit")
    emit("rz")
    jump("|", "error")
    emit("W")
    label("next_digit")
    emit("9rz")
    jump("|", "finish_number")
    # P = P * 10 + digit, modulo 2**32.
    emit("tRxWCuW")
    jump("J", "next_digit")
    label("finish_number")
    emit("V=1R")
    jump("|", "number_return")
    emit("N")
    label("number_return")
    emit("~")


def axes_and_operands(sh: ShellImage) -> None:
    emit, label, jump = sh.emit, sh.mark, sh.branch
    suffix = sh.suffix

    # One named axis per session. Stage the definition before changing
    # live settings so bad arguments cannot disturb previously drawn text.
    label("check_axis")
    emit("=x")
    jump("|", "error")
    suffix("is")
    emit("= ")
    jump("|", "error")
    emit(r"\0")
    jump("|", "error")
    jump("&", "next_operand")
    jump("T", "axis_reset")
    emit(",")
    jump("&", "draw_number")
    emit(r"\9")
    jump("|", "error")
    emit("w")
    jump("&", "next_operand")
    jump("T", "axis_value")
    emit(r"v\1,")
    jump("&", "draw_number")
    emit(r"\9")
    jump("|", "error")
    emit(r"\2,")
    jump("&", "draw_number")
    emit(r"\9")
    jump("|", "error")
    emit("w")
    jump("&", "require_end")
    emit("[")
    jump("J", "axis_scale")
    label("axis_reset")
    emit(r"\5")
    jump("|", "error")
    emit(r"\8")
    jump("J", "ok")
    label("axis_value")
    emit(r"\5")
    jump("|", "error")
    emit("[]")

    # AUX holds the requested coordinate, B selects define or set.
    # Require a positive span D and an offset X in [0, D].
    label("axis_scale")
    emit(r"\3W\4sM")
    jump("T", "error")
    emit("`")
    jump("T", "error")
    emit("vsM")
    jump("T", "error")
    emit(r"w\4sWvs-M")
    jump("|", "error")
    # Round to the nearest of 17 levels. (32X + D) / (2D) takes
    # at most 17 subtractions, independent of the user's axis limits.
    emit("vDDDDDuwRDW_tv")
    label("axis_divide")
    emit("sM")
    jump("T", "axis_result")
    emit("l")
    jump("J", "axis_divide")
    label("axis_result")
    emit("V=0C")
    jump("T", "axis_define")
    emit(r"\7")
    jump("J", "ok")
    label("axis_define")
    emit(r"\6")
    jump("J", "ok")

    # Skip spaces and return Y one byte before the next operand or NUL.
    # Set the flag at end of input for axis, map and chr.
    label("next_operand")
    emit(",= ")
    jump("|", "operand_ready")
    label("operand_space")
    emit("9= ")
    jump("T", "operand_space")
    label("operand_ready")
    emit("'`~")
