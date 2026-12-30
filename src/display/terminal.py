"""Position terminal glyphs in a fixed two-dimensional grid."""

from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from src.display.bitmap import ColorGlyphs
    from src.machine.native import NativeMachine

from fontTools.otlLib.builder import buildAnchor, buildLookup, buildMarkBasePosSubtable
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables._g_l_y_f import Glyph
from fontTools.ttLib.tables.otBase import BaseTable

from src.font.color import Color
from src.font.outlines import ADVANCE, rectangle

COLUMNS = 48
ROWS = 16
LEADING = 1300


class Terminal:
    """Attach zero-advance ink to an invisible coordinate-bearing base."""

    def __init__(self, cpu: NativeMachine) -> None:
        self.cpu = cpu
        self.cells = {
            (row, column): cpu.g(f"tty.cell.{row}.{column}", internal=False)
            for row in range(ROWS)
            for column in range(COLUMNS)
        }
        self.inks: dict[str, str] = {}
        self.divider = cpu.g("tty.divide")
        self.skip = cpu.g("tty.skip")
        self.padding = cpu.g("tty.pad", width=ADVANCE, internal=False)
        self.clipped = cpu.g("tty.clipped")
        self.width = cpu.g("tty.width", width=COLUMNS * ADVANCE, internal=False)
        self.cursor = cpu.g("tty.cursor")
        self.cursor_after = cpu.g("tty.cursor_after")

    def install_outlines(self, outlines: dict[str, Glyph]) -> None:
        """Install the CMD-style underline cursor marks cleanly below descenders."""
        for name, dx in ((self.cursor, 0), (self.cursor_after, ADVANCE)):
            pen = TTGlyphPen(None)
            rectangle(pen, 40 + dx, -325, 560 + dx, -165)
            outlines[name] = pen.glyph()

    def ink(self, original: str) -> str:
        """Allocate a zero-advance mark sharing the original glyph's outline."""
        if original not in self.inks:
            self.inks[original] = self.cpu.g("tty.ink." + original)
        return self.inks[original]

    def index_records(self) -> None:
        """Match the tail of the input FIFO to the surviving output records.

        A clear discards records but leaves the input history intact. Count
        from the right on both sides of the divider, before syntax coloring
        turns the delimiters into ordinary bases. All tags are invisible.
        """
        history = range(1, ROWS // 2)
        self.inputs = self.cpu.field("lineInput", history)
        self.outputs = self.cpu.field("lineOutput", history)
        self.live = self.cpu.g("lineLive")
        delim, boundary = self.cpu.used[0], self.cpu.record_start
        start = [self.cpu.lit, delim]
        self.cpu.a.add(
            [
                self.cpu.a.rule(
                    start,
                    self.cpu.multi({v: [v, self.inputs[k]] for v in start}, tag=None),
                    ahead=[delim] * k + [self.cpu.outmark] + [boundary] * k,
                )
                for k in history
            ],
            self.cpu.vis(start, self.cpu.outmark, boundary),
        )
        # Only a process waiting for input needs a live prompt. A halted
        # shell leaves its last command visible and ignores the remaining FIFO.
        waiting = [self.cpu.end, self.cpu.otherpc[self.cpu.end]]
        candidate = self.cpu.g("lineCandidate")
        self.cpu.a.add(
            [
                self.cpu.chain([start], [], ahead=[delim]),
                self.cpu.a.rule(
                    start, self.cpu.multi({v: [v, candidate] for v in start}, tag=None)
                ),
            ],
            self.cpu.vis(start),
        )
        self.cpu.a.add(
            [self.cpu.a.rule(candidate, self.cpu.const(candidate, self.live), back=[waiting])],
            self.cpu.vis(candidate, waiting),
        )
        self.cpu.a.add(
            [
                self.cpu.a.rule(
                    boundary,
                    self.cpu.const(boundary, self.outputs[k]),
                    ahead=[boundary] * (k - 1) + [self.cpu.limit],
                )
                for k in history
            ],
            self.cpu.vis(boundary, self.cpu.limit),
        )

    def layout(self, output: dict[str, str], separator: str, glyphs: ColorGlyphs) -> None:
        """Project the two logical streams onto one screen in the calt feature."""
        hidden, slot = self.cpu.g("tty.hidden"), self.cpu.g("tty.slot")
        dollar = self.cpu.g("dollar", self.cpu.PROMPT, ADVANCE, internal=False)
        greater = self.cpu.g("greater", ">", ADVANCE, internal=False)
        self.cpu.input_colors[dollar] = Color.SUCCESS
        self.cpu.input_colors[greater] = Color.SEPARATOR
        # A live row takes the place of the last delimiter. On power-off,
        # keep the original one-line input exactly as it was typed.
        starts = self.cpu.vis(self.inputs, self.outputs, self.live)
        wrap = self.cpu.g("tty.wrap")
        self.cpu.a.add(
            [
                self.cpu.chain(["prompt"], [], back=[self.cpu.powered_off]),
                self.cpu.a.rule("prompt", self.cpu.const("prompt", hidden)),
                self.cpu.a.rule("divider", self.cpu.const("divider", self.divider)),
            ],
            [self.cpu.powered_off],
            tag="calt",
        )

        # No payload glyph advances the pen. A bitmap is sixteen fragments
        # with a single slot; hex words use two slots per byte.
        sources = {
            output[v]
            for v in self.cpu.vis(
                self.cpu.inp, self.cpu.shown, self.cpu.missing_char, *self.cpu.shown_roles.values()
            )
        }
        sources.update(self.cpu.input_colors)
        sources.update(g for line in self.cpu.messages.values() for g in line)
        sources.update(("input_gap", "calc_gap"))
        sources.difference_update([separator, dollar, greater])
        data = {v: [slot, self.ink(v)] for v in sorted(sources)}
        data[self.padding] = [slot]
        digits = {}
        for digit in "0123456789ABCDEF":
            name = self.cpu.g(f"hex_digit{ord(digit)}", digit, ADVANCE, internal=False)
            self.cpu.output_colors[name] = Color.NUMBER
            digits[digit] = self.ink(name)
        for n, v in self.cpu.hexout.items():
            hi, lo = f"{n:02X}"
            data[output[v]] = [slot, digits[hi], slot, digits[lo]]
        for i, part in enumerate(self.cpu.bitmap_parts):
            for name in part.values():
                data[name] = ([slot] if i == 0 else []) + [self.ink(name)]
        data.update(glyphs.terminal_data(self, slot))
        # Both streams are unmarked in the original display. Convert only
        # after a terminal marker so normal text still shapes normally.
        delimiters = [separator, "separator"]
        active = self.cpu.vis(starts, slot, wrap)
        context = self.cpu.vis(active, hidden, self.divider, self.cpu.term)
        newline = self.cpu.multi({"separator": [wrap, self.ink(greater)]}, tag=None)
        self.cpu.a.add(
            [
                # A program may print several results in one command.
                self.cpu.a.rule(
                    "separator", newline, back=[active], ahead=[[*data, "separator", self.cpu.term]]
                ),
                # An explicit empty output line differs from a silent program.
                self.cpu.a.rule(
                    "separator",
                    self.cpu.const("separator", self.cpu.term),
                    back=[self.cpu.vals(self.outputs)],
                ),
                self.cpu.a.rule(delimiters, self.cpu.const(delimiters, hidden), back=[context]),
                self.cpu.a.rule(data, self.cpu.multi(data, tag=None), back=[active]),
                self.cpu.a.rule(
                    data, self.cpu.const(data.keys(), hidden), back=[[hidden, self.divider]]
                ),
            ],
            context,
            tag="calt",
        )
        # Reserve a fixed width for the whole terminal. Include the live
        # prompt in the output row count, even when there is no reply.
        self.cpu.a.add(
            [
                self.cpu.a.rule(
                    self.cpu.limit,
                    self.cpu.multi({self.cpu.limit: [self.skip, self.width]}, tag=None),
                    back=[self.divider, self.live],
                ),
                self.cpu.a.rule(
                    self.cpu.limit, self.cpu.const(self.cpu.limit, self.width), back=[self.divider]
                ),
            ],
            self.cpu.vis(self.divider, self.live, self.cpu.limit),
            tag="calt",
        )
        self.place_cursor(starts, slot, hidden)
        columns = self.columns(slot, wrap)
        self.pair_rows(columns, wrap, self.ink(dollar), self.ink(greater))
        # Allow monochrome clients to blink the positioned cursor without COLR/CPAL.
        self.cpu.sub({self.cursor: hidden, self.cursor_after: hidden}, tag="cv01")

    def place_cursor(self, starts: list[str], slot: str, hidden: str) -> None:
        """Place a CMD-style underline cursor for explicit U+E000 or the live end."""
        caret = self.cpu.caret
        # Layer 1: synthesize a live-end caret only when no explicit caret is present.
        insert_caret = self.cpu.multi({self.divider: [caret, self.divider]}, tag=None)
        self.cpu.a.add(
            [
                self.cpu.chain([self.divider], [], back=[caret]),
                self.cpu.chain([self.divider], [], back=[self.live, caret]),
                self.cpu.a.rule(self.divider, insert_caret, back=[self.live]),
            ],
            self.cpu.vis(caret, self.live, self.divider),
            tag="calt",
        )
        # Layer 2: move caret into the slot it precedes, draw after the final slot
        # without adding a wrap, or allocate col 2 for an empty command.
        drop_caret = self.cpu.multi({caret: []}, tag=None)
        mark_slot = self.cpu.multi({slot: [slot, self.cursor]}, tag=None)
        cursor_after = self.cpu.const(caret, self.cursor_after)
        empty_cursor = self.cpu.multi({caret: [slot, self.cursor]}, tag=None)
        self.cpu.a.add(
            [
                self.cpu.chain(
                    [caret, slot], [(1, mark_slot), (0, drop_caret)], back=[[*starts, slot]]
                ),
                self.cpu.a.rule(caret, cursor_after, back=[slot], ahead=[[hidden, self.divider]]),
                self.cpu.a.rule(caret, empty_cursor, back=[starts], ahead=[[hidden, self.divider]]),
                self.cpu.a.rule(caret, drop_caret),
            ],
            self.cpu.vis(caret, slot, starts, hidden, self.divider),
            tag="calt",
        )

    def columns(self, slot: str, wrap: str) -> dict[int, str]:
        """Leave two columns for the prompt, then wrap long replies."""
        col = self.cpu.field("tty.col", range(2, COLUMNS))
        headers = self.cpu.vis(self.inputs, self.outputs, self.live, wrap)
        number = [
            self.cpu.a.rule(slot, self.cpu.const(slot, col[i + 1]), back=[col[i]])
            for i in range(2, COLUMNS - 1)
        ]
        self.cpu.a.add(
            [
                *number,
                self.cpu.a.rule(
                    slot, self.cpu.multi({slot: [wrap, col[2]]}, tag=None), back=[col[COLUMNS - 1]]
                ),
                self.cpu.a.rule(slot, self.cpu.const(slot, col[2]), back=[headers]),
            ],
            self.cpu.vis(slot, col, headers),
            tag="calt",
        )

        # Streamed QR, QC and browser arguments can continue beyond RAM.
        # Use the highlighted command letters to distinguish it from text
        # in a normal, RAM-buffered command.
        self.continued = self.cpu.field("tty.continued", [0, *self.inputs])
        self.third = self.cpu.field("tty.third", self.continued)
        letters = {ch: self.inks[f"command_{ord(ch)}"] for ch in "qrchome"}
        circuit_or_qr = [[letters["r"], letters["c"]], letters["q"]]
        browser = [letters[ch] for ch in reversed("chrome")]
        self.cpu.a.add(
            [
                self.cpu.a.rule(
                    wrap, self.cpu.const(wrap, self.continued[k]), back=[*command, header]
                )
                for k, header in {0: self.live, **self.inputs}.items()
                for command in (circuit_or_qr, browser)
            ]
            + [
                self.cpu.a.rule(wrap, self.cpu.const(wrap, self.third[k]), back=[prev, *browser])
                for k, prev in self.continued.items()
            ],
            self.cpu.vis(headers, self.continued, self.third, letters),
            tag="calt",
        )
        # Clip any further input so it cannot overwrite its answer.
        self.cpu.a.add(
            [
                self.cpu.a.rule(
                    wrap,
                    self.cpu.const(wrap, self.clipped),
                    back=[
                        self.cpu.vis(
                            self.inputs, self.live, self.continued, self.third, self.clipped
                        )
                    ],
                )
            ],
            self.cpu.vis(headers, self.continued, self.third, self.clipped),
            tag="calt",
        )
        # A single program can itself print more than a screen of lines.
        self.cpu.a.add(
            [self.cpu.a.rule(wrap, self.cpu.const(wrap, self.clipped), ahead=[wrap] * (ROWS - 1))],
            self.cpu.vis(wrap, self.outputs),
            tag="calt",
        )
        return col

    def pair_rows(self, col: dict[int, str], wrap: str, dollar: str, greater: str) -> None:
        """Reserve matching rows on the input and output sides of the divider."""
        line, skip = self.cpu.g("tty.line"), self.skip
        empty = self.cpu.g("tty.empty")
        self.cpu.a.add(
            [
                self.cpu.chain(
                    [self.cpu.vals(self.outputs)], [], ahead=[[col[2], self.cpu.term, wrap]]
                ),
                self.cpu.a.rule(self.cpu.vals(self.outputs), self.cpu.const(self.outputs, empty)),
            ],
            self.cpu.vis(self.outputs, col, wrap, self.cpu.term),
            tag="calt",
        )
        # Claim replies from oldest to newest. Each unclaimed reply stops
        # the previous one from claiming its continuation rows.
        question = [
            self.cpu.multi({v: [line, dollar] + [skip] * n for v in self.inputs.values()}, tag=None)
            for n in range(ROWS + 1)
        ]
        answer = self.cpu.multi({v: [skip, line, greater] for v in self.outputs.values()}, tag=None)
        long_answer = self.cpu.multi(
            {v: [skip, skip, line, greater] for v in self.outputs.values()}, tag=None
        )
        third_answer = self.cpu.multi(
            {v: [skip, skip, skip, line, greater] for v in self.outputs.values()}, tag=None
        )
        last_row = self.cpu.multi(
            {v: [line, skip] for v in self.cpu.vis(self.continued, self.third)}, tag=None
        )
        middle_row = self.cpu.const(self.continued, line)
        continuation = self.cpu.const(wrap, line)
        for k in reversed(self.inputs):
            command, reply = self.inputs[k], self.outputs[k]
            self.cpu.a.add(
                [
                    # A completed streamed command has one status line.
                    self.cpu.chain(
                        [command, self.continued[k], self.third[k], reply],
                        [(3, third_answer), (2, last_row), (1, middle_row), (0, question[0])],
                    ),
                    self.cpu.chain(
                        [command, self.continued[k], reply],
                        [(2, long_answer), (1, last_row), (0, question[0])],
                    ),
                ]
                + [
                    self.cpu.chain(
                        [command, reply] + [wrap] * n,
                        [(i + 2, continuation) for i in range(n)]
                        + [(1, answer), (0, question[n + 1])],
                    )
                    for n in reversed(range(1, ROWS))
                ]
                # A one-line reply needs no edits between the two records.
                # Look ahead from the command, then expand the reply when
                # the cursor reaches it instead of rewinding across the text.
                + [
                    self.cpu.a.rule(command, question[1], ahead=[reply]),
                    self.cpu.a.rule(command, question[0]),
                    self.cpu.a.rule(reply, answer),
                ],
                self.cpu.vis(command, self.continued[k], self.third[k], self.outputs, wrap),
                tag="calt",
            )
        self.diagnostics(line, greater, col[2])
        self.cpu.a.add(
            [
                self.cpu.a.rule(
                    self.width,
                    self.cpu.multi({self.width: [skip, skip, self.width]}, tag=None),
                    back=[self.divider, self.third[0]],
                ),
                self.cpu.a.rule(
                    self.width,
                    self.cpu.multi({self.width: [skip, self.width]}, tag=None),
                    back=[self.divider, self.continued[0]],
                ),
            ],
            self.cpu.vis(self.divider, self.continued[0], self.third[0]),
            tag="calt",
        )
        self.cpu.multi(
            {
                self.live: [line, dollar],
                self.continued[0]: [line],
                self.third[0]: [line],
                empty: [skip],
            },
            tag="calt",
        )
        self.place_rows(col, line)

    def diagnostics(self, line: str, greater: str, column: str) -> None:
        """Display the CPU status just before the live prompt or end of input."""
        statuses = ["waiting", "full", "watchdog", "errorB", "invalid", "more", "paused"]
        self.cpu.output_colors.update(dict.fromkeys(statuses, Color.ERROR))
        self.cpu.output_colors["paused"] = Color.SEPARATOR
        targets = [self.live, self.divider]
        self.cpu.a.add(
            [
                self.cpu.a.rule(
                    self.width,
                    self.cpu.multi({self.width: [self.skip, self.width]}, tag=None),
                    back=[statuses],
                )
            ],
            statuses,
            tag="calt",
        )
        self.cpu.a.add(
            [
                self.cpu.a.rule(
                    targets,
                    self.cpu.multi(
                        {v: [line, greater, column, self.ink(error), v] for v in targets}, tag=None
                    ),
                    back=[error],
                )
                for error in statuses
            ],
            self.cpu.vis(statuses, targets),
            tag="calt",
        )
        self.cpu.sub(dict.fromkeys(statuses, self.cpu.g("tty.status")), tag="calt")

    def place_rows(self, col: dict[int, str], line: str) -> None:
        """Number the two streams independently, keeping the last screenful."""
        skip = self.skip
        markers = [skip, line]
        self.cpu.a.add(
            [
                self.cpu.a.rule(
                    markers, self.cpu.const(markers, self.clipped), ahead=[markers] * ROWS
                )
            ],
            self.cpu.vis(markers, self.divider),
            tag="calt",
        )
        payload = self.cpu.vis(col, self.inks, self.cursor, self.cursor_after)
        self.cpu.a.add(
            [self.cpu.a.rule(payload, self.cpu.const(payload, self.clipped), back=[self.clipped])],
            self.cpu.vis(payload, self.clipped, line, self.divider),
            tag="calt",
        )
        rows = self.cpu.field("tty.row", range(ROWS))
        spaces = self.cpu.field("tty.space", range(ROWS))

        def advance(i: int) -> int:
            return self.cpu.sub({line: rows[i], skip: spaces[i]})

        self.cpu.a.add(
            [
                self.cpu.a.rule(markers, advance(i + 1), back=[[rows[i], spaces[i]]])
                for i in range(ROWS - 1)
            ]
            + [self.cpu.a.rule(markers, advance(0))],
            self.cpu.vis(markers, rows, spaces, self.divider),
            tag="calt",
        )
        # Promote column tokens into GPOS bases. Each cell sees the previous
        # base across the intervening ink, including all parts of a bitmap.
        self.cpu.sub({v: self.cells[r, 0] for r, v in rows.items()}, tag="calt")
        self.cpu.a.add(
            [
                self.cpu.a.rule(
                    self.cpu.vals(col),
                    self.cpu.sub({v: self.cells[r, i] for i, v in col.items()}),
                    back=[[self.cells[r, j] for j in range(COLUMNS)]],
                )
                for r in range(ROWS)
            ],
            self.cpu.vals(col),
            tag="calt",
        )

    def position(self, font: TTFont) -> BaseTable:
        """Attach terminal ink to cell coordinates with a GPOS mark-to-base lookup."""
        origin = buildAnchor(0, 0)
        marks = dict.fromkeys((*self.inks.values(), self.cursor, self.cursor_after), (0, origin))
        bases = {
            glyph: {0: buildAnchor(column * ADVANCE, -row * LEADING)}
            for (row, column), glyph in self.cells.items()
        }
        subtable = buildMarkBasePosSubtable(marks, bases, font.getReverseGlyphMap())
        return cast(BaseTable, buildLookup([subtable], table="GPOS"))
