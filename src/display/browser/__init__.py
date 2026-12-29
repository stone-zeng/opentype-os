"""Stream a shell request and snapshot a page at a display service boundary."""

from typing import TYPE_CHECKING

from fontTools.ttLib.tables.TupleVariation import TupleVariation

from src.display.browser import chrome
from src.display.browser.layout import Layout
from src.display.browser.routes import PAGES, route
from src.font.color import Color
from src.font.outlines import ADVANCE

if TYPE_CHECKING:
    from src.display.framebuffer import Framebuffer
    from src.machine.native import NativeMachine

CAPACITY = 96
STATUS = {
    200: ("OK", Color.SUCCESS),
    301: ("Moved Permanently", Color.FILENAME),
    302: ("Found", Color.FILENAME),
    400: ("Bad Request", Color.ERROR),
    403: ("Forbidden", Color.ERROR),
    404: ("Not Found", Color.ERROR),
    418: ("I'm a teapot", Color.NUMBER),
}


class Browser:
    def __init__(self, cpu: NativeMachine) -> None:
        self.variations: dict[str, list[TupleVariation]] = {}
        self.request_pc = cpu.rom_pc[cpu.shell.labels["chrome_request"]]
        self.file_pc = cpu.rom_pc[cpu.shell.labels["chrome_result"]]
        self.start = cpu.g("web.start")
        self.body = cpu.g("web.body")
        self.data = cpu.field("web.text", range(32, 127))
        self.stop = cpu.g("web.stop")
        self.pages = {key: cpu.g("web.state." + key) for key in PAGES}
        self.tabs = {key: "web." + chrome.tab_name(title) for key, title in chrome.TITLES.items()}
        self.tab_marks = list(dict.fromkeys(self.tabs.values()))
        self.storage = cpu.vis(
            self.start, self.body, self.data, self.pages.values(), self.tab_marks, self.stop
        )
        self.status = cpu.field("httpStatus", range(len(STATUS)))
        for token, (code, (reason, role)) in zip(self.status.values(), STATUS.items(), strict=True):
            line = []
            for char in f"{code} {reason}":
                name = cpu.g(f"dout{ord(char)}.{role.name.lower()}", char, ADVANCE, internal=False)
                cpu.output_colors[name] = role
                line.append(name)
            cpu.messages[token] = line

    def probe(self, c: NativeMachine) -> list[int]:
        """Only claim a complete chrome command. Other c commands keep their FIFO."""
        pc, flag = c.pc_all, c.vals(c.F)
        end = c.inp[0]
        complete = c.action(
            [
                c.chain([pc, flag], [(1, c.put("f", 1))], ahead=[end]),
                c.chain([pc, flag], [(1, c.put("f", 0))]),
            ],
            [c.F, end],
        )
        take = c.move(c.inp, c.used)
        word = [c.inp[ord(ch)] for ch in "hrome"]
        prefix = [*word, c.inp[32]]
        names = [v for n, v in c.inp.items() if n not in (0, 32, 47)]
        rules = []
        # Leave the case-sensitive filename for the shell. Never pass an
        # unterminated or overlong string to the directory comparator.
        file = [[c.inp[ord(ch)], c.inp[ord(ch.upper())]] for ch in "file"]
        for suffix in (":///", "://"):
            path = [*prefix, *file, *(c.inp[ord(ch)] for ch in suffix)]
            rules.extend(
                c.chain(
                    [pc, c.F[1], c.vals(c.A), *path],
                    [(2, c.put("a", ord("f"))), *((3 + i, take) for i in range(len(path)))],
                    ahead=[names] * n + [end],
                )
                for n in range(1, 9)
            )
        for command, suffix in ((prefix, []), (word, [end])):
            rules.append(
                c.chain(
                    [pc, c.F[1], c.vals(c.A), *command],
                    [(3 + i, take) for i in range(len(command))],
                    ahead=suffix,
                )
            )
        rules.append(c.chain([pc, flag], [(1, c.put("f", 0))]))
        return [complete, c.action(rules, [c.F, c.A, c.inp])]

    def instructions(self, video: Framebuffer) -> list[tuple[str, str, list[int]]]:
        """Reuse the byte bus to append either FIFO or RAM bytes to the screen."""
        c, pc = video.cpu, video.cpu.pc_all
        self.request = c.g("web.request")
        self.end = c.g("web.urlEnd")
        half = CAPACITY // 2
        # On a fresh screen start a strip. In an open browser replace just
        # the active page marker, leaving earlier tab titles to its left.
        # The usual reset after the new payload drops the old page's bytes.
        fresh = [g for g in video.screen if g != self.start]
        targets = c.vis(fresh, self.pages.values())

        def stage_screen(marker: str, cells: list[str]) -> int:
            return c.multi(
                {g: [self.start, marker, *cells] for g in fresh}
                | {g: [self.tabs[key], marker, *cells] for key, g in self.pages.items()},
                tag=None,
            )

        # Reserve the slots in two passes. Each context grows by fewer
        # than 64 glyphs. The FIFO match stops at the original NUL, which
        # INPUT still needs in order to open the output record.
        reserve = stage_screen(self.request, [c.empty] * half + [self.end])
        extend = c.multi(
            {self.end: [c.empty] * half + [self.end, self.stop, video.reset]}, tag=None
        )
        begin = c.action([c.chain([pc, targets], [(1, reserve)])], [targets])
        more = c.action([c.chain([pc, self.end], [(1, extend)])], [self.end])
        # Match the whole group once. Starting from the PC for each byte
        # would repeatedly cross earlier commands on long sessions.
        chars = [c.inp[n] for n in self.data]
        send = {n: c.send[n] for n in self.data}
        take = (c.move(c.inp, send), c.write_link, c.move(send, c.used))
        capture = c.action(
            [
                c.chain(
                    [pc] + [chars] * count,
                    [(i, op) for i in range(1, count + 1) for op in take],
                )
                for count in range(half, 0, -1)
            ],
            [c.inp],
        )
        reject = c.action(
            [c.chain([pc, self.request], [(1, c.const(self.request, self.pages["bad"]))])],
            [self.request],
        )
        # If more than 48 keys remain, the first batch already covers
        # the address bar. Skip the second transfer and drain on flush.
        last = c.action(
            [
                c.apply(pc, [reject], [chars] * (half + 1)),
                c.apply(pc, [capture]),
            ],
            [c.inp],
        )
        self.finish = [more, last]

        # The ninth RAM byte is always NUL. Send that one as the name/body
        # separator, skipping all other padding so empty and short files
        # do not spend a full bus transfer on every unused RAM byte.
        cells = [c.empty] * c.RAM + [self.stop, video.reset]
        choose = c.action(
            [
                c.chain([pc, c.A[value], targets], [(2, stage_screen(self.pages[page], cells))])
                for value, page in ((ord("/"), "directory"), (ord("z"), "absent"), (0, "file"))
            ],
            [c.A, targets],
        )
        data = c.move(c.ram, send)
        separator = c.const(c.ram[0], c.send[0])
        restore = c.move(c.send, c.ram)
        copy = [
            (i, op)
            for i in range(1, c.RAM + 1)
            for op in (separator if i == c.RAM - c.CAP else data, c.write_link, restore)
        ]
        snapshot = c.action([c.chain([pc] + [c.vals(c.ram)] * c.RAM, copy)], [c.ram])
        return [(self.request_pc, "z", [begin, capture]), (self.file_pc, "f", [choose, snapshot])]

    def flush(self, video: Framebuffer, service: str) -> None:
        c = video.cpu
        route(self, video, service)
        # T belongs to this process. The shell consumes the terminator before
        # emitting the token. Only search for a page at the two service PCs.
        sites, t = [self.request_pc, self.file_pc], c.reg["t"]
        c.a.add(
            [
                c.chain(
                    [sites, c.vals(t)],
                    [(1, c.put("t", i))],
                    back=[service],
                    ahead=[[self.pages[k] for k, value in PAGES.items() if value == code]],
                )
                for i, code in enumerate(STATUS)
            ],
            c.vis(service, sites, t, self.pages.values()),
        )

    def scanout(self, video: Framebuffer) -> None:
        self.layout = Layout(video)
        self.layout.scanout(chrome.install(video, STATUS))
