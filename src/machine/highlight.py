"""Display-only syntax coloring for shell input."""

from collections.abc import Callable, Iterable

from fontTools.ttLib.tables.otBase import BaseTable

from ..font.color import Color
from ..font.ot import Assembler, GlyphSet


def highlight_input(
    a: Assembler, input_colors: dict[str, Color], glyph: Callable[[str, str], str], separator: str
) -> None:
    """Apply display-only syntax coloring after the CPU has finished."""

    sub, chain = a.single, a.chain

    def literal(c: str) -> str:
        return "literal" + str(ord(c))

    def colored(prefix: str, chars: Iterable[str], role: Color) -> dict[str, str]:
        forms = {c: glyph(f"{prefix}_{ord(c)}", c) for c in sorted(set(chars))}
        input_colors.update(dict.fromkeys(forms.values(), role))
        return forms

    def replacement(forms: dict[str, str]) -> int:
        return sub({literal(c): name for c, name in forms.items()})

    commands = (
        "ls",
        "pwd",
        "cd",
        "mkdir",
        "write",
        "cat",
        "rm",
        "echo",
        "llm",
        "run",
        "exec",
        "bf",
        "qr",
        "help",
        "exit",
        "bye",
        "cls",
    )
    numeric = (
        "pal",
        "master",
        "axis",
        "add",
        "sub",
        "mul",
        "vga",
        "fill",
        "blit",
        "dma",
        "set",
        "clear",
        "shift",
        "row",
    )
    commands += ("liga", "salt", "ord", "chr", "map", "play", "game")
    commands += (*numeric, "wall", "glyph", "type", "show", "new", "edit", "save", "dump", "flip")
    space = literal(" ")
    gap = glyph("input_gap", " ")
    # Propagate across spaces at a command boundary without changing their
    # appearance or the bytes consumed by the guest.
    a.add(
        [a.rule(space, sub({space: gap}), back=[["prompt", separator, gap]])],
        visible=[],
    )
    command = colored("command", "".join(commands), Color.COMMAND)
    replace_command = replacement(command)
    a.add(
        [
            chain(
                [literal(c) for c in word],
                [(i, replace_command) for i in range(len(word))],
                back=[["prompt", separator, gap]],
                ahead=[[literal(" "), separator, "divider"]],
            )
            for word in commands
        ],
        visible=[],
    )

    def after(word: str) -> list[GlyphSet]:
        return [space, *[command[c] for c in reversed(word)]]

    def arguments(forms: dict[str, str], contexts: Iterable[list[GlyphSet]]) -> list[BaseTable]:
        action = replacement(forms)
        subjects = [literal(c) for c in forms]
        return [a.rule(subjects, action, back=context) for context in contexts]

    game_names = ("radar", "bow")
    a.add(
        [
            chain(
                [literal(c) for c in name],
                [(i, replace_command) for i in range(len(name))],
                back=after("game"),
                ahead=[[literal(" "), separator, "divider"]],
            )
            for name in game_names
        ],
        visible=[],
    )

    printable = [chr(k) for k in range(33, 127) if k != 59]
    number = colored("number", "0123456789+-", Color.NUMBER)
    filename = colored("filename", printable, Color.FILENAME)
    write_filename = colored("write_filename", printable, Color.FILENAME)
    text = colored("text", [*printable, " "], Color.TEXT)

    rules = arguments(
        number,
        [
            *[after(word) for word in numeric],
            *[
                [space, *[command[c] for c in reversed(name)], *after("game")]
                for name in game_names
            ],
            [tuple(number.values())],
            [space, tuple(number.values())],
        ],
    )
    files = ("mkdir", "cat", "cd", "rm", "run", "exec", "show", "new", "edit", "save", "dump")
    rules += arguments(filename, [*[after(word) for word in files], [tuple(filename.values())]])
    rules += arguments(
        write_filename,
        [
            *[after(word) for word in ("write", "glyph", "bf", "liga", "salt", "map")],
            [tuple(write_filename.values())],
        ],
    )
    rules += arguments(
        text,
        [
            after("qr"),
            after("ord"),
            after("chr"),
            after("echo"),
            after("llm"),
            after("type"),
            after("flip"),
            [space, tuple(write_filename.values())],
            [tuple(text.values())],
        ],
    )
    a.add(rules, visible=[])
