"""Lay out the address and a 32 by 10 HTML viewport with mark-to-base anchors."""

from typing import TYPE_CHECKING, cast

from fontTools.otlLib.builder import buildAnchor, buildLookup, buildMarkBasePosSubtable
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables.otBase import BaseTable

from src.display.browser import chrome, markup, text
from src.display.browser.art import Drawing
from src.display.browser.routes import INLINE
from src.display.browser.text import ADDRESS, ADDRESS_X, COLUMNS, LEADING, PITCH, ROWS, STEP

if TYPE_CHECKING:
    from src.display.framebuffer import Framebuffer


class Layout:
    def __init__(self, video: Framebuffer) -> None:
        self.video, self.c, self.web = video, video.cpu, video.browser
        self.fields, self.controls = text.install(video)
        self.address = [self.c.g(f"web.bar.{i}", internal=False) for i in range(ADDRESS)]
        self.tab_bases = [
            self.c.g(f"web.tabBase.{i}", internal=False) for i in range(chrome.TAB_COUNT)
        ]
        self.cells = [
            [self.c.g(f"web.cell.{r}.{i}", internal=False) for i in range(COLUMNS)]
            for r in range(ROWS)
        ]
        self.slot, self.block, self.line, self.bar, self.cut = (
            self.c.g("web." + k) for k in ("slot", "block", "line", "bar", "clip")
        )
        self.ink = self.c.vis(
            self.controls, *(v for k, v in self.fields.items() if k not in ("code", "button"))
        )

    def split(self) -> None:
        """Retain source spelling for addresses, and only send page bodies to HTML."""
        c, web = self.c, self.web
        glyphs = c.vals(web.data)
        # The router has already recognized the case-insensitive MIME or
        # html: prefix. Remove just those bytes, leaving case in the markup.
        remove = c.multi({g: [] for g in glyphs}, tag=None)
        c.a.add(
            [
                c.chain(
                    [web.pages[mode]] + [glyphs] * len(prefix),
                    [(i, remove) for i in range(len(prefix), 0, -1)],
                )
                for mode, prefix in INLINE.items()
                if prefix
            ],
        )

        # Files already carry a separator between the name and content.
        # Give an inline page a synthetic address before its first byte.
        def header(page: str, value: str) -> list[str]:
            return [web.pages[page], *(web.data[ord(ch)] for ch in value)]

        c.multi(
            {web.pages[k]: [*header(k, "about:srcdoc"), web.body] for k in INLINE}
            | {web.pages[k]: header(k, "file://") for k in ("file", "directory", "absent")}
        )
        address = self.fields["address"]
        c.a.add(
            [c.a.rule(glyphs, c.move(web.data, address), back=[c.vis(web.pages, address)])],
            c.vis(web.pages, address, web.body, web.data),
        )

    def flow(self, tags: dict[str, str]) -> None:
        """Create one slot per cell. Borders, bullets and rules occupy real cells."""
        cells = self.controls
        slot, block = self.slot, self.block
        expand = {g: [slot, g] for g in self.ink}
        expand.update({g: [self.bar, g] for g in self.fields["address"].values()})
        expand.update({g: [] for g in tags.values()})
        for k in (*markup.BLOCK, "blockEnd"):
            expand[tags[k]] = [block]
        expand[tags["br"]] = [self.line]
        expand[tags["hr"]] = [block, slot, cells["rule"], block]
        expand[tags["li"]] = [block, slot, slot, cells["bullet"], slot]
        expand[tags["input"]] = [
            slot,
            cells["input.left"],
            *([slot, cells["input.mid"]] * 6),
            slot,
            cells["input.right"],
        ]
        for kind, font in (("button", "b"), ("code", "text")):
            expand[tags[kind]] = [slot, cells[kind + ".left"]]
            expand[tags[kind + "End"]] = [slot, cells[kind + ".right"]]
            for n, g in self.fields[kind].items():
                expand[g] = [slot, cells[kind + ".mid"], self.fields[font][n]]
        expand[self.web.body] = [self.line]
        self.c.multi(expand)

    def grid(self) -> list[str]:
        """Walk columns, then rows. Empty block boundaries coalesce, explicit breaks do not."""
        c, slot, block = self.c, self.slot, self.block
        line, cut, bar = self.line, self.cut, self.bar
        cols = {i: self.video.transfer[7][i] for i in range(COLUMNS)}
        rows = {i: self.video.transfer[8][i] for i in range(ROWS)}
        wrap = c.multi({slot: [line, cols[0]]}, tag=None)
        overflow = c.multi({bar: [text.ellipsis(self.video), cut]}, tag=None)
        c.a.add(
            [
                *[
                    c.a.rule(bar, c.const(bar, glyph), back=[previous])
                    for previous, glyph in zip(self.address[:-1], self.address[1:], strict=True)
                ],
                c.a.rule(bar, overflow, back=[self.address[-1]]),
                c.a.rule(bar, c.const(bar, cut), back=[cut]),
                c.a.rule(bar, c.const(bar, self.address[0])),
                c.a.rule(block, c.multi({block: []}, tag=None), back=[line]),
                c.a.rule(block, c.const(block, line)),
                c.a.rule(slot, c.const(slot, cols[0]), back=[line]),
                *[
                    c.a.rule(slot, c.const(slot, cols[i + 1]), back=[cols[i]])
                    for i in range(COLUMNS - 1)
                ],
                c.a.rule(slot, wrap, back=[cols[COLUMNS - 1]]),
            ],
            c.vis(bar, block, line, slot, cols, cut),
        )
        c.a.add(
            [
                *[
                    c.a.rule(line, c.const(line, rows.get(i + 1, cut)), back=[g])
                    for i, g in rows.items()
                ],
                c.a.rule(line, c.const(line, cut), back=[cut]),
                c.a.rule(line, c.const(line, rows[0])),
            ],
            c.vis(line, rows, cut),
        )
        # Remove both the base and all attached marks outside the clip.
        # The first row marker also terminates a clipped address.
        contents = c.vis(cols, self.ink)
        c.a.add(
            [c.a.rule(contents, c.multi({g: [] for g in contents}, tag=None), back=[cut])],
            c.vis(contents, rows, cut),
        )
        c.a.add(
            [
                c.a.rule(
                    c.vals(cols),
                    c.sub({v: self.cells[r][i] for i, v in cols.items()}),
                    back=[[rows[r], *self.cells[r]]],
                )
                for r in rows
            ],
            c.vis(rows, cols),
        )
        return c.vis(rows, cut)

    def tab_strip(self) -> None:
        """Show the last three titles in opening order with the newest selected."""
        c, start = self.c, self.web.start
        tabs = self.web.tab_marks
        drawing = Drawing(self.video)
        rules = []
        for count in range(len(self.tab_bases), 0, -1):
            frame = [self.video.margin, *chrome.strip(drawing, count)]
            rules.append(c.a.rule(start, c.multi({start: frame}, tag=None), ahead=[tabs] * count))
        # Each retained title gets a GPOS base. Earlier titles disappear
        # before the first slot is assigned, even for repeated visits.
        drop = c.multi({t: [] for t in tabs}, tag=None)
        rules.append(c.a.rule(tabs, drop, ahead=[tabs] * len(self.tab_bases)))
        for i in reversed(range(len(self.tab_bases))):
            place = c.multi({t: [self.tab_bases[i], t] for t in tabs}, tag=None)
            back = [tabs, self.tab_bases[i - 1]] if i else []
            rules.append(c.a.rule(tabs, place, back=back))
        c.a.add(rules, c.vis(start, tabs, self.tab_bases))

    def scanout(self, pages: dict[str, list[str]]) -> None:
        self.split()
        tags = markup.tokenize(self.video)
        markup.style(self.video, tags, self.fields)
        self.flow(tags)
        discard = self.grid()
        self.c.multi(
            {g: [] for g in discard}
            | pages
            | {self.web.stop: [self.c.g("web.end", width=12800, internal=False), self.video.tail]}
        )
        self.tab_strip()

    def position(self, font: TTFont) -> BaseTable:
        top = self.video.top(0)
        bases = {
            g: {0: buildAnchor(400 + col * PITCH, top - 3000 - row * LEADING)}
            for row, line in enumerate(self.cells)
            for col, g in enumerate(line)
        }
        for i, g in enumerate(self.address):
            bases[g] = {0: buildAnchor(ADDRESS_X + i * STEP, top - 1760)}
        for i, g in enumerate(self.tab_bases):
            bases[g] = {0: buildAnchor(i * chrome.TAB_STEP, 0)}
        marks = dict.fromkeys([*self.ink, *self.web.tab_marks], (0, buildAnchor(0, 0)))
        subtable = buildMarkBasePosSubtable(marks, bases, font.getReverseGlyphMap())
        return cast(BaseTable, buildLookup([subtable], table="GPOS"))
