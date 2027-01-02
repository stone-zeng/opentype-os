"""Position terminal glyphs in a fixed two-dimensional grid."""

from itertools import chain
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

COLUMNS = 32
DEBUG_COLUMNS = 48
ROWS = 24
COMPACT_ROWS = 16
LEADING = 1300
VGA_TOP_SHIFT = -(256 * 50 + 2 * LEADING)


class Terminal:
    """Attach zero-advance ink to an invisible coordinate-bearing base."""

    def __init__(self, cpu: NativeMachine) -> None:
        self.cpu = cpu
        self.cells = {
            (row, column): cpu.g(f"tty.cell.{row}.{column}", internal=False)
            for row in range(ROWS)
            for column in range(DEBUG_COLUMNS)
        }
        self.vcells = {
            (row, column): cpu.g(f"tty.vcell.{row}.{column}", internal=False)
            for row in range(ROWS)
            for column in range(DEBUG_COLUMNS)
        }
        self.inks: dict[str, str] = {}
        self.divider = cpu.g("tty.divide")
        self.skip = cpu.g("tty.skip")
        self.padding = cpu.g("tty.pad", width=ADVANCE, internal=False)
        self.clipped = cpu.g("tty.clipped")
        self.width = cpu.g("tty.width", width=COLUMNS * ADVANCE, internal=False)
        self.width_48 = cpu.g("tty.width.48", width=DEBUG_COLUMNS * ADVANCE, internal=False)
        self.debug_width = cpu.g("tty.debug_width", width=DEBUG_COLUMNS * ADVANCE, internal=False)
        self.cursor = cpu.g("tty.cursor")
        self.cursor_after = cpu.g("tty.cursor_after")
        self.semi = cpu.g("tty.semi")
        self.semi_empty = cpu.g("tty.semi_empty")
        # Reuse free transfer lanes for calt-only temporaries to conserve glyph IDs.
        lanes = cpu.shared_scratch_lanes()
        alloc = iter(chain(lanes[10].values(), lanes[9].values()))
        self.col = {i: next(alloc) for i in range(2, DEBUG_COLUMNS)}
        self.raw_col = {i: next(alloc) for i in range(DEBUG_COLUMNS)}
        self.rows = {i: next(alloc) for i in range(ROWS)}
        self.spaces = {i: next(alloc) for i in range(ROWS)}
        self.tail1 = {i: next(alloc) for i in range(1, ROWS + 1)}
        self.tail2 = {i: next(alloc) for i in range(1, ROWS + 1)}
        self.tail3 = {i: next(alloc) for i in range(1, ROWS + 1)}
        self.cont = {i: next(alloc) for i in range(1, 4)}
        self.live_cont = {i: next(alloc) for i in range(1, 4)}
        self.nonempty = {i: next(alloc) for i in range(1, ROWS + 1)}
        # Reuse rows/spaces slots (unused until place_rows) so Pass 2 performs
        # only 1->1 SingleSubsts and expands all skips in a single final pass.
        self.head_tag = {**self.rows, ROWS: next(alloc)}
        self.tail_tag = {**self.spaces, ROWS: next(alloc)}
        self.done_reply = {i: next(alloc) for i in range(4)}
        self.done_empty = {i: next(alloc) for i in range(4)}
        self.raw_start = next(alloc)
        self.raw_wrap = next(alloc)
        self.raw_slot = next(alloc)
        self.vga_flag = next(alloc)
        self.vga_active = next(alloc)

    def install_outlines(self, outlines: dict[str, Glyph]) -> None:
        """Both cursor positions share one underline. GPOS selects the column."""
        pen = TTGlyphPen(None)
        rectangle(pen, 40, -325, 560, -165)
        outlines[self.cursor] = outlines[self.cursor_after] = pen.glyph()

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
        history = range(1, ROWS + 1)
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

    def layout(
        self,
        output: dict[str, str],
        separator: str,
        glyphs: ColorGlyphs,
        active_screens: list[str],
    ) -> None:
        """Project the two logical streams onto one screen in the calt feature."""
        hidden, slot = self.cpu.g("tty.hidden"), self.cpu.g("tty.slot")
        dollar = self.cpu.g("dollar", self.cpu.PROMPT, ADVANCE, internal=False)
        greater = self.cpu.g("greater", ">", ADVANCE, internal=False)
        self.cpu.input_colors[dollar] = Color.SEPARATOR
        self.cpu.input_colors[greater] = Color.SEPARATOR
        # On power-off, keep the raw typed input wrapped at 32 (or 48) columns in calt
        # while leaving calt-off single-line text untouched.
        starts = self.cpu.vis(self.inputs, self.outputs, self.live)
        wrap = self.cpu.g("tty.wrap")
        # Emit a mark flag at the start of the terminal so ss11 can detect active
        # graphics ahead of tty.width without adding any base glyphs during calt.
        raw_prompt = self.cpu.multi(
            {"prompt": [self.vga_flag, self.raw_start, self.raw_slot, self.ink("prompt")]},
            tag=None,
        )
        normal_prompt = self.cpu.multi({"prompt": [self.vga_flag, hidden]}, tag=None)
        self.cpu.a.add(
            [
                self.cpu.a.rule("prompt", raw_prompt, back=[self.cpu.powered_off]),
                self.cpu.a.rule("prompt", normal_prompt),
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
        # On power-off, propagate raw_slot across every input glyph including ';'
        # so bye; wraps verbatim at 32 columns without affecting exit; or calt-off.
        raw_sources = (
            {output[v] for v in self.cpu.vis(self.cpu.inp)}
            | set(self.cpu.input_colors)
            | {"input_gap", "calc_gap", separator}
        )
        raw_sources.difference_update((dollar, greater))
        raw_data = {v: [self.raw_slot, self.ink(v)] for v in sorted(raw_sources)}
        # Both streams are unmarked in the original display. Convert only
        # after a terminal marker so normal text still shapes normally.
        delimiters = [separator, "separator"]
        active = self.cpu.vis(starts, slot, wrap)
        context = self.cpu.vis(active, hidden, self.divider, self.cpu.term, self.raw_slot)
        newline = self.cpu.multi({"separator": [wrap, self.ink(greater)]}, tag=None)
        end_semi = self.cpu.multi({separator: [self.semi, hidden]}, tag=None)
        empty_semi = self.cpu.multi({separator: [slot, self.semi_empty]}, tag=None)
        self.cpu.a.add(
            [
                self.cpu.a.rule(raw_data, self.cpu.multi(raw_data, tag=None), back=[self.raw_slot]),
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
                # Keep trailing ';' zero-slot so 30-char commands never wrap;
                # give empty commands a single slot at col 2 under the cursor.
                self.cpu.a.rule(separator, end_semi, back=[slot]),
                self.cpu.a.rule(separator, empty_semi, back=[self.cpu.vals(self.inputs)]),
                self.cpu.a.rule(delimiters, self.cpu.const(delimiters, hidden), back=[context]),
                self.cpu.a.rule(data, self.cpu.multi(data, tag=None), back=[active]),
                self.cpu.a.rule(
                    data, self.cpu.const(data.keys(), hidden), back=[[hidden, self.divider]]
                ),
            ],
            context,
            tag="calt",
        )
        self.cpu.sub({self.raw_slot: slot}, tag="calt")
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
                    self.cpu.limit,
                    self.cpu.const(self.cpu.limit, self.width),
                    back=[[self.divider, self.raw_start]],
                ),
            ],
            self.cpu.vis(self.divider, self.live, self.raw_start, self.cpu.limit),
            tag="calt",
        )
        self.place_cursor(starts, slot, hidden)
        self.columns(slot, wrap, hidden)
        self.pair_rows(wrap, self.ink(dollar), self.ink(greater), active_screens)
        # Allow monochrome clients to blink the positioned cursor without COLR/CPAL.
        self.cpu.sub({self.cursor: hidden, self.cursor_after: hidden}, tag="cv01")

    def finalize(self, video_tails: tuple[str, str, str]) -> None:
        """Tag graphics tails and drop layout flags after display scanout completes."""
        tail, tail_32, tail_48 = video_tails
        self.cpu.multi(
            {tail: [tail_32], self.vga_flag: [], self.vga_active: []},
            tag="calt",
        )
        self.cpu.sub({self.width: self.width_48, tail_32: tail_48}, tag="ss13")

    def place_cursor(self, starts: list[str], slot: str, hidden: str) -> None:
        """Place a CMD-style underline cursor for explicit U+034F or the live end."""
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
        cursor_starts = [*starts, self.raw_start]
        cursor_ends = [hidden, self.divider, self.width]
        # Retire dead VM/storage glyphs alongside hidden before pair_rows so
        # long sessions stay well below HarfBuzz's buffer expansion limit.
        self.retire = [
            hidden,
            self.cpu.blank,
            self.cpu.more_output,
            self.cpu.page,
            self.cpu.disk_end,
            self.cpu.unused,
            *self.cpu.ram.values(),
        ]
        drop_caret = self.drop_hidden = self.cpu.multi(
            {g: [] for g in (caret, *self.retire)}, tag=None
        )
        # Firefox can discard a lone U+034F cluster before ';'. Expand the
        # target itself so the underline shares its cluster, even when a
        # trailing semicolon has no slot of its own.
        targets = {slot: [slot, self.cursor], self.semi: [self.semi, self.cursor_after]}
        mark_target = self.cpu.multi(targets, tag=None)
        end_cursor = self.cpu.const(caret, self.cursor_after)
        empty_cursor = self.cpu.multi({caret: [slot, self.cursor]}, tag=None)
        self.cpu.a.add(
            [
                self.cpu.chain(
                    [caret, targets],
                    [(1, mark_target), (0, drop_caret)],
                    back=[[*cursor_starts, slot]],
                ),
                self.cpu.a.rule(caret, end_cursor, back=[slot], ahead=[cursor_ends]),
                self.cpu.a.rule(caret, empty_cursor, back=[starts], ahead=[cursor_ends]),
                self.cpu.a.rule(caret, drop_caret),
            ],
            self.cpu.vis(caret, targets.keys(), cursor_starts, cursor_ends),
            tag="calt",
        )

    def columns(self, slot: str, wrap: str, hidden: str) -> None:
        """Leave two columns for the prompt, then wrap long lines universally."""
        col, raw_col = self.col, self.raw_col
        headers = self.cpu.vis(self.inputs, self.outputs, self.live, wrap)
        raw_headers = [self.raw_start, self.raw_wrap]
        for width, tag in ((DEBUG_COLUMNS, "ss13"), (COLUMNS, "calt")):
            number = [
                self.cpu.a.rule(slot, self.cpu.const(slot, col[i + 1]), back=[col[i]])
                for i in range(2, width - 1)
            ] + [
                self.cpu.a.rule(slot, self.cpu.const(slot, raw_col[i + 1]), back=[raw_col[i]])
                for i in range(width - 1)
            ]
            self.cpu.a.add(
                [
                    *number,
                    self.cpu.a.rule(
                        slot,
                        self.cpu.multi({slot: [wrap, col[2]]}, tag=None),
                        back=[col[width - 1]],
                    ),
                    self.cpu.a.rule(
                        slot,
                        self.cpu.multi({slot: [self.raw_wrap, raw_col[0]]}, tag=None),
                        back=[raw_col[width - 1]],
                    ),
                    self.cpu.a.rule(slot, self.cpu.const(slot, col[2]), back=[headers]),
                    self.cpu.a.rule(slot, self.cpu.const(slot, raw_col[0]), back=[raw_headers]),
                ],
                self.cpu.vis(slot, col, raw_col, headers, raw_headers),
                tag=tag,
            )

        # Wrap every input command across up to 4 lines (120 chars), clipping
        # any 5th+ line so input cannot overrun its reply area.
        cont, live_cont = self.cont, self.live_cont
        self.cpu.a.add(
            [
                self.cpu.a.rule(wrap, self.cpu.const(wrap, live_cont[1]), back=[self.live]),
                self.cpu.a.rule(wrap, self.cpu.const(wrap, live_cont[2]), back=[live_cont[1]]),
                self.cpu.a.rule(wrap, self.cpu.const(wrap, live_cont[3]), back=[live_cont[2]]),
                self.cpu.a.rule(
                    wrap, self.cpu.const(wrap, cont[1]), back=[self.cpu.vals(self.inputs)]
                ),
                self.cpu.a.rule(wrap, self.cpu.const(wrap, cont[2]), back=[cont[1]]),
                self.cpu.a.rule(wrap, self.cpu.const(wrap, cont[3]), back=[cont[2]]),
                self.cpu.a.rule(
                    wrap,
                    self.cpu.const(wrap, self.clipped),
                    back=[[live_cont[3], cont[3], self.clipped]],
                ),
                # A single program can itself print more than a screen of lines.
                self.cpu.a.rule(
                    wrap, self.cpu.const(wrap, self.clipped), ahead=[wrap] * (ROWS - 1)
                ),
                # Delete retired hidden and dead VM glyphs before pair_rows and
                # place_rows to reduce HarfBuzz peak buffer expansion and ops.
                self.cpu.a.rule(self.retire, self.drop_hidden),
            ],
            self.cpu.vis(headers, cont, live_cont, self.clipped, self.retire),
            tag="calt",
        )

    def pair_rows(self, wrap: str, dollar: str, greater: str, active_screens: list[str]) -> None:
        """Reserve matching rows orthogonally across 1–4 input and 0–24 output lines."""
        line, skip = self.cpu.g("tty.line"), self.skip
        col, cont, live_cont = self.col, self.cont, self.live_cont
        tail1, tail2, tail3 = self.tail1, self.tail2, self.tail3
        nonempty = self.nonempty
        # Promote non-empty outputs (including explicit empty echo lines) in place
        # so Pass 2 avoids an extra mark glyph and its deletion lookup record.
        mark_output = self.cpu.sub({v: nonempty[k] for k, v in self.outputs.items()})
        self.cpu.a.add(
            [
                self.cpu.a.rule(
                    self.cpu.vals(self.outputs),
                    mark_output,
                    ahead=[[col[2], self.cpu.term, wrap]],
                )
            ],
            self.cpu.vis(self.outputs, col, wrap, self.cpu.term),
            tag="calt",
        )
        # Pass 1: collapse each multi-line input command to its header line
        # plus its final continuation tag encoding how many extra rows it uses.
        start_input = self.cpu.multi({v: [line, dollar] for v in self.inputs.values()}, tag=None)
        cont_line = self.cpu.const(cont, line)
        tail_actions = {
            (k, m): self.cpu.const(cont[m], tail[k])
            for m, tail in ((1, tail1), (2, tail2), (3, tail3))
            for k in self.inputs
        }
        self.cpu.a.add(
            [
                self.cpu.chain(
                    [self.inputs[k], cont[1], cont[2], cont[3]],
                    [
                        (3, tail_actions[k, 3]),
                        (2, cont_line),
                        (1, cont_line),
                        (0, start_input),
                    ],
                )
                for k in self.inputs
            ]
            + [
                self.cpu.chain(
                    [self.inputs[k], cont[1], cont[2]],
                    [(2, tail_actions[k, 2]), (1, cont_line), (0, start_input)],
                )
                for k in self.inputs
            ]
            + [
                self.cpu.chain(
                    [self.inputs[k], cont[1]],
                    [(1, tail_actions[k, 1]), (0, start_input)],
                )
                for k in self.inputs
            ],
            self.cpu.vis(self.inputs, cont, self.live, self.divider),
            tag="calt",
        )
        # Pass 2: claim replies from oldest to newest using 1->1 SingleSubst tags
        # so HarfBuzz never shifts/expands the buffer inside the 24-pass loop.
        head_tag, tail_tag = self.head_tag, self.tail_tag
        done_reply, done_empty = self.done_reply, self.done_empty
        head_skip = [
            self.cpu.sub(
                dict.fromkeys(self.inputs.values(), head_tag[n])
                | dict.fromkeys(self.cpu.vis(tail1, tail2, tail3), tail_tag[n])
            )
            for n in range(ROWS + 1)
        ]
        answers = [self.cpu.const(nonempty.values(), done_reply[m]) for m in range(4)]
        empty_replies = [self.cpu.const(self.outputs.values(), done_empty[m]) for m in range(4)]
        continuation = self.cpu.const(wrap, line)
        for k in reversed(self.inputs):
            command, reply, active_reply = self.inputs[k], self.outputs[k], nonempty[k]
            tails = (tail1[k], tail2[k], tail3[k])
            next_boundary = [self.outputs[k - 1], nonempty[k - 1]] if k > 1 else [self.width]
            self.cpu.a.add(
                [
                    # Single-line commands never rewind across the buffer: peek
                    # ahead to size the input skip, then consume the reply and
                    # its wrapped rows linearly as the cursor passes divider.
                    self.cpu.a.rule(
                        command,
                        head_skip[n + 1],
                        ahead=[self.divider, active_reply, *([wrap] * n), next_boundary],
                    )
                    for n in range(ROWS)
                ]
                + [
                    self.cpu.chain(
                        [tail, self.divider, active_reply],
                        [(0, head_skip[n + 1]), (2, answers[m])],
                        ahead=[*([wrap] * n), next_boundary],
                    )
                    for m, tail in enumerate(tails, 1)
                    for n in range(ROWS)
                ]
                + [
                    self.cpu.chain(
                        [tail, self.divider, reply],
                        [(0, head_skip[0]), (2, empty_replies[m])],
                    )
                    for m, tail in enumerate(tails, 1)
                ]
                + [
                    self.cpu.a.rule(command, head_skip[0]),
                    *[self.cpu.a.rule(tail, head_skip[0]) for tail in tails],
                    self.cpu.a.rule(active_reply, answers[0], back=[self.divider]),
                    self.cpu.a.rule(reply, empty_replies[0], back=[self.divider]),
                    self.cpu.a.rule(wrap, continuation, back=[self.divider]),
                ],
                self.cpu.vis(
                    command, *tails, self.divider, self.outputs, nonempty, wrap, self.width
                ),
                tag="calt",
            )
        status = self.diagnostics(line, greater, col[2])
        skips = {
            n: self.cpu.multi({self.width: [skip] * n + [self.width]}, tag=None)
            for n in range(1, 5)
        }
        # Merge status and live-continuation width skips into one lookup pass.
        self.cpu.a.add(
            [
                self.cpu.a.rule(self.width, skips[m + 1], back=[self.divider, live_cont[m], status])
                for m in (3, 2, 1)
            ]
            + [
                self.cpu.a.rule(self.width, skips[m], back=[self.divider, live_cont[m]])
                for m in (3, 2, 1)
            ]
            + [self.cpu.a.rule(self.width, skips[1], back=[self.divider, status])],
            self.cpu.vis(self.divider, live_cont, status),
            tag="calt",
        )
        self.cpu.multi(
            {
                **{v: [line, dollar] + [skip] * n for n, v in head_tag.items()},
                **{v: [line] + [skip] * n for n, v in tail_tag.items()},
                **{v: [skip] * (m + 1) + [line, greater] for m, v in done_reply.items()},
                **{v: [skip] * (m + 1) for m, v in done_empty.items()},
                self.live: [line, dollar],
                live_cont[1]: [line],
                live_cont[2]: [line],
                live_cont[3]: [line],
                **{key: [line] for key in self.cpu.vis(tail1, tail2, tail3)},
                self.raw_start: [line],
                self.raw_wrap: [line],
            },
            tag="calt",
        )
        self.place_rows(line, active_screens)

    def diagnostics(self, line: str, greater: str, column: str) -> str:
        """Display the CPU status just before the live prompt or end of input."""
        statuses = ["waiting", "full", "watchdog", "errorB", "invalid", "more", "paused"]
        status = self.cpu.g("tty.status")
        self.cpu.output_colors.update(dict.fromkeys(statuses, Color.ERROR))
        self.cpu.output_colors["paused"] = Color.SEPARATOR
        targets = [self.live, self.divider]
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
        self.cpu.sub(dict.fromkeys(statuses, status), tag="calt")
        return status

    def place_rows(self, line: str, active_screens: list[str]) -> None:
        """Number the two streams independently, keeping the last screenful."""
        skip = self.skip
        col, raw_col, rows, spaces = self.col, self.raw_col, self.rows, self.spaces
        markers = [skip, line]
        self.cpu.a.add(
            [
                self.cpu.a.rule(
                    markers, self.cpu.const(markers, self.clipped), ahead=[markers] * COMPACT_ROWS
                )
            ],
            self.cpu.vis(markers, self.divider),
            tag="ss12",
        )
        self.cpu.a.add(
            [
                self.cpu.a.rule(
                    markers, self.cpu.const(markers, self.clipped), ahead=[markers] * ROWS
                )
            ],
            self.cpu.vis(markers, self.divider),
            tag="calt",
        )
        payload = self.cpu.vis(
            col, raw_col, self.inks, self.cursor, self.cursor_after, self.semi, self.semi_empty
        )
        self.cpu.a.add(
            [self.cpu.a.rule(payload, self.cpu.const(payload, self.clipped), back=[self.clipped])],
            self.cpu.vis(payload, self.clipped, line, self.divider),
            tag="calt",
        )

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
        # Under ss11, detect active graphics ahead of tty.width before cell bases
        # exist so VGA-off sessions (voff/cls/bye) automatically stay at y = 0.
        self.cpu.a.add(
            [
                self.cpu.a.rule(
                    self.vga_flag,
                    self.cpu.const(self.vga_flag, self.vga_active),
                    ahead=[self.width, active_screens],
                )
            ],
            self.cpu.vis(self.vga_flag, active_screens),
            tag="ss11",
        )
        # Promote column tokens into GPOS bases and delete retired scratch space marks.
        self.cpu.multi(
            {v: [self.cells[r, 0]] for r, v in rows.items()} | {v: [] for v in spaces.values()},
            tag="calt",
        )
        all_cols = self.cpu.vis(col, raw_col)
        self.cpu.a.add(
            [
                self.cpu.a.rule(
                    all_cols,
                    self.cpu.sub(
                        {v: self.cells[r, i] for i, v in col.items()}
                        | {v: self.cells[r, i] for i, v in raw_col.items()}
                    ),
                    back=[[self.cells[r, j] for j in range(DEBUG_COLUMNS)]],
                )
                for r in range(ROWS)
            ],
            all_cols,
            tag="calt",
        )
        # Under ss11 with active graphics, shift all terminal cell bases 1->1 to
        # their vertically offset counterparts in one linear pass (zero growth).
        all_cells = list(self.cells.values())
        all_vcells = list(self.vcells.values())
        self.cpu.a.add(
            [
                self.cpu.a.rule(
                    all_cells,
                    self.cpu.sub({self.cells[k]: self.vcells[k] for k in self.cells}),
                    back=[[self.vga_active, *all_vcells]],
                )
            ],
            [self.vga_active],
            tag="ss11",
        )

    def position(self, font: TTFont) -> BaseTable:
        """Attach terminal ink to cell coordinates with a GPOS mark-to-base lookup."""
        # Bias both base and mark Y anchors by +16,000 so shifted vcell anchors
        # down to y = -45,300 stay within signed 16-bit OpenType coordinates.
        bias = 16000
        origin = buildAnchor(0, bias)
        marks = dict.fromkeys((*self.inks.values(), self.cursor, self.semi_empty), (0, origin))
        marks[self.semi] = marks[self.cursor_after] = (0, buildAnchor(-ADVANCE, bias))
        bases = {
            glyph: {0: buildAnchor(column * ADVANCE, bias - row * LEADING)}
            for (row, column), glyph in self.cells.items()
        }
        bases.update(
            {
                glyph: {0: buildAnchor(column * ADVANCE, bias + VGA_TOP_SHIFT - row * LEADING)}
                for (row, column), glyph in self.vcells.items()
            }
        )
        subtable = buildMarkBasePosSubtable(marks, bases, font.getReverseGlyphMap())
        return cast(BaseTable, buildLookup([subtable], table="GPOS"))
