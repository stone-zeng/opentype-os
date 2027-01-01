from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from typing import TYPE_CHECKING, Concatenate, cast

from fontTools.ttLib.tables.otBase import BaseTable

from src import debugger
from src.font.color import Color
from src.font.ot import Assembler, GlyphSet
from src.machine import brainfuck
from src.machine.highlight import highlight_input
from src.machine.isa import (
    ABC,
    BANKS,
    BASE,
    BF_BANK,
    BRANCH,
    BYTES,
    HIABC,
    IMM,
    POOL,
    PROMPT,
    ROM_BRANCHES,
    SIZE,
)
from src.machine.shell import OutputRole, image
from src.machine.shell import assemble as shell_image

if TYPE_CHECKING:
    from src.display.bitmap.dma import BitmapDMA
    from src.display.framebuffer import Framebuffer

type GlyphField = dict[int, str]
type GlyphInput = str | Iterable[str] | Mapping[int, str] | Mapping[str, str]
type Effect = tuple[str, int]

SLOTS = BANKS
ROW = 48
RAM = 40
SCREEN = 224
STEPS = 16384
QUANTUM = 32
USER_STEPS = 64
CAP = ROW - BASE - 1
PAGE_SIZE = 32
SCREEN_PAGE = 32
D = range(256)


def cached[M: MachineBase, **P, R](
    fn: Callable[Concatenate[M, P], R],
) -> Callable[Concatenate[M, P], R]:
    def wrapped(self: M, *args: P.args, **kwargs: P.kwargs) -> R:
        key = (fn.__module__, fn.__qualname__, args, tuple(kwargs.items()))
        return self._cached(key, lambda: fn(self, *args, **kwargs))

    return wrapped


class MachineBase:
    SLOTS = SLOTS
    ROW = ROW
    RAM = RAM
    SCREEN = SCREEN
    STEPS = STEPS
    QUANTUM = QUANTUM
    USER_STEPS: int = 64
    CAP: int = ROW - BASE - 1
    PAGE_SIZE = PAGE_SIZE
    SCREEN_PAGE = SCREEN_PAGE
    D = range(256)
    BASE = BASE
    BF_BANK = BF_BANK
    SIZE = SIZE
    PROMPT = PROMPT

    def __init__(self) -> None:
        self._cache: dict[object, object] = {}
        self._initialize_state()

    def _cached[R](self, key: object, builder: Callable[[], R]) -> R:
        if key not in self._cache:
            self._cache[key] = builder()
        return cast(R, self._cache[key])

    def install_overlay(self) -> list[str]:
        raise NotImplementedError

    def zero_high(self) -> int:
        raise NotImplementedError

    def assemble(self, video: Framebuffer, stops: debugger.StopAddresses) -> int:
        raise NotImplementedError

    def schedule(self, cycle: int, video: Framebuffer) -> None:
        raise NotImplementedError

    def advance(self, d: GlyphField, delta: int, *stops: int) -> int:
        raise NotImplementedError

    def _initialize_state(self) -> None:
        self.a = Assembler()
        self.g, self.sub, self.multi, self.chain = (
            self.a.glyph,
            self.a.single,
            self.a.multi,
            self.a.chain,
        )
        self.shell = shell_image()
        self.resident = {0: self.shell, BF_BANK: brainfuck.assemble()}
        self.files = image(self.shell, self.resident[BF_BANK])
        self.origins = {0: 0, BF_BANK: len(self.files[0]) - BASE + 1}
        self.rom_lines = {
            self.origins[bank] + pc: line
            for bank, program in self.resident.items()
            for pc, line in program.lines.items()
        }
        self.PROG = "\x00".join(blob[BASE:] for blob in self.files.values()).ljust(
            SIZE - BASE + 2, "\x00"
        )
        self.rom_pc = self.field("pc", range(SIZE - BASE))
        self.fault = self.g("fault")
        self.end = self.g("idle")
        self.done = self.g("halt")
        self.powered_off = self.g("powerOff")
        self.overflow = self.g("overflow")
        self.timeout = self.g("timeout")
        self.budget = self.field("step", range(self.USER_STEPS + 1))
        self.unlimited = self.g("unlimited")
        self.paused = self.g("stepPaused")
        self.step_state = self.vis(self.unlimited, self.budget, self.paused)
        self.start = self.g("boot")
        self.lit = self.g("bar")
        self.raw = self.field("raw", range(32, 127))
        self.caret = self.g("tty.caret")
        self.inp = self.field("key", BYTES)
        self.used = self.field("used", BYTES)
        self.blank = self.g("blank")
        self.record_start = self.g("recordStart")
        self.shown = self.field("print", BYTES)
        self.missing_char = self.g("missingChar")
        self.llm_request = self.g("llmRequest")
        self.ocr_request = self.g("ocrRequest")
        self.messages: dict[str, list[str]] = {}
        self.bitmap_parts = [
            {
                n: self.g(f"bitmap{i}_{n}", width=600 if i == 15 else 0, internal=False)
                for n in range(16)
            }
            for i in range(16)
        ]
        self.output_roles = {
            "success": Color.SUCCESS,
            "error": Color.ERROR,
            "number": Color.NUMBER,
        }
        self.output_characters: dict[OutputRole, set[int]] = defaultdict(set)
        for tag in self.shell.output_roles.values():
            self.output_characters[tag.role].update(map(ord, tag.characters))
        self.shown_roles: dict[str, GlyphField] = {
            role: self.field("print_" + role, sorted(chars))
            for role, chars in self.output_characters.items()
        }
        self.output_colors: dict[str, Color] = {}
        self.lf = self.g("break")
        self.term = self.g("term")
        self.hexout = self.field("hex", range(256))
        self.states = {
            "f": range(2),
            "a": self.D,
            "b": range(self.SLOTS + 1),
            "xhi": range((SIZE + 255) // 256),
            "xlo": self.D,
            "y": range(self.RAM),
            "z": self.D,
            "j": self.D,
            "k": self.D,
            "r": self.D,
            "t": self.D,
            "q": self.D,
            "s": range(self.RAM),
            "h": self.D,
            "i": self.D,
            "l": self.D,
            "rethi": range(len(HIABC)),
            "retlo": range(len(ABC)),
            "code": range(self.SLOTS + 1),
            "length": range(32),
            "edited": range(2),
            "free": range(2),
            "fuel": range(self.USER_STEPS + 1),
            "blocked": range(3),
            "ir": BYTES,
            "im": BYTES,
            "high": BYTES,
            **dict.fromkeys(("aux0", "aux1", "aux2", "aux3"), self.D),
        }
        self.reg = {k: self.field(k, r) for k, r in self.states.items()}
        self.draft = {
            "pen": self.field("pen", BYTES),
            **{
                f"{plane}{i}": self.field(f"{plane}{i}", range(16))
                for plane in "nh"
                for i in range(16)
            },
            **{f"p{i}": self.field(f"p{i}", range(16)) for i in range(6)},
            "colored": self.field("colored", range(4)),
        }
        self.reg.update(self.draft)
        self.word = "azjk"
        self.private = "rhil"
        self.aux = ("aux0", "aux1", "aux2", "aux3")
        self.F, self.A, self.B, self.Y, self.R = (self.reg[k] for k in "fabyr")
        self.X_HI, self.X_LO = (self.reg["xhi"], self.reg["xlo"])
        self.RET_HI, self.RET_LO = (self.reg["rethi"], self.reg["retlo"])
        self.reg["m"] = self.field("shared0", self.D)
        self.reg["n"] = self.field("shared1", self.D)
        self.reg["o"] = self.field("shared2", self.D)
        self.reg["p"] = self.field("shared3", self.D)
        for j, k in enumerate("uvwg"):
            self.reg[k] = self.field("mail" + str(j), self.D)
        self.reg["mailbox"] = self.field("full", range(2))
        self.ram = self.field("ram", self.D)
        self.slots = {i: self.field(f"disk{i}", BYTES) for i in range(1, self.SLOTS)}
        self.unused = self.g("diskFree")
        self.page = self.g("diskPage")
        self.disk_end = self.g("diskEnd")
        self.bus = self.field("bus", BYTES)
        self.ram_bus = self.field("ramBus", self.D)
        self.cmap = {**self.raw}
        self.input_colors: dict[str, Color] = {}
        self.opcode = defaultdict(list)
        self.literal = defaultdict(list)
        self.jump_target = {}
        self.next_pc = {}
        for i, p in self.rom_pc.items():
            op = self.PROG[i]
            compact = op in BRANCH and i < len(self.shell.code)
            if compact:
                index = HIABC.find(self.PROG[i + 1])
                targets = self.shell.compact_targets[op]
                self.opcode[op].append(p)
                self.jump_target[p] = (
                    self.shell.labels[targets[index]] if 0 <= index < len(targets) else -1
                )
            elif op in ROM_BRANCHES:
                branch, label = ROM_BRANCHES[op]
                self.opcode[branch].append(p)
                self.jump_target[p] = self.shell.labels[label]
            else:
                self.opcode[op].append(p)
            self.literal[op, ord(self.PROG[i + 1])].append(p)
            width = 2 if compact or op in IMM + "0" else 3 if op in BRANCH + "^" else 1
            if i in self.rom_lines:
                width = len(self.rom_lines[i]) + 2
            self.next_pc[p] = self.rom_pc.get(i + width, self.done)
            if not compact and op in BRANCH + "^":
                u, v = self.PROG[i + 1 : i + 3]
                if u in HIABC and v in ABC:
                    self.jump_target[p] = 32 * HIABC.index(u) + ABC.index(v)
        self.dyn = self.field("ip", range(self.CAP))
        self.pc_all = self.vis(self.rom_pc, self.dyn)
        self.anchor = self.vis(
            self.pc_all, self.fault, self.done, self.end, self.overflow, self.timeout
        )
        self.overrun = self.g("overrun", "[SHAPING LIMIT]", 9000, internal=False)
        self.limit = self.g("lastcell")
        self.more_output = self.g("moreOutput")
        self.display = self.g("display")
        self.outmark = self.g("outmark")
        self.sleep = self.field("sleep", range(5))
        self.parked = {k: self.field("other" + k, domain) for k, domain in self.states.items()}
        self.otherpc = {v: self.g("bpc" + str(i)) for i, v in enumerate(self.anchor)}
        self.inactive = self.otherpc[self.done]
        self.pendingPC = {p: self.g("wait" + str(i)) for i, p in enumerate(self.pc_all)}
        self.pendingB = {p: self.g("parkWait" + str(i)) for i, p in enumerate(self.pc_all)}
        self.IR, self.IM, self.HI = (self.reg["ir"], self.reg["im"], self.reg["high"])
        self.send = self.field("send", self.D)
        self.receive = self.field("recv", self.D)
        self.empty = self.g("recv")
        self.write_link = self.table(
            [
                self.chain(
                    [self.send[i], self.empty], [(1, self.const(self.empty, self.receive[i]))]
                )
                for i in self.D
            ],
            self.vis(self.send, self.empty),
        )
        self.read_link = self.table(
            [
                self.chain(
                    [self.empty],
                    [(0, self.const(self.empty, self.receive[i]))],
                    ahead=[self.send[i]],
                )
                for i in self.D
            ],
            self.vis(self.send, self.empty),
        )
        self.STRIDE = 128
        self.overlay = self.install_overlay()
        self.order = [
            *self.states,
            *self.draft,
            *(f"{key}{i}" for i in range(2) for key in ("col", "row", "byte")),
            *"mnopuvwg",
            "mailbox",
        ]
        assert len(self.order) == len(self.reg) and set(self.order) == set(self.reg)

    def table(self, rules: Sequence[BaseTable], visible: Iterable[str] | None = None) -> int:
        return self.a.add(rules, visible, tag=None)

    def vals(self, d: GlyphInput) -> tuple[str, ...]:
        return (
            tuple(d.values())
            if isinstance(d, Mapping)
            else (d,)
            if isinstance(d, str)
            else tuple(d)
        )

    def vis(self, *ds: GlyphInput) -> list[str]:
        return [v for d in ds for v in self.vals(d)]

    def field(self, name: str, keys: Iterable[int]) -> GlyphField:
        return {k: self.g(f"{name}_{k}") for k in keys}

    @cached
    def shared_scratch_lanes(self) -> list[GlyphField]:
        """Byte lanes shared by CPU arithmetic, compiler, blit and display scanout.

        Each use restores or consumes its temporary glyphs before the next phase.
        """
        return [self.field(f"transfer{i}", range(256)) for i in range(16)]

    def arithmetic_scratch(self, size: int) -> GlyphField:
        lanes = self.shared_scratch_lanes()
        return {n: lanes[n // 256][n % 256] for n in range(size)}

    def move(self, d: GlyphField, e: GlyphField, f: Callable[[int], int] = lambda x: x) -> int:
        return self.sub({v: e[f(k)] for k, v in d.items() if f(k) in e})

    def const(self, d: GlyphInput, v: str) -> int:
        return self.sub(dict.fromkeys(self.vals(d), v))

    def setv(self, d: GlyphField, k: int) -> int:
        return self.const(d, d[k])

    def at(self, k: int) -> tuple[int, int]:
        return (0, k)

    def apply(
        self, first: GlyphSet, actions: Iterable[int], ahead: Iterable[GlyphSet] = ()
    ) -> BaseTable:
        return self.chain([first], [self.at(k) for k in actions], ahead=ahead)

    def sequence(self, keys: Collection[str]) -> list[str]:
        return [k for k in self.order if k in keys]

    def registers(
        self,
        keys: Collection[str],
        effects: Iterable[Effect],
        conditions: Mapping[str, GlyphSet] | None = None,
    ) -> tuple[list[GlyphSet], list[tuple[int, int]], list[GlyphField]]:
        keys = self.sequence(keys)
        conditions = conditions or {}
        scope = [self.reg[k] for k in keys]
        return (
            [conditions.get(k, self.vals(self.reg[k])) for k in keys],
            [(keys.index(k) + 1, v) for k, v in effects],
            scope,
        )

    def group(self, ops: Iterable[str]) -> list[str]:
        return [p for c in ops for p in self.opcode[c]]

    def action(self, rules: Sequence[BaseTable], fields: Iterable[GlyphInput]) -> int:
        return self.table(rules, self.vis(self.pc_all, *fields))

    def fixed(
        self,
        keys: Collection[str],
        effects: Iterable[Effect],
        conditions: Mapping[str, GlyphSet] | None = None,
    ) -> int:
        ins, acts, fields = self.registers(keys, effects, conditions)
        return self.action([self.chain([self.pc_all, *ins], acts)], fields)

    def put(self, k: str, n: int) -> int:
        return self.setv(self.reg[k], n)

    @cached
    def setreg(self, k: str, n: int) -> int:
        return self.fixed([k], [(k, self.put(k, n))])

    def mutate(self, k: str, fn: Callable[[int], int]) -> int:
        return self.fixed([k], [(k, self.move(self.reg[k], self.reg[k], fn))])

    def io_input(self, save_pc: int) -> list[int]:
        free = [self.blank, self.more_output, self.limit]
        begin = self.multi({v: [self.record_start, v] for v in free}, tag=None)
        record = self.table(
            [self.chain([self.vals(self.A), free], [(1, begin)])], self.vis(self.A, free)
        )
        read = self.table(
            [
                self.chain(
                    [self.vals(self.A), v],
                    [(0, self.put("a", n)), (1, self.move(self.inp, self.used))]
                    + ([(0, record)] if n == 0 else []),
                )
                for n, v in self.inp.items()
            ]
            + [self.apply(self.vals(self.A), [self.const(self.A, self.g("noInput"))])],
            self.vis(self.A, self.inp),
        )
        halt = self.action(
            [
                self.chain(
                    [self.pc_all, self.g("noInput")],
                    [
                        (0, save_pc),
                        (0, self.const(self.pc_all, self.end)),
                        (1, self.const(self.g("noInput"), self.A[0])),
                    ],
                )
            ],
            [self.g("noInput"), self.A],
        )
        block = self.table(
            [self.chain([self.pc_all], [self.at(self.sub(self.pendingPC))], back=[self.pc_all])],
            self.pc_all,
        )
        return [block, self.fixed("a", [("a", read)]), halt, self.zero_high()]

    def emit_byte(self, k: str, output: GlyphField, fallback: int | None = None) -> int:
        d = self.reg[k]
        rules = [
            self.chain([v, self.blank], [(1, self.const(self.blank, output[i]))])
            for i, v in d.items()
            if i in output
        ]
        if fallback is None:
            rules += [
                self.chain([self.vals(d), self.blank], [(1, self.const(self.blank, self.shown[0]))])
            ]
        else:
            rules += [self.apply(self.vals(d), [fallback])]
        return self.table(rules, self.vis(d, self.blank))

    def send_byte(self, k: str, output: GlyphField) -> int:
        return self.fixed([k], [(k, self.emit_byte(k, output))])

    @cached
    def output_guard(self) -> int:
        assert self.SCREEN % self.SCREEN_PAGE == 0
        extend = self.multi({self.more_output: [self.blank] * self.SCREEN_PAGE}, tag=None)
        return self.action(
            [
                self.chain([self.pc_all, self.more_output], [(1, extend)]),
                self.apply(self.pc_all, [self.const(self.pc_all, self.overflow)], [self.limit]),
            ],
            [self.blank, self.more_output, self.limit],
        )

    def newline(self) -> int:
        return self.action(
            [self.chain([self.pc_all, self.blank], [(1, self.const(self.blank, self.lf))])],
            [self.blank],
        )

    def fresh_terminal(self) -> list[str]:
        return (
            [self.outmark]
            + [self.blank] * self.SCREEN_PAGE
            + [self.more_output] * (self.SCREEN // self.SCREEN_PAGE - 1)
            + [self.limit]
        )

    def terminal_output(self, dma: BitmapDMA) -> list[str]:
        return self.vis(
            self.shown,
            self.llm_request,
            self.ocr_request,
            self.messages.keys(),
            self.missing_char,
            self.lf,
            self.hexout,
            dma.printed,
            dma.colored,
            *self.shown_roles.values(),
        )

    def boot(self, video: Framebuffer) -> None:
        debugger.history.select_input(video.cpu)
        self.a.multi(
            {
                self.start: [
                    self.overrun,
                    self.rom_pc[0],
                    self.sleep[0],
                    *[self.reg[k][0] for k in self.states],
                    self.g("allocRAM"),
                    self.inactive,
                    self.g("allocChild"),
                    # Keep shared memory close to both register banks.
                    *[self.reg[k][0] for k in "mnop"],
                    video.axis.level[0],
                ]
            }
        )
        self.a.multi(
            {
                state: [state, *self.overlay, self.lit]
                for state in self.vis(self.budget, self.unlimited)
            }
        )
        self.a.multi({self.g("allocRAM"): [self.ram[0]] * self.RAM})
        rhs = [self.display, *[slot[0] for slot in self.slots.values()]]
        rhs += [self.g("init" + str(i)) for i in self.slots]
        rhs += [self.page] * (POOL // self.PAGE_SIZE) + [self.disk_end] * 3
        rhs.extend([*[self.reg[k][0] for k in "uvwg"], self.reg["mailbox"][0], self.g("allocB")])
        rhs.extend([video.dma.scratch, video.off])
        input_end = self.g("inputEnd")
        # Entity terminators in inline HTML are already printable FIFO keys.
        # Keep the display-only caret inside the input stream before inputEnd.
        incoming = self.vis(self.raw, self.inp[59], self.caret)
        keys = self.vis(self.lit, incoming)
        last = self.a.multi({v: [v, input_end] for v in keys}, tag=None)
        self.a.add([self.chain([keys], [], ahead=[incoming]), self.apply(keys, [last])], keys)
        init_devices = self.a.multi({input_end: rhs}, tag=None)
        self.a.add(
            [self.chain([input_end], [(0, init_devices)], back=[self.overrun])],
            self.vis(self.overrun, input_end),
        )
        self.a.multi({self.display: self.fresh_terminal()})
        self.a.multi({self.g("allocB"): [self.ram[0]] * self.RAM})
        self.sub({v: self.inp[0 if k == 59 else k] for k, v in self.raw.items()}, tag="rlig")

    def run(self, video: Framebuffer) -> None:
        self.boot(video)
        stops = debugger.StopAddresses(video.cpu)
        cycle = self.assemble(video, stops)
        self.schedule(cycle, video)
        self.a.multi({v: [] for v in self.vis(self.budget, self.unlimited)})
        debugger.install(video, stops)
        self.render(video)
        video.scanout()

    def shutdown(self, video: Framebuffer) -> int:
        """Stop the machine, including a child blocked on input, IPC or video."""
        stop = self.const(self.pc_all, self.powered_off)
        child = self.vis(self.otherpc, self.pendingB, video.park.values())
        return self.table(
            [
                self.chain(
                    [self.pc_all, self.vals(self.sleep), child],
                    [
                        (2, self.const(child, self.inactive)),
                        (1, self.setv(self.sleep, 0)),
                        (0, stop),
                    ],
                ),
                self.apply(self.pc_all, [stop]),
            ],
            self.vis(self.pc_all, self.sleep, child),
        )

    def render(self, video: Framebuffer) -> None:

        def glyph(name: str, text: str) -> str:
            return self.g(name, text, len(text) * 600, internal=False)

        stopped = [self.done, self.end, self.fault, self.timeout, self.overflow]
        self.a.add(
            [
                self.chain(
                    [stopped, self.vals(self.sleep), self.powered_off],
                    [
                        (0, self.const(stopped, self.powered_off)),
                        (1, self.setv(self.sleep, 0)),
                        (2, self.const(self.powered_off, self.inactive)),
                    ],
                )
            ],
            self.vis(stopped, self.sleep, self.powered_off),
        )
        printed = video.dma.printed
        visible = self.terminal_output(video.dma)
        clear = self.vis(self.outmark, visible, self.record_start, video.margin, video.storage())
        drop = self.multi({v: [] for v in clear}, tag=None)
        self.a.add(
            [self.a.rule(clear, drop, back=[self.powered_off])], self.vis(self.powered_off, clear)
        )
        video.terminal.index_records()
        self.a.add(
            [
                self.chain([self.lf], [], ahead=[visible]),
                self.apply(self.lf, [self.const(self.lf, self.term)]),
            ],
            visible,
        )
        llm_output = video.llm.scanout(video.terminal.padding)
        video.ocr.scanout()
        output = {v: glyph("dout" + str(k), chr(k) if k else "") for k, v in self.shown.items()}
        output.update({value: output[self.shown[k]] for k, value in llm_output.items()})
        output[self.missing_char] = self.g("missingGlyph", width=600, internal=False)
        for role, field in self.shown_roles.items():
            for k, value in field.items():
                name = glyph(f"dout{k}.{role}", chr(k))
                output[value] = name
                self.output_colors[name] = self.output_roles[role]
        output.update({v: glyph("value" + str(k), f"{k:02X}") for k, v in self.hexout.items()})
        output[self.overrun] = self.g("complete")
        for live in (self.pc_all, [self.otherpc[p] for p in self.pc_all]):
            self.a.add(
                [self.a.rule(live, self.const(live, self.g("complete")), ahead=[self.paused])],
                self.vis(live, self.paused),
            )
        output[self.paused] = glyph("paused", "[PAUSED] ")
        output[self.sleep[3]] = output[self.sleep[4]] = glyph("waiting", "[IPC WAIT] ")
        self.a.add(
            [
                self.chain(
                    [self.vals(self.sleep)[3:], self.vals(self.otherpc)],
                    [(1, self.const(self.otherpc, self.inactive))],
                )
            ],
            self.vis(self.sleep, self.otherpc),
        )
        output[self.lf] = glyph("separator", " | ")
        output[self.overflow] = output[self.otherpc[self.overflow]] = glyph(
            "full", "[OUTPUT LIMIT] "
        )
        output[self.timeout] = output[self.otherpc[self.timeout]] = glyph(
            "watchdog", "[CPU LIMIT] "
        )
        output[self.otherpc[self.fault]] = glyph("errorB", "[RANGE] ")
        output[self.lit] = glyph("prompt", PROMPT)
        output[self.outmark] = glyph("divider", "  >  ")
        output[self.fault] = glyph("invalid", "[RANGE] ")
        output[self.done] = glyph("halted", "")
        output.update(
            dict.fromkeys(
                self.vis(self.dyn, self.rom_pc, [self.otherpc[v] for v in self.pc_all]),
                glyph("more", "[LIMIT] "),
            )
        )
        for d in (self.inp, self.used):
            output.update({v: glyph("literal" + str(k), chr(k or 59)) for k, v in d.items()})
        delimiters = [self.inp[0], self.used[0]]
        separator = glyph("input_separator", ";")
        self.input_colors[separator] = Color.SEPARATOR
        self.a.add(
            [
                self.a.rule(
                    delimiters, self.const(delimiters, separator), back=[[self.lit, separator]]
                )
            ],
            visible=[self.lit, *delimiters],
        )
        self.sub(output, tag="rlig")
        self.multi(self.messages)
        decode = [
            self.sub({v: part[int(chr(n), 16)] for n, v in printed.items()})
            for part in self.bitmap_parts
        ]
        self.a.add(
            [
                self.a.rule(
                    self.vals(printed), decode[i], back=[self.vals(self.bitmap_parts[i - 1])]
                )
                for i in range(1, 16)
            ]
            + [self.apply(self.vals(printed), [decode[0]])],
            self.vals(printed),
        )
        highlight_input(self.a, self.input_colors, glyph, separator)
        video.glyphs.scanout(video)
        active_screens = [v for v in video.screen if v != video.off]
        video.terminal.layout(output, separator, video.glyphs, active_screens)


__all__ = [
    "Effect",
    "GlyphField",
    "GlyphInput",
    "MachineBase",
    "cached",
]
