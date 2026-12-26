"""Position terminal glyphs in a fixed two-dimensional grid."""

from types import ModuleType

from fontTools.otlLib.builder import buildAnchor, buildLookup, buildMarkBasePosSubtable
from fontTools.ttLib import TTFont

from ..font.color import Color
from ..font.outlines import ADVANCE

COLUMNS = 48
ROWS = 16
LEADING = 1300


class Terminal:
    """Attach zero-advance ink to an invisible coordinate-bearing base."""

    def __init__(self, cpu: ModuleType) -> None:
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
        c = self.cpu
        a = c.a
        history = range(1, ROWS // 2)
        self.inputs = c.field("lineInput", history)
        self.outputs = c.field("lineOutput", history)
        self.live = c.g("lineLive")
        delim, boundary = c.used[0], c.record_start
        start = [c.lit, delim]
        a.add(
            [
                a.rule(
                    start,
                    c.multi({v: [v, self.inputs[k]] for v in start}, tag=None),
                    ahead=[delim] * k + [c.outmark] + [boundary] * k,
                )
                for k in history
            ],
            c.vis(start, c.outmark, boundary),
        )
        # Only a process waiting for input needs a live prompt. A halted
        # shell leaves its last command visible and ignores the remaining FIFO.
        waiting = [c.end, c.otherpc[c.end]]
        candidate = c.g("lineCandidate")
        a.add(
            [
                c.chain([start], [], ahead=[delim]),
                a.rule(start, c.multi({v: [v, candidate] for v in start}, tag=None)),
            ],
            c.vis(start),
        )
        a.add(
            [a.rule(candidate, c.const(candidate, self.live), back=[waiting])],
            c.vis(candidate, waiting),
        )
        a.add(
            [
                a.rule(
                    boundary,
                    c.const(boundary, self.outputs[k]),
                    ahead=[boundary] * (k - 1) + [c.limit],
                )
                for k in history
            ],
            c.vis(boundary, c.limit),
        )

    def layout(self, output: dict[str, str], separator: str, glyphs) -> None:
        """Project the two logical streams onto one screen in the calt feature."""
        c = self.cpu
        a = c.a
        hidden, slot = c.g("tty.hidden"), c.g("tty.slot")
        dollar = c.g("dollar", c.PROMPT, ADVANCE, internal=False)
        greater = c.g("greater", ">", ADVANCE, internal=False)
        c.input_colors[dollar] = Color.SUCCESS
        c.input_colors[greater] = Color.SEPARATOR
        # A live row takes the place of the last delimiter. On power-off,
        # keep the original one-line input exactly as it was typed.
        starts = c.vis(self.inputs, self.outputs, self.live)
        wrap = c.g("tty.wrap")
        a.add(
            [
                c.chain(["prompt"], [], back=[c.powered_off]),
                a.rule("prompt", c.const("prompt", hidden)),
                a.rule("divider", c.const("divider", self.divider)),
            ],
            [c.powered_off],
            tag="calt",
        )

        # No payload glyph advances the pen. A bitmap is sixteen fragments
        # with a single slot; hex words use two slots per byte.
        sources = {
            output[v] for v in c.vis(c.inp, c.shown, c.missing_char, *c.shown_roles.values())
        }
        sources.update(c.input_colors)
        sources.update(("input_gap", "calc_gap"))
        sources.difference_update([separator, dollar, greater])
        data = {v: [slot, self.ink(v)] for v in sorted(sources)}
        data[self.padding] = [slot]
        digits = {}
        for digit in "0123456789ABCDEF":
            name = c.g(f"hex_digit{ord(digit)}", digit, ADVANCE, internal=False)
            c.output_colors[name] = Color.NUMBER
            digits[digit] = self.ink(name)
        for n, v in c.hexout.items():
            hi, lo = f"{n:02X}"
            data[output[v]] = [slot, digits[hi], slot, digits[lo]]
        for i, part in enumerate(c.bitmap_parts):
            for name in part.values():
                data[name] = ([slot] if i == 0 else []) + [self.ink(name)]
        data.update(glyphs.terminal_data(self, slot))
        # Both streams are unmarked in the original display. Convert only
        # after a terminal marker so normal text still shapes normally.
        delimiters = [separator, "separator"]
        active = c.vis(starts, slot, wrap)
        context = c.vis(active, hidden, self.divider, c.term)
        newline = c.multi({"separator": [wrap, self.ink(greater)]}, tag=None)
        a.add(
            [
                # A program may print several results in one command.
                a.rule("separator", newline, back=[active], ahead=[[*data, "separator", c.term]]),
                # An explicit empty output line differs from a silent program.
                a.rule("separator", c.const("separator", c.term), back=[c.vals(self.outputs)]),
                a.rule(delimiters, c.const(delimiters, hidden), back=[context]),
                a.rule(data, c.multi(data, tag=None), back=[active]),
                a.rule(data, c.const(data.keys(), hidden), back=[[hidden, self.divider]]),
            ],
            context,
            tag="calt",
        )
        # Reserve a fixed width for the whole terminal. Include the live
        # prompt in the output row count, even when there is no reply.
        a.add(
            [
                a.rule(
                    c.limit,
                    c.multi({c.limit: [self.skip, self.width]}, tag=None),
                    back=[self.divider, self.live],
                ),
                a.rule(c.limit, c.const(c.limit, self.width), back=[self.divider]),
            ],
            c.vis(self.divider, self.live, c.limit),
            tag="calt",
        )
        columns = self.columns(slot, wrap)
        self.pair_rows(columns, wrap, self.ink(dollar), self.ink(greater))

    def columns(self, slot: str, wrap: str) -> dict[int, str]:
        """Leave two columns for the prompt, then wrap long replies."""
        c = self.cpu
        a = c.a
        col = c.field("tty.col", range(2, COLUMNS))
        headers = c.vis(self.inputs, self.outputs, self.live, wrap)
        number = [
            a.rule(slot, c.const(slot, col[i + 1]), back=[col[i]]) for i in range(2, COLUMNS - 1)
        ]
        a.add(
            [
                *number,
                a.rule(slot, c.multi({slot: [wrap, col[2]]}, tag=None), back=[col[COLUMNS - 1]]),
                a.rule(slot, c.const(slot, col[2]), back=[headers]),
            ],
            c.vis(slot, col, headers),
            tag="calt",
        )

        # A streamed QR argument can extend onto a second input row.
        # Use the highlighted command letters to distinguish it from text
        # in a normal, RAM-buffered command.
        self.continued = c.field("tty.continued", [0, *self.inputs])
        q, r = (self.inks[f"command_{ord(ch)}"] for ch in "qr")
        a.add(
            [
                a.rule(wrap, c.const(wrap, self.continued[k]), back=[r, q, header])
                for k, header in {0: self.live, **self.inputs}.items()
            ],
            c.vis(headers, q, r),
            tag="calt",
        )
        # Clip any further input so it cannot overwrite its answer.
        a.add(
            [
                a.rule(
                    wrap,
                    c.const(wrap, self.clipped),
                    back=[c.vis(self.inputs, self.live, self.continued, self.clipped)],
                )
            ],
            c.vis(headers, self.continued, self.clipped),
            tag="calt",
        )
        # A single program can itself print more than a screen of lines.
        a.add(
            [a.rule(wrap, c.const(wrap, self.clipped), ahead=[wrap] * (ROWS - 1))],
            c.vis(wrap, self.outputs),
            tag="calt",
        )
        return col

    def pair_rows(self, col: dict[int, str], wrap: str, dollar: str, greater: str) -> None:
        """Reserve matching rows on the input and output sides of the divider."""
        c = self.cpu
        a = c.a
        line, skip = c.g("tty.line"), self.skip
        empty = c.g("tty.empty")
        a.add(
            [
                c.chain([c.vals(self.outputs)], [], ahead=[[col[2], c.term, wrap]]),
                a.rule(c.vals(self.outputs), c.const(self.outputs, empty)),
            ],
            c.vis(self.outputs, col, wrap, c.term),
            tag="calt",
        )
        # Claim replies from oldest to newest. Each unclaimed reply stops
        # the previous one from claiming its continuation rows.
        question = [
            c.multi({v: [line, dollar] + [skip] * n for v in self.inputs.values()}, tag=None)
            for n in range(ROWS + 1)
        ]
        answer = c.multi({v: [skip, line, greater] for v in self.outputs.values()}, tag=None)
        long_answer = c.multi(
            {v: [skip, skip, line, greater] for v in self.outputs.values()}, tag=None
        )
        second_row = c.multi({v: [line, skip] for v in self.continued.values()}, tag=None)
        continuation = c.const(wrap, line)
        for k in reversed(self.inputs):
            command, reply = self.inputs[k], self.outputs[k]
            a.add(
                [
                    # A completed QR command has a single OK or ERR reply.
                    c.chain(
                        [command, self.continued[k], reply],
                        [(2, long_answer), (1, second_row), (0, question[0])],
                    ),
                ]
                + [
                    c.chain(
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
                    a.rule(command, question[1], ahead=[reply]),
                    a.rule(command, question[0]),
                    a.rule(reply, answer),
                ],
                c.vis(command, self.continued[k], self.outputs, wrap),
                tag="calt",
            )
        self.diagnostics(line, greater, col[2])
        a.add(
            [
                a.rule(
                    self.width,
                    c.multi({self.width: [skip, self.width]}, tag=None),
                    back=[self.divider, self.continued[0]],
                )
            ],
            c.vis(self.divider, self.continued[0]),
            tag="calt",
        )
        c.multi({self.live: [line, dollar], self.continued[0]: [line], empty: [skip]}, tag="calt")
        self.place_rows(col, line)

    def diagnostics(self, line: str, greater: str, column: str) -> None:
        """Display the CPU status just before the live prompt or end of input."""
        c = self.cpu
        statuses = ["waiting", "full", "watchdog", "errorB", "invalid", "more", "paused"]
        c.output_colors.update(dict.fromkeys(statuses, Color.ERROR))
        c.output_colors["paused"] = Color.SEPARATOR
        targets = [self.live, self.divider]
        c.a.add(
            [
                c.a.rule(
                    self.width,
                    c.multi({self.width: [self.skip, self.width]}, tag=None),
                    back=[statuses],
                )
            ],
            statuses,
            tag="calt",
        )
        c.a.add(
            [
                c.a.rule(
                    targets,
                    c.multi(
                        {v: [line, greater, column, self.ink(error), v] for v in targets}, tag=None
                    ),
                    back=[error],
                )
                for error in statuses
            ],
            c.vis(statuses, targets),
            tag="calt",
        )
        c.sub(dict.fromkeys(statuses, c.g("tty.status")), tag="calt")

    def place_rows(self, col: dict[int, str], line: str) -> None:
        """Number the two streams independently, keeping the last screenful."""
        c = self.cpu
        a = c.a
        skip = self.skip
        markers = [skip, line]
        a.add(
            [a.rule(markers, c.const(markers, self.clipped), ahead=[markers] * ROWS)],
            c.vis(markers, self.divider),
            tag="calt",
        )
        payload = c.vis(col, self.inks)
        a.add(
            [a.rule(payload, c.const(payload, self.clipped), back=[self.clipped])],
            c.vis(payload, self.clipped, line, self.divider),
            tag="calt",
        )
        rows = c.field("tty.row", range(ROWS))
        spaces = c.field("tty.space", range(ROWS))

        def advance(i):
            return c.sub({line: rows[i], skip: spaces[i]})

        a.add(
            [a.rule(markers, advance(i + 1), back=[[rows[i], spaces[i]]]) for i in range(ROWS - 1)]
            + [a.rule(markers, advance(0))],
            c.vis(markers, rows, spaces, self.divider),
            tag="calt",
        )
        # Promote column tokens into GPOS bases. Each cell sees the previous
        # base across the intervening ink, including all parts of a bitmap.
        c.sub({v: self.cells[r, 0] for r, v in rows.items()}, tag="calt")
        a.add(
            [
                a.rule(
                    c.vals(col),
                    c.sub({v: self.cells[r, i] for i, v in col.items()}),
                    back=[[self.cells[r, j] for j in range(COLUMNS)]],
                )
                for r in range(ROWS)
            ],
            c.vals(col),
            tag="calt",
        )

    def position(self, font: TTFont):
        """Attach terminal ink to cell coordinates with a GPOS mark-to-base lookup."""
        origin = buildAnchor(0, 0)
        marks = {name: (0, origin) for name in self.inks.values()}
        bases = {
            glyph: {0: buildAnchor(column * ADVANCE, -row * LEADING)}
            for (row, column), glyph in self.cells.items()
        }
        subtable = buildMarkBasePosSubtable(marks, bases, font.getReverseGlyphMap())
        return buildLookup([subtable], table="GPOS")
