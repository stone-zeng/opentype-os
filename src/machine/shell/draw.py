"""Display, drawing, game and playback shell bytecode."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.machine.shell import ShellImage


def video_and_characters(sh: ShellImage) -> None:
    emit, label, jump = sh.emit, sh.mark, sh.branch
    suffix = sh.suffix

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

    label("check_ord")
    suffix("rd ", "check_ocr")
    emit("`")
    jump("T", "error")
    label("ord_emit")
    emit(r"\O")
    emit("9`")
    jump("T", "newline")
    emit('" E,')
    jump("J", "ord_emit")

    label("check_ocr")
    emit("=c")
    jump("|", "error")
    suffix("r")
    emit('"oW,')
    jump("J", "view")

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


def shapes(sh: ShellImage) -> None:
    emit, label, jump = sh.emit, sh.mark, sh.branch
    suffix = sh.suffix
    coordinates = sh.coordinates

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


def games(sh: ShellImage) -> None:
    emit, label, jump = sh.emit, sh.mark, sh.branch
    suffix = sh.suffix

    # Game and glyph commands share the initial 'g'.
    label("type_cmd")
    emit("=t")
    jump("T", "type")
    emit("=g")
    jump("|", "check_new")
    suffix("ame", "check_glyph")
    emit("= ")
    jump("|", "error")
    jump("&", "next_operand")
    jump("T", "error")
    emit("Y}=r")
    jump("T", "game_radar")
    emit("=b")
    jump("|", "error")
    suffix("ow")
    jump("J", "game_seed")
    label("game_radar")
    suffix("adar")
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
    # S points one byte before the game name. Preserve the seed while
    # checking which game was requested.
    emit("Wy},=bR")
    jump("T", "bow_start")
    emit(r"\b")
    jump("J", "ok")
    label("bow_start")
    # Spread even small seeds over both bytes used by the archery display.
    # The odd multiplier preserves the permutation modulo 2**16.
    emit('W"O*')  # ASCII O = 79.
    emit(r"\q")
    jump("J", "ok")


def session(sh: ShellImage) -> None:
    emit, label, jump = sh.emit, sh.mark, sh.branch
    suffix = sh.suffix

    label("check_bye")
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


def play(sh: ShellImage) -> None:
    """Emit playback command parsing."""
    emit, label, jump = sh.emit, sh.mark, sh.branch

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
    jump("T", "play_vector")
    emit("=b")
    jump("T", "play_bad_apple")
    emit("=n")
    jump("|", "error")
    emit('"nW0a0i0w0a')
    jump("J", "play_end")
    label("play_bad_apple")
    emit('"bW0a0d0-0a0p0p0l0e')
    jump("J", "play_end")
    label("play_vector")
    emit('"vW0e0c0t0o0r')
    jump("J", "play_end")
    label("play_pixel")
    emit('"pW0i0x0e0l')
    label("play_end")
    emit("9")
    jump("&", "require_end")
    emit(r"R\h")
    jump("J", "ok")
