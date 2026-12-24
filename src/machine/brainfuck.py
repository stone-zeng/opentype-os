"""A Brainfuck interpreter assembled entirely from guest CPU instructions."""

from .isa import Image


def assemble() -> Image:
    bf = Image()
    emit, label, jump = bf.emit, bf.mark, bf.branch

    # EXEC passes the encoded source bank in ACC. A bare run/exec has none.
    emit("`")
    jump("T", "missing")
    # R starts with six credits. Count the source during validation so
    # longer programs have room for more work, as in the shaping engine.
    emit('B)_to"6rW')

    # Validate all brackets before executing, including unreachable ones.
    jump("J", "validate")
    label("validate_next")
    emit("c>")
    label("validate")
    bf.switch({"[": "open", "]": "close"}, "validate_next", "validated")
    label("open")
    emit("l")
    jump("J", "validate_next")
    label("close")
    emit("C`")
    jump("T", "error")
    emit("m")
    jump("J", "validate_next")
    label("validated")
    emit("C`")
    jump("|", "error")

    # AUX counts expensive operations. R is now available for scan depth.
    emit("Rw_W")

    def charge() -> None:
        emit("b")
        jump("T", "limit")

    # Clear the private tape, leaving S untouched as the input cursor.
    emit("{" + "}" * 24)
    emit("p)")
    jump("J", "next")
    # Keep the frequent increment and the advance on the fall-through path.
    # T caches RAM[Y] until a pointer move or the end of the program.
    label("inc")
    emit("l")
    label("advance")
    emit(">")
    label("next")
    bf.switch(
        {
            "+": "inc",
            "-": "dec",
            ">": "right",
            "<": "left",
            ".": "output",
            ",": "input",
            "[": "loop_open",
            "]": "loop_close",
        },
        "advance",
        "done",
    )
    label("dec")
    emit("m")
    jump("J", "advance")
    label("right")
    charge()
    emit("d='")  # 39 is the final tape cell.
    jump("T", "error")
    emit("C.},t")
    jump("J", "advance")
    label("left")
    charge()
    emit("dr=(")  # 24 XOR 48 = ASCII '('.
    jump("T", "error")
    emit("C.',t")
    jump("J", "advance")
    label("output")
    charge()
    emit("Cr=:")  # LF XOR 48 = ':'.
    jump("T", "line_feed")
    emit("CE")
    jump("J", "advance")
    label("line_feed")
    emit("#")
    jump("J", "advance")
    label("input")
    charge()
    emit("i,`")
    jump("T", "input_eof")
    emit("}")
    label("input_eof")
    emit("it")
    jump("J", "advance")

    # A scan begins with depth one. Validation guarantees its matching
    # bracket exists, and the scan never writes the source bank.
    label("loop_open")
    emit("C`")
    jump("|", "advance")
    emit("c")
    label("forward")
    emit(">")
    bf.switch({"[": "forward_open", "]": "forward_close"}, "forward", "error")
    label("forward_close")
    emit("e")
    jump("T", "advance")
    jump("J", "forward")
    label("forward_open")
    emit("c")
    jump("J", "forward")

    label("loop_close")
    emit("C`")
    jump("T", "advance")
    charge()
    emit("c")
    label("backward")
    emit("<")
    bf.switch({"]": "backward_close", "[": "backward_open"}, "backward", "error")
    label("backward_open")
    emit("e")
    jump("T", "advance")
    jump("J", "backward")
    label("backward_close")
    emit("c")
    jump("J", "backward")

    label("missing")
    for character in "ERR":
        emit('"' + character + "E")
    emit("#H")
    label("done")
    emit("C.")
    jump("J", "return")
    label("error")
    for character in "ERR":
        emit('"' + character + "E")
    jump("J", "return")
    label("limit")
    for character in "LIMIT":
        emit('"' + character + "E")
    label("return")
    emit("#[oX")
    return bf
