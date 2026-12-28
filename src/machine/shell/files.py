"""Directory traversal, file operations and process launch in the resident shell."""

from typing import TYPE_CHECKING

from src.machine.isa import BF_BANK

if TYPE_CHECKING:
    from src.machine.shell import ShellImage


def directory(sh: ShellImage) -> None:
    emit, label, jump = sh.emit, sh.mark, sh.branch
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
    emit("^09Q%")
    jump("|", "ls_skip")
    emit("(")
    jump("&", "print")
    emit("^0A@=/")
    jump("|", "ls_space")
    emit("E")
    label("ls_space")
    emit('" E')
    label("ls_skip")
    emit("g")
    jump("T", "ls_next")
    jump("J", "newline")


def names(sh: ShellImage) -> None:
    emit, label, jump = sh.emit, sh.mark, sh.branch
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
    jump("T", "lookup")
    emit("=c")
    jump("|", "check_args")
    emit(r"\E")
    jump("|", "error")
    emit('"wW')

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


def operations(sh: ShellImage) -> None:
    emit, label, jump = sh.emit, sh.mark, sh.branch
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
    emit("^09R=d")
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
    emit("R=z")
    jump("T", "chrome_result")
    emit("=m")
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
    emit("^09Q$>R=m")
    jump("T", "make_dir")
    emit("_$")
    jump("J", "write")
    label("make_dir")
    emit('"/$')
    jump("J", "ok")

    # Both lookup and allocation leave Y on the name terminator.
    label("found")
    emit("R=z")
    jump("T", "chrome_load")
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


def cd(sh: ShellImage) -> None:
    emit, label, jump = sh.emit, sh.mark, sh.branch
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


def browser(sh: ShellImage) -> None:
    """Send a file in the current directory through the normal lookup path."""
    emit, label, jump = sh.emit, sh.mark, sh.branch
    # The probe has validated 1..8 name bytes. INPUT on NUL opens the
    # reply record. Clear the tail so shorter rewrites cannot leak bytes.
    label("chrome_file")
    emit("{Y")
    label("chrome_name")
    emit("I.`")
    jump("|", "chrome_next")
    emit('p"zW')
    jump("J", "lookup")
    label("chrome_next")
    emit("}")
    jump("J", "chrome_name")

    # X points to the parent. '/' signals a directory, 'z' a miss.
    # The remaining 31 RAM bytes hold a full writable file, including
    # the last byte at Y=39 where Y NEXT sets its boundary flag.
    label("chrome_load")
    emit(">@`")
    jump("|", "chrome_result")
    emit(')"9r2')
    label("chrome_copy")
    emit("@.`")
    jump("T", "chrome_result")
    emit(">}")
    jump("|", "chrome_copy")
    emit("@._")
    label("chrome_result")
    emit(r"\f")
    jump("J", "chrome_status")


def launch(sh: ShellImage) -> None:
    emit, label, jump = sh.emit, sh.mark, sh.branch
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
