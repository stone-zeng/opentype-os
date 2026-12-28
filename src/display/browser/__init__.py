"""Stream a shell request and snapshot a page at a display service boundary."""

from typing import TYPE_CHECKING

from src.font.color import Color
from src.font.outlines import ADVANCE

if TYPE_CHECKING:
    from src.display.framebuffer import Framebuffer
    from src.machine.native import GlyphField, NativeMachine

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
PAGES = {"file": 200, "bad": 400, "forbidden": 403, "missing": 404}


class Browser:
    def __init__(self, cpu: NativeMachine) -> None:
        self.start = cpu.g("web.start")
        self.body = cpu.g("web.body")
        self.data = cpu.field("web.byte", range(32, 127))
        self.pages = {key: cpu.g("web.state." + key) for key in PAGES}
        self.storage = cpu.vis(self.start, self.body, self.data, self.pages.values())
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

    def instructions(self, video: Framebuffer) -> dict[str, list[int]]:
        """Reuse the byte bus to append either FIFO or RAM bytes to the screen."""
        c, pc = video.cpu, video.cpu.pc_all
        self.request = c.g("web.request")
        self.end = c.g("web.urlEnd")
        self.results = {key: c.g("web.result." + key) for key in PAGES}
        self.fresh = {n: video.transfer[0][n] for n in self.data}

        def stage_screen(marker: str) -> int:
            return c.multi({g: [marker, c.empty] for g in video.screen}, tag=None)

        def transfer(src: GlyphField, restore: GlyphField, dst: GlyphField) -> int:
            append = c.multi({c.receive[n]: [v, c.empty] for n, v in dst.items()}, tag=None)
            # Latch and expand before returning to the source byte. A second
            # trip across a long FIFO would consume the shaper's work budget.
            commit = c.table(
                [
                    c.chain(
                        [c.send[n], c.empty],
                        [(1, c.const(c.empty, c.receive[n])), (1, append)],
                    )
                    for n in dst
                ],
                c.vis(c.send, c.empty),
            )
            return c.action(
                [
                    c.chain(
                        [pc, [src[n] for n in dst]],
                        [
                            (1, c.move(src, c.send)),
                            (1, commit),
                            (1, c.move(c.send, restore)),
                        ],
                    )
                ],
                [src],
            )

        def finish(*markers: str) -> int:
            insert = c.multi({c.empty: list(markers)}, tag=None)
            return c.action([c.chain([pc, c.empty], [(1, insert)])], [c.empty])

        # A single contextual substitution can grow by at most 64 glyphs.
        # Always leave the original NUL for INPUT to open the output record.
        begin = c.action(
            [c.chain([pc, video.screen], [(1, stage_screen(self.request))])], [video.screen]
        )
        half = [transfer(c.inp, c.used, self.fresh)] * (CAPACITY // 2)
        reject = c.action(
            [c.chain([pc, self.request], [(1, c.const(self.request, self.results["bad"]))])],
            [self.request],
        )
        overflow = c.action(
            [
                c.chain([pc], [], ahead=[c.inp[0]]),
                c.apply(pc, [reject]),
            ],
            [c.inp],
        )
        self.finish = [*half, overflow, finish(self.end, video.reset)]

        # Name and payload occupy separate RAM windows. Once marked, a byte
        # is restored in place as soon as the bus has copied it. Empty bytes
        # stay invisible, so the snapshot has no padding or stale characters.
        name, body = ({n: lane[n] for n in self.data} for lane in video.transfer[1:3])
        stage = c.action(
            [
                c.chain(
                    [pc] + [c.vals(c.ram)] * c.RAM,
                    [(i + 1, c.move(c.ram, name if i < 9 else body)) for i in range(c.RAM)],
                )
            ],
            [c.ram],
        )
        choose = c.action(
            [
                c.chain([pc, c.A[ord(ch)], video.screen], [(2, stage_screen(self.results[page]))])
                for ch, page in (("/", "forbidden"), ("z", "missing"))
            ]
            + [c.chain([pc, c.A[0], video.screen], [(2, stage_screen(self.results["file"]))])],
            [c.A, video.screen],
        )
        file = [
            choose,
            stage,
            *([transfer(name, c.ram, self.data)] * 8),
            finish(self.body, c.empty),
            *([transfer(body, c.ram, self.data)] * c.CAP),
            finish(video.reset),
        ]
        return {"z": [begin, *half], "f": file}

    def flush(self, video: Framebuffer) -> None:
        c = video.cpu
        request, file = (c.rom_pc[c.shell.labels[k]] for k in ("chrome_request", "chrome_result"))
        c.a.add([c.apply(request, self.finish, [self.request])], c.vis(request, self.request))
        c.a.add(
            [
                c.a.rule(
                    self.request, c.const(self.request, self.results["bad"]), ahead=[self.end]
                ),
                c.a.rule(self.request, c.const(self.request, self.results["missing"])),
            ]
        )
        c.multi({g: [self.data[n]] for n, g in self.fresh.items()} | {self.end: []})
        # T belongs to this process. The shell can drain an oversized
        # request and consume its terminator before emitting the token. Match
        # the exact service PCs to avoid searching for a page on every tick.
        t = c.reg["t"]
        c.a.add(
            [
                c.chain(
                    [[request, file], c.vals(t)],
                    [(1, c.put("t", i))],
                    ahead=[[self.results[k] for k, value in PAGES.items() if value == code]],
                )
                for i, code in enumerate(STATUS)
                if code in PAGES.values()
            ],
            c.vis(request, file, t, self.results.values()),
        )

    def publish(self) -> dict[str, list[str]]:
        return {v: [self.start, self.pages[k]] for k, v in self.results.items()}
