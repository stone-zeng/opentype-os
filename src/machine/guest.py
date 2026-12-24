"""Assemble the resident shell. All parsing and filesystem work runs on the guest CPU."""

from typing import Literal, NamedTuple

from . import brainfuck
from .isa import BASE, BF_BANK, ROM_BRANCHES, Image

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

    def branch(self, op: str, name: str) -> None:
        if self.compact_start is not None and (op, name) in VECTORS:
            self.emit(VECTORS[op, name])
        else:
            super().branch(op, name)

    def emit_output(self, code: str, role: OutputRole, characters: str) -> None:
        """Record the final output instruction without changing the bytecode."""
        if not code.endswith("E"):
            raise ValueError("An annotated output must end with an E instruction")
        self.output_roles[len(self.code) + len(code) - 1] = OutputTag(role, characters)
        self.emit(code)


def assemble() -> ShellImage:
    sh = ShellImage()
    emit, label, jump = sh.emit, sh.mark, sh.branch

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
    # Use the three existing help blocks so programs that patch the shell
    # still find its input loop and arithmetic instructions at the same PCs.
    label("help")
    sh.puts("Files   ls;write f hi;cat f;")
    sh.puts("Math    mul 13 12;")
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
    emit("DDD")  # Unreachable padding keeps existing instruction offsets.
    label("parse_dispatch")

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
        # Preserve the original ROM addresses while extending dispatch.
        fallback = {
            "": "video",
            "l": "check_liga",
            "p": "check_pal",
            "m": "check_mul",
            "w": "check_wall",
            "r": "check_row",
            "e": "check_edit",
            "c": "check_clear",
        }.get(prefix, "error")
        jump("|", fallback)
        for c in reversed(letters):
            label("prefix_" + prefix + c)
            emit("},")
            dispatch(prefix + c)

    dispatch("")
    label("exit")
    emit("H")

    label("help_video")
    sh.puts("Video   vga;")
    jump("J", "help_glyph")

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
    # Start with the resident shell; g skips holes in the writable directory.
    label("ls_next")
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
    emit("g")
    jump("T", "ls_next")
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
    jump("J", "cd_skip_spaces")
    emit("DDD")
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
    jump("&", "require_end")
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
    emit("=b")
    jump("|", "check_args")
    jump("J", "lookup")

    # Validate before allocating a slot or truncating an existing file.
    label("check_write")
    emit(")")
    label("check_byte")
    emit(",`")
    jump("T", "write_length")
    emit("}>")
    jump("|", "check_byte")
    emit(",`")
    jump("|", "error")
    label("write_length")
    emit("j")  # Save X - BASE before lookup reuses the disk cursor.

    # Compare the ROM file first. The directory probe f skips to the next
    # writable name with the same first byte. Verify the suffix and parent.
    label("lookup")
    emit("[y,(%")
    jump("T", "slot")
    label("next")
    emit("y,f")
    jump("|", "absent")
    label("slot")
    emit("(")
    label("compare")
    emit(">},%")
    jump("|", "next")
    emit("`")
    jump("|", "compare")
    emit(")<<<<<<<R=d")
    jump("T", "root_parent")
    emit("Q")
    jump("J", "parent")
    label("root_parent")
    emit("_")
    label("parent")
    emit("%")
    jump("T", "found")
    jump("J", "next")

    label("absent")
    emit("R=m")
    jump("T", "create")
    emit("=w")
    jump("|", "missing")
    label("create")
    # Find an empty name and reserve the body before publishing a header.
    emit("[_f")
    jump("|", "full")
    emit("R=m")
    jump("T", "create_name")
    emit("a")
    jump("|", "full")
    label("create_name")
    emit("(y")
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
    emit(">@=/")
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
    jump("|", "bf_source")
    emit("K")
    jump("T", "busy")
    label("unlink")
    emit(")ja")
    jump("|", "full")
    emit("(_$")
    jump("J", "ok")
    emit("DD")  # Keep the copy loop, output and arithmetic patch sites stable.
    label("replace")
    jump("J", "check_replace")
    label("write")
    jump("J", "write_file")
    # EOF is implicit in the allocation, so only write payload bytes.
    label("copy_data")
    emit(",`")
    jump("T", "ok")
    emit("$>}")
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
            sh.emit_output('"' + c + "E", "success" if tag == "ok" else "error", c)
        if tag != "error":
            jump("J", "newline")
    label("newline")
    emit("#")
    jump("J", "input")
    arithmetic(sh)

    # Keep the resident program's existing addresses by placing whitespace
    # helpers after the original instructions.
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

    # Empty cd arguments select root. Keep the name cursor on the first
    # non-space character when a path follows.
    label("cd_skip_spaces")
    emit(",= ")
    jump("|", "cd_skip_done")
    emit("}")
    jump("J", "cd_skip_spaces")
    label("cd_skip_done")
    emit("Y`")
    jump("T", "root")
    emit("=/")
    jump("T", "root_end")
    jump("J", "dots")
    graphics(sh)
    label("check_args")
    jump("&", "require_end")
    jump("J", "lookup")

    # The blit/bye dispatch has already consumed 'b'.
    label("check_bf")
    emit("=f")
    jump("|", "error")
    emit("0 ")
    emit('"bW')
    jump("J", "arg")

    # The source is an ordinary writable file. Pass its encoded bank in
    # ACC and the input cursor in S, then EXEC the interpreter in place.
    label("bf_source")
    emit("=b")
    jump("|", "error")
    emit("V=0")
    jump("T", "error")
    emit("=" + chr(48 + BF_BANK))
    jump("T", "error")
    emit('t}Y"(rW')  # '(' XOR 48 = 24, the first tape byte.
    emit("dsM")
    jump("|", "error")
    label("bf_arg")
    emit(",`")
    jump("T", "bf_exec")
    emit("}dr=(")
    jump("T", "error")
    jump("J", "bf_arg")
    label("bf_exec")
    emit('"' + chr(48 + BF_BANK) + "BCX")

    # A QR payload can exceed process RAM. Recognize its command before
    # buffering the rest and let the display read directly from the FIFO.
    label("first_byte")
    emit("= ")
    jump("T", "leading_space")
    emit("=q")
    jump("|", "read_check")
    for char in "r ":
        emit("I=" + char)
        jump("|", "bad_qr")
    emit(r"\Q")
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

    return sh


def graphics(sh: ShellImage) -> None:
    """Parse display commands and issue the corresponding GPU instructions."""
    emit, label, jump = sh.emit, sh.mark, sh.branch

    label("video")
    emit("=v")
    jump("|", "draw")
    for c in "ga":
        emit("0" + c)
    emit("9`")
    jump("|", "video_xy")
    emit(r"\G")
    jump("J", "ok")
    label("video_xy")
    for target in (r"\X", "w"):
        emit("= ")
        jump("|", "error")
        jump("&", "number")
        emit(target + ",")
    emit("`")
    jump("|", "video_color")
    emit(r"v\Y\R")
    jump("J", "decimal")
    label("video_color")
    emit("= ")
    jump("|", "error")
    jump("&", "number")
    emit("W")
    jump("&", "require_end")
    emit(r"v\YR\P")
    jump("J", "ok")

    label("draw")
    emit("=o")
    jump("T", "check_ord")
    for name in ("fill", "blit", "dma"):
        emit("=" + name[0])
        jump("T", name)
    jump("J", "type_cmd")

    def suffix(text: str, fallback: str = "error") -> None:
        # EXPECT advances to the next byte and rejects a mismatch. At a
        # shared prefix the first mismatch selects a different command.
        if fallback != "error":
            emit("9=" + text[0])
            jump("|", fallback)
            text = text[1:]
        for c in text:
            emit("0" + c)
        emit("9")

    def coordinates(targets: str) -> None:
        # The decimal parser clobbers T, so only the final operand can use \Y.
        for target in targets:
            jump("&", "draw_number")
            emit("\\" + target + ",")

    label("check_ord")
    suffix("rd ")
    emit("`")
    jump("T", "error")
    label("ord_emit")
    emit(r"\O")
    emit("9`")
    jump("T", "newline")
    emit('" E,')
    jump("J", "ord_emit")

    # Validate every scalar before emitting any. Rewind to the saved
    # cursor for the second pass so a late error leaves no partial output.
    label("check_chr")
    suffix("r ")
    jump("&", "next_operand")
    jump("T", "error")
    emit("Y")
    label("chr_validate")
    emit(r"}\V")
    jump("|", "error")
    jump("&", "next_operand")
    jump("|", "chr_validate")
    emit("y")
    label("chr_next")
    # Preserve the scalar while looking for its canonical name on disk.
    emit(r"}\VW")
    jump("&", "find_map")
    jump("|", "chr_default")
    # Only a regular file with exactly one payload byte is a mapping.
    # Compare against zero before fetching the name of the target glyph.
    emit(">_%")
    jump("|", "chr_default")
    emit(")%")
    jump("T", "chr_default")
    emit(">%")
    jump("|", "chr_default")
    emit("<@")
    jump("&", "find_glyph")
    jump("|", "chr_missing")
    emit(r"\T")
    jump("T", "chr_output_done")
    label("chr_missing")
    emit(r"\N")
    jump("J", "chr_output_done")
    label("chr_default")
    emit(r"R\I")
    label("chr_output_done")
    jump("&", "next_operand")
    jump("|", "chr_next")
    jump("J", "newline")

    # Tail-call the decimal parser to keep the caller's return address.
    label("draw_number")
    emit("= ")
    jump("|", "error")
    jump("J", "number")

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

    # Dispatch reached the second letter after the common initial m.
    label("check_master")
    emit("=a")
    jump("|", "error")
    suffix("ster", "check_map")
    jump("&", "draw_number")
    emit(r"\9")
    jump("|", "error")
    emit("W")
    jump("&", "require_end")
    emit(r"R\m")
    jump("|", "error")
    jump("J", "draft_changed")

    label("check_map")
    emit("=p")
    jump("|", "error")
    emit("9= ")
    jump("|", "error")
    jump("&", "next_operand")
    jump("T", "error")
    emit(r"}\V")
    jump("|", "error")
    emit("W")
    jump("&", "next_operand")
    jump("T", "error")
    emit(",")
    jump("&", "one_char")
    # NAME NUL TARGET NUL starts at RAM[0] for the existing VFS writer.
    emit(r"t\K")
    emit("}C.}_.)>j''")
    jump("&", "find_map")
    emit('"wW')
    jump("T", "found")
    jump("J", "absent")

    # Dispatch has consumed the common prefix of pwd, pal and play.
    label("check_pal")
    emit("=a")
    jump("|", "check_play")
    suffix("l")
    coordinates("ABC")
    jump("&", "require_end")
    emit(r"\a")
    jump("|", "error")
    jump("J", "draft_changed")

    label("fill")
    suffix("ill", "check_flip")
    coordinates("XABC")
    jump("&", "draw_number")
    emit("W")
    jump("&", "require_end")
    emit(r"R\F")
    jump("J", "ok")

    label("blit")
    suffix("lit", "check_bye")
    coordinates("XABCDY")
    jump("&", "require_end")
    emit(r"\L")
    jump("J", "ok")

    label("dma")
    suffix("ma", "check_dump")
    coordinates("XA")
    jump("&", "bitmap")
    emit(r"y\M")
    jump("J", "ok")

    # The main dispatch checked 'w' while matching 'write'.
    label("check_wall")
    emit("=a")
    jump("|", "error")
    suffix("ll")
    jump("&", "bitmap")
    emit(r"y\W")
    jump("J", "ok")

    # Save the first digit's RAM address. Stop at the first NUL, even if
    # a previous command left more digits in RAM. The GPU decodes the hex.
    label("bitmap")
    emit("= ")
    jump("|", "error")
    emit('}Y"0t')
    label("bitmap_digit")
    emit(",`")
    jump("T", "error")
    emit("= ")
    jump("T", "error")
    emit("}C+t=@")  # '@' is '0' + 16.
    jump("|", "bitmap_digit")
    jump("J", "require_end")

    # Game and glyph commands share the initial 'g'.
    label("type_cmd")
    emit("=t")
    jump("T", "type")
    emit("=g")
    jump("|", "check_new")
    suffix("ame", "check_glyph")
    label("game_seed")
    emit("`")
    jump("T", "game_default")
    emit("= ")
    jump("|", "error")
    jump("&", "next_operand")
    jump("T", "game_default")
    for sign in "+-":
        emit("=" + sign)
        jump("T", "error")
    jump("&", "number")
    emit("W")
    jump("&", "require_end")
    # Mix the seed: seed * (10 * seed + 3), modulo 2**32.
    emit("Rx+++*")
    jump("J", "game_start")
    label("game_default")
    emit("_")
    label("game_start")
    # S still points to the first non-space command byte. Restore the
    # mixed seed after comparing it, as in the arithmetic dispatch.
    emit("Wy,=bR")
    jump("T", "bow_start")
    emit(r"\b")
    jump("J", "ok")
    label("bow_start")
    # Spread even small seeds over both bytes used by the archery display.
    # The odd multiplier preserves the permutation modulo 2**16.
    emit('W"O*')  # ASCII O = 79.
    emit(r"\q")
    jump("J", "ok")
    label("check_glyph")
    # Font files are regular files named by a single character. Validate
    # the entire payload before handing the name and data to write.
    emit("=l")
    jump("|", "error")
    suffix("yph")
    emit("= ")
    jump("|", "error")
    emit("}Y,`")
    jump("T", "error")
    for invalid in " /":
        emit("=" + invalid)
        jump("T", "error")
    emit("0 ")
    emit(r"}\H")
    jump("|", "error")
    emit('y}_."wWk')  # Split the validated name and request a 16-byte body.
    jump("J", "lookup")

    # Resolve a substitution once, then look up the resulting character
    # as a saved glyph. Escapes bypass both steps.
    label("type")
    suffix("ype")
    emit("= ")
    jump("|", "error")
    label("type_next")
    emit("9`")
    jump("T", "newline")
    emit("=\\")
    jump("T", "type_escape")
    jump("&", "find_rule")
    jump("&", "find_glyph")
    jump("|", "type_plain")
    emit(r"\T")
    jump("T", "type_next")
    emit("C")
    label("type_plain")
    emit("E")
    jump("J", "type_next")

    label("type_escape")
    emit("9`")
    jump("|", "type_plain")
    emit('"\\E')
    jump("J", "newline")

    # S holds the input start. R and T remember the furthest matching
    # cursor and target. A one-letter name after @ is a stylistic alternate.
    label("find_rule")
    emit('Y["@f')
    jump("|", "rule_none")
    emit("_t")
    label("rule_probe")
    emit("(>y,")
    label("rule_compare")
    emit("%")
    jump("|", "rule_next")
    emit("=\\")
    jump("T", "rule_next")
    emit("}>_%,")
    jump("|", "rule_compare")
    label("rule_matched")
    # Check the parent bank, file type and exact one-byte payload before
    # letting a longer alias displace an earlier match.
    emit("^09Q%")
    jump("|", "rule_next")
    emit(">_%")
    jump("|", "rule_next")
    emit(")%")
    jump("T", "rule_next")
    emit(">%")
    jump("|", "rule_next")
    emit("C`")
    jump("T", "rule_better")
    emit("dsM")
    jump("T", "rule_next")
    emit("`")
    jump("T", "rule_next")
    # Save the cursor only when there are more candidates to check.
    label("rule_better")
    emit(")@= ")
    jump("T", "rule_next")
    emit('t"@f')
    jump("|", "rule_emit")
    emit("dW")
    jump("J", "rule_probe")
    label("rule_next")
    emit('"@f')
    jump("T", "rule_probe")
    emit("C`")
    jump("T", "rule_none")
    emit("R2")  # Restore Y to the byte after the winning sequence.
    label("rule_emit")
    emit("'C~")
    label("rule_none")
    emit("y,~")

    # Store each substitution as a one-byte @SOURCE file. R is zero for
    # salt and nonzero for liga. Validate both arguments before writing.
    label("check_salt")
    emit("=l")
    jump("|", "error")
    suffix("t")
    emit("_W,")
    jump("J", "rule_begin")

    label("check_liga")
    emit("=i")
    jump("|", "error")
    suffix("ga")
    emit('"1W,')
    label("rule_begin")
    emit("= ")
    jump("|", "error")
    emit('"@.Y"0t9')
    label("rule_source")
    emit("= ")
    jump("T", "rule_target")
    emit("`")
    jump("T", "error")
    for invalid in "/\\":
        emit("=" + invalid)
        jump("T", "error")
    emit("C=7")
    jump("T", "error")
    emit("+t9")
    jump("J", "rule_source")
    label("rule_target")
    emit("C=0")
    jump("T", "error")
    emit("=1")
    jump("T", "rule_single")
    emit("R`")
    jump("T", "error")
    jump("J", "rule_target_valid")
    label("rule_single")
    emit("R`")
    jump("|", "error")
    label("rule_target_valid")
    emit("_.9`")
    jump("T", "error")
    emit("= ")
    jump("T", "error")
    emit("}")
    jump("&", "require_end")
    label("rule_end")
    emit("',= ")
    jump("T", "rule_end")
    emit('}_.)>j"wW')
    jump("J", "lookup")

    # 's' was consumed while matching 'sub'. Keep the byte that selects
    # show, edit or dump in R while looking up the named glyph.
    label("check_show")
    emit("=a")
    jump("T", "save")
    emit("=e")
    jump("T", "set")
    emit("=h")
    jump("|", "error")
    suffix("ow", "check_shift")
    emit('"sW,')
    jump("J", "view")

    label("check_dump")
    emit("=u")
    jump("|", "error")
    suffix("mp")
    emit('"dW,')
    label("view")
    emit("`")
    jump("|", "view_file")
    emit(r"\p")
    jump("|", "error")
    emit(r"\w{}}R=s")
    jump("T", "preview")
    label("dump")
    # The loop ends at 64 after 16 monochrome or 29 colored bytes.
    emit(",=!")
    jump("|", "dump_mono")
    emit('"#t')
    jump("J", "dump_byte")
    label("dump_mono")
    emit('"0t')
    label("dump_byte")
    emit(",E}C+t=@")
    jump("|", "dump_byte")
    jump("J", "newline")

    label("check_edit")
    emit("=d")
    jump("|", "error")
    suffix("it")
    emit('"eW,')
    label("view_file")
    jump("&", "one_char")
    emit("w")
    jump("&", "find_glyph")
    jump("|", "missing")
    emit(r"\S")
    jump("|", "error")
    emit("{R=d")
    jump("T", "dump")
    emit("=e")
    jump("T", "edit_load")
    label("preview")
    emit(r"\W")
    jump("J", "ok")
    label("edit_load")
    emit(r"v\e")
    jump("J", "draft_changed")

    # One writable filename character. Keep its address in S and value in A.
    label("one_char")
    emit("= ")
    jump("|", "error")
    emit("}Y,`")
    jump("T", "error")
    for invalid in " /":
        emit("=" + invalid)
        jump("T", "error")
    label("one_char_end")
    emit("9= ")
    jump("T", "one_char_end")
    emit("`")
    jump("|", "error")
    emit("y,~")

    label("check_new")
    emit("=n")
    jump("|", "math_cmd")
    suffix("ew")
    jump("&", "one_char")
    emit(r"\n")
    jump("J", "draft_changed")

    label("save")
    suffix("ve", "check_salt")
    emit(r"\p")
    jump("|", "error")
    emit(",`")
    jump("T", "save_current")
    jump("&", "one_char")
    jump("J", "save_named")
    label("save_current")
    emit(r"\p")
    label("save_named")
    # Construct NAME NUL BITMAP NUL and reuse write's normal VFS checks.
    emit(r"{Y.}_.\w")
    emit('"wW')
    jump("J", "lookup")

    label("check_row")
    emit("=o")
    jump("|", "error")
    suffix("w")
    emit(r"\p")
    jump("|", "error")
    emit(",= ")
    jump("|", "error")
    emit(r"9r\i")
    jump("|", "error")
    emit("t9= ")
    jump("|", "error")
    emit(r"}C\o")
    jump("|", "error")
    jump("J", "draft_changed")

    label("check_flip")
    emit("=l")
    jump("|", "error")
    suffix("ip")
    emit(r"\p")
    jump("|", "error")
    emit(",")
    jump("&", "one_char")
    emit("=x")
    jump("T", "mirror_x")
    emit("=y")
    jump("|", "error")
    emit(r"\y")
    jump("J", "draft_changed")
    label("mirror_x")
    emit(r"\x")
    jump("J", "draft_changed")

    # Parse both coordinates before making any changes to the draft.
    label("check_clear")
    emit("=h")
    jump("T", "check_chr")
    emit("=l")
    jump("|", "error")
    suffix("ear", "check_cls")
    jump("J", "point")
    label("set")
    suffix("t")
    label("point")
    emit(r"\p")
    jump("|", "error")
    emit(",")
    for save in ("w,", "W"):
        jump("&", "draw_number")
        emit(r"\i")
        jump("|", "error")
        emit(save)
    jump("&", "require_end")
    emit("vty,=s")
    jump("T", "point_set")
    emit(r"R\c")
    jump("J", "draft_changed")
    label("point_set")
    emit(r"R\s")
    jump("J", "draft_changed")

    label("check_shift")
    emit("=i")
    jump("|", "error")
    suffix("ft")
    emit(r"\p")
    jump("|", "error")
    emit(",")
    for save in ("w,", "W"):
        jump("&", "draw_number")
        emit(r"\j")
        jump("|", "error")
        emit(save)
    jump("&", "require_end")
    emit("v")
    for axis, positive, negative, done in (
        ("x", "r", "l", "shift_y"),
        ("y", "d", "u", "draft_changed"),
    ):
        label("shift_" + axis)
        if axis == "y":
            emit("R")
        emit("`")
        jump("T", done)
        emit("M")
        jump("T", "shift_" + negative)
        label("shift_" + positive)
        emit("\\" + positive + "-`")
        jump("|", "shift_" + positive)
        jump("J", done)
        label("shift_" + negative)
        emit("\\" + negative + "+`")
        jump("|", "shift_" + negative)
        jump("J", done)

    # A final edit gets a live preview. Avoid redrawing after every row
    # when more commands are queued, including save or inline typesetting.
    label("draft_changed")
    emit(r"\?")
    jump("T", "ok")
    emit(r"\w{}}\Z")
    jump("J", "ok")

    # Probe canonical mapping names without disturbing the RAM input or the
    # private scalar. A match leaves X on the parent byte for `found`.
    label("find_map")
    emit("[")
    label("map_probe")
    emit('"Uf')
    jump("|", "return")
    emit(r"\k")
    jump("|", "map_probe")
    emit("^09Q%")
    jump("|", "map_probe")
    emit("~")

    # Probe by first byte without splitting the string. Only single-byte
    # filenames in this directory can replace an ordinary terminal glyph.
    # Preserve the resolved character in T for retries and plain-text output.
    label("find_glyph")
    emit("[t")
    label("glyph_next")
    emit("f")
    jump("|", "return")
    emit("(>@`")
    jump("|", "glyph_retry")
    emit("^09Q%")
    jump("|", "glyph_retry")
    emit(">@`")
    jump("T", "return")
    label("glyph_retry")
    emit("C")
    jump("J", "glyph_next")

    # Preserve the original copy loop's address. A complete hex bitmap
    # can use one DMA transfer.
    label("check_replace")
    emit("K")
    jump("T", "busy")
    emit("a")
    jump("|", "full")
    label("write_file")
    emit(r")}\v")
    jump("T", "ok")
    jump("J", "copy_data")

    label("check_bye")
    emit("=o")
    jump("|", "check_bye_suffix")
    suffix("w")
    jump("J", "game_seed")
    label("check_bye_suffix")
    emit("=y")
    jump("|", "check_bf")
    suffix("e")
    jump("&", "require_end")
    emit("h")

    # The clear command has already consumed "cl". Resume input without
    # printing a status line on the fresh screen.
    label("check_cls")
    emit("=s")
    jump("|", "error")
    emit("9")
    jump("&", "require_end")
    emit(r"\J")
    jump("J", "input")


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

    label("math_cmd")
    emit("=a")
    jump("T", "check_add")
    expect("s")
    emit("},")
    emit("=u")
    jump("|", "check_show")
    emit("},")
    expect("b")
    jump("J", "operands")
    label("check_add")
    emit("},=d")
    jump("|", "check_axis")
    emit("},")
    expect("d")
    jump("J", "operands")
    label("check_mul")
    emit("=u")
    jump("|", "check_master")
    emit("},")
    expect("l")

    # Leave the first parsed integer in the auxiliary register, the
    # second in the private word. Check delimiters before executing.
    label("operands")
    emit("},")
    expect(" ")
    jump("&", "number")
    emit("w,")
    expect(" ")
    jump("&", "number")
    emit("W")
    jump("&", "require_end")
    emit("UU")
    emit("y,=a")
    jump("T", "do_add")
    emit("=s")
    jump("T", "do_sub")
    emit("v*")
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

    # Compact the rest of the image after the fixed arithmetic patch sites.
    sh.compact_start = len(sh.code)

    # The p dispatch has consumed the initial p; validate the full type
    # before asking the GPU to start playback.
    label("check_play")
    emit("=l")
    jump("|", "error")
    emit("0a0y9= ")
    jump("|", "error")
    jump("&", "next_operand")
    emit("9=p")
    jump("T", "play_pixel")
    emit("=v")
    jump("|", "error")
    emit('"vW0e0c0t0o0r')
    jump("J", "play_end")
    label("play_pixel")
    emit('"pW0i0x0e0l')
    label("play_end")
    emit("9")
    jump("&", "require_end")
    emit(r"R\h")
    jump("J", "ok")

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

    label("help_glyph")
    sh.puts("Glyph   new A;row 4 .######.;show;")
    jump("J", "input")
