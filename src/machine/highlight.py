"""Display-only syntax coloring for shell input."""

from collections.abc import Callable, Iterable

from fontTools.ttLib.tables.otBase import BaseTable

from src.font.color import Color
from src.font.ot import Assembler, GlyphSet
from src.machine.compiler import KEYWORDS, LOAD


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
        "cc",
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
        "qc",
        "chrome",
        "help",
        "exit",
        "bye",
        "cls",
    )
    numeric = (
        "pal",
        "master",
        "axis",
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
    commands += (
        *numeric,
        "calc",
        "wall",
        "glyph",
        "type",
        "show",
        "new",
        "edit",
        "save",
        "dump",
        "ocr",
        "flip",
    )
    space = literal(" ")
    gap = glyph("input_gap", " ")
    # Propagate across spaces at a command boundary without changing their
    # appearance or the bytes consumed by the guest.
    a.add(
        [a.rule(space, sub({space: gap}), back=[["prompt", separator, gap]])],
        visible=[],
    )
    command = colored("command", "".join(commands + KEYWORDS), Color.COMMAND)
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
    calc_number = colored("calc_number", "0123456789+-*/", Color.NUMBER)
    filename = colored("filename", printable, Color.FILENAME)
    write_filename = colored("write_filename", printable, Color.FILENAME)
    text = colored("text", [*printable, " ", ";"], Color.TEXT)

    # Only cc has a colored filename in this pass. Mark its source up to the
    # separator or divider before other commands start using the same forms.
    source = {c: glyph(f"cc_source_{ord(c)}", c) for c in text}
    cc_rules = arguments(filename, [after("cc"), [tuple(filename.values())]])
    cc_rules += arguments(source, [[space, tuple(filename.values())], [tuple(source.values())]])
    # Keep qubit indices separate from numeric command arguments until the
    # final pass, including across spaces in a streamed circuit.
    circuit = {c: glyph(f"qc_source_{ord(c)}", c) for c in "hxyzscwap012 "}
    qc_rules = arguments(circuit, [after("qc"), [tuple(circuit.values())]])
    a.add(cc_rules + qc_rules, visible=[])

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
    # Keep the expression context through any number of uncolored spaces.
    # Separate glyphs prevent calc punctuation from affecting other commands.
    calc_gap = glyph("calc_gap", " ")
    calc_subjects = tuple(calc_number.values())
    calc_contexts = [after("calc"), [calc_subjects], [calc_gap]]
    rules += arguments(calc_number, calc_contexts)
    gap_action = sub({space: calc_gap})
    rules += [a.rule(space, gap_action, back=context) for context in calc_contexts]
    files = (
        "mkdir",
        "cat",
        "cd",
        "rm",
        "run",
        "exec",
        "show",
        "new",
        "edit",
        "save",
        "dump",
        "ocr",
    )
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
            after("chrome"),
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

    # Resolve the private source forms last so their display glyphs can be
    # shared without starting another command's argument rules.
    def cc_action(forms: dict[str, str]) -> int:
        return sub({source[c]: name for c, name in forms.items()})

    fallback = (
        text
        | {" ": space}
        | calc_number
        | colored("number", "=<>!", Color.NUMBER)
        | colored("punctuation", ",{}", Color.SEPARATOR)
    )
    # The left neighbor has already been painted, the right one has not.
    boundaries = [c for c in source if not (c.isalnum() or c == "_")]
    back = [[fallback[c] for c in boundaries]]
    ahead = [[separator, "divider", *(source[c] for c in boundaries)]]
    quote = source["'"]
    quoted = cc_action(text)
    keyword = cc_action(command)
    gate = sub({g: number[c] if c.isdigit() else text[c] for c, g in circuit.items()})
    a.add(
        [
            a.rule(circuit.values(), gate),
            chain(
                [quote, [name for name in source.values() if name != quote], quote],
                [(i, quoted) for i in range(3)],
            ),
            *[
                chain(
                    [source[c] for c in word],
                    [(i, keyword) for i in range(len(word))],
                    back=back,
                    ahead=ahead,
                )
                for word in KEYWORDS
            ],
            a.rule([source[c] for c in LOAD], cc_action(filename), back=back, ahead=ahead),
            a.rule(source.values(), cc_action(fallback)),
        ],
        visible=[],
    )
