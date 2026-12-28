"""Typesetting and glyph-editor shell bytecode."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.machine.shell import ShellImage


def glyph(sh: ShellImage) -> None:
    emit, label, jump = sh.emit, sh.mark, sh.branch
    suffix = sh.suffix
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


def typesetting(sh: ShellImage) -> None:
    emit, label, jump = sh.emit, sh.mark, sh.branch
    suffix = sh.suffix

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


def editor(sh: ShellImage) -> None:
    emit, label, jump = sh.emit, sh.mark, sh.branch
    suffix = sh.suffix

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

    # Keep the selector for show, edit, dump or ocr in R during lookup.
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
    emit("=o")
    jump("|", "dump_payload")
    label("ocr_request")
    emit(r"\O")
    jump("J", "newline")
    label("dump_payload")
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
    emit("{R=e")
    jump("T", "edit_load")
    emit("=s")
    jump("|", "dump")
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
    jump("T", "new_command")
    emit("=a")
    jump("T", "axis_command")
    emit("=s")
    jump("|", "error")
    emit("},")
    jump("J", "check_show")
    label("axis_command")
    emit("},")
    jump("J", "check_axis")
    label("new_command")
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


def edit(sh: ShellImage) -> None:
    emit, label, jump = sh.emit, sh.mark, sh.branch
    suffix = sh.suffix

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


def lookup(sh: ShellImage) -> None:
    emit, label, jump = sh.emit, sh.mark, sh.branch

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


def help_text(sh: ShellImage) -> None:
    """Emit the glyph command help line."""
    label, jump = sh.mark, sh.branch

    label("help_glyph")
    sh.puts("Glyph   new A;row 4 .######.;show;")
    jump("J", "input")
