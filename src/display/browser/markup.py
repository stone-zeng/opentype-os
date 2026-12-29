"""Recognize the small HTML vocabulary and carry its two independent styles."""

from typing import TYPE_CHECKING

from fontTools.otlLib.builder import buildLigatureSubstSubtable

from src.display.browser.routes import INLINE
from src.display.types import GlyphMap

if TYPE_CHECKING:
    from src.display.framebuffer import Framebuffer
    from src.machine.native import NativeMachine

ENTITIES = {"&lt;": "<", "&gt;": ">", "&amp;": "&", "&nbsp;": " "}
BLOCK = ("h1", "h2", "p", "li")
INLINE_STYLES = ("b", "a", "code", "mark", "button")
VOID = ("br", "hr", "input")


def protect_entities(c: NativeMachine, starts: list[str]) -> None:
    """Keep an HTML entity's semicolon out of the shell and HIST delimiters."""
    raw, space, end = c.raw, c.raw[32], c.raw[59]
    gap, html, candidate = (c.g("web." + key) for key in ("gap", "inline", "entity"))
    boundary = [*starts, gap, end, candidate]

    def reverse(text: str) -> list[str]:
        return [raw[ord(ch)] for ch in reversed(text)]

    def prefix(text: str) -> list[list[str]]:
        return [[raw[ord(k)] for k in dict.fromkeys(ch + ch.upper())] for ch in text]

    # Mark the space before the payload. A preceding 'echo chrome ...'
    # must not change how the shell or debugger counts commands.
    begin = c.const(space, html)
    filename = [g for n, g in raw.items() if n not in (32, 47, 59)]
    c.a.add(
        [
            c.a.rule(space, c.const(space, gap), back=[boundary]),
            *[
                c.a.rule(
                    space, begin, back=[*reverse("chrome"), boundary], ahead=prefix(value or "<")
                )
                for value in INLINE.values()
            ],
            *[
                c.a.rule(
                    space,
                    begin,
                    back=[*[filename] * n, *reverse("write "), boundary],
                    ahead=[raw[ord("<")]],
                )
                for n in range(1, 9)
            ],
            *[
                c.a.rule(end, c.const(end, candidate), back=reverse(entity[:-1]))
                for entity in ENTITIES
            ],
        ],
        c.vis(starts, gap, html, raw, candidate),
    )
    # A protected key is invisible to subsequent candidates. An ordinary
    # semicolon, including a restored candidate, closes the HTML scope.
    c.a.add(
        [
            c.a.rule(candidate, c.const(candidate, c.inp[59]), back=[html]),
            c.a.rule(candidate, c.const(candidate, end)),
        ],
        [candidate, end, html],
    )
    c.sub({gap: space, html: space}, tag="rlig")


def tokenize(video: Framebuffer) -> dict[str, str]:
    """Fold tag names, skip attributes and recognize tags and entities together."""
    c, data = video.cpu, video.browser.data
    left, space = data[ord("<")], data[32]
    # These lanes are free after device service, QR and quantum scanout.
    scratch = video.transfer[3]
    lower = {n: scratch[ord(chr(n).lower())] for n in data}
    name = list(dict.fromkeys(lower.values()))
    close, skip, single, double = (scratch[n] for n in range(4))
    inside = [left, *name]
    quoted = {single: data[ord("'")], double: data[ord('"')]}
    rules = []
    for state, quote in quoted.items():
        rules.extend(
            (
                c.a.rule(quote, c.const(quote, skip), back=[state]),
                c.a.rule(c.vals(data), c.const(data, state), back=[state]),
                c.a.rule(quote, c.const(quote, state), back=[skip]),
            )
        )
    right = data[ord(">")]
    c.a.add(
        [
            *rules,
            c.a.rule(right, c.const(right, close), back=[[*inside, skip]]),
            c.a.rule(space, c.const(space, skip), back=[inside]),
            c.a.rule(c.vals(data), c.const(data, skip), back=[skip]),
            c.a.rule(c.vals(data), c.move(data, lower), back=[inside]),
        ],
        c.vis(data, name, close, skip, single, double),
    )
    c.multi({skip: [], single: [], double: []})

    # Tag tokens only live between this lookup and Layout.flow. Keep them
    # separate from the tag spelling in lane 3 and styled text in lanes 5–6.
    kinds = (*BLOCK, *INLINE_STYLES, *VOID, "blockEnd", "inlineEnd", "codeEnd", "buttonEnd")
    tags = {key: video.transfer[4][i] for i, key in enumerate(kinds)}
    matches = {}
    for key in (*BLOCK, *INLINE_STYLES, *VOID, "div", "strong"):
        kind = {"div": "p", "strong": "b"}.get(key, key)
        letters = tuple(lower[ord(ch)] for ch in key)
        matches[left, *letters, close] = tags[kind]
        if kind in VOID:
            matches[left, *letters, lower[47], close] = tags[kind]
        else:
            end = "blockEnd" if kind in BLOCK else "inlineEnd"
            if kind in ("code", "button"):
                end = kind + "End"
            matches[left, lower[47], *letters, close] = tags[end]

    decoded = {}
    for i, (entity, char) in enumerate(ENTITIES.items(), 4):
        matches[tuple(data[ord(ch)] for ch in entity)] = scratch[i]
        decoded[scratch[i]] = [data[ord(char)]]
    c.a.add([buildLigatureSubstSubtable(matches)])
    # Drop any unrecognized tag remnants before a decoded '<' becomes text.
    c.multi({g: [] for g in (*inside, close)} | decoded)
    return tags


def style(video: Framebuffer, tags: dict[str, str], fields: dict[str, GlyphMap]) -> None:
    """Each styled character carries the state to its immediate successor."""
    c, text = video.cpu, video.browser.data
    blocks = [tags[k] for k in (*BLOCK, "blockEnd", "hr")]
    inline = [v for k, v in tags.items() if k not in ("br", "input")]
    for styles, controls in ((("h1", "h2"), blocks), (INLINE_STYLES, inline)):
        c.a.add(
            [
                c.a.rule(
                    c.vals(text), c.move(text, fields[k]), back=[[tags[k], *fields[k].values()]]
                )
                for k in styles
            ],
            c.vis(text, controls, *(fields[k] for k in styles)),
        )
