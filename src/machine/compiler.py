"""Compile a NUL-terminated RAM program into writable bytecode during shaping.

Only the grammar and instruction templates are built in Python. Each invocation
of the device lexes, parses, relocates and bounds-checks the current RAM glyphs.
"""

from collections import defaultdict
from collections.abc import Sequence
from typing import TYPE_CHECKING

from fontTools.ttLib.tables.otBase import BaseTable

from src.font.ot import GlyphSet
from src.machine.isa import ABC, BYTES

if TYPE_CHECKING:
    from src.machine.native.core import GlyphInput, MachineBase


def constant(n: int) -> str:
    if n < 2:
        return "_" + "+" * n
    if n < 32:
        return '"' + chr(n ^ 48) + "r"
    if n < 127:
        return '"' + chr(n)
    if n == 127:
        return '"@D-'
    half = min(n // 2, 126)
    return '"' + chr(half) + "D" + "+" * (n - 2 * half)


# Relocation holes must be distinct from all printable immediates.
BACK, FORWARD, SHORT = "\x01", "\x02", "\x03"
LOAD = {"x": "L", "a": "Q", "b": ","}
STORE = {"x": "S", "a": "q", "b": "."}
KEYWORDS = ("hex", "out", "send", "recv", "px", "if", "do", "while", "nl")
PAIRS = ("+=", "-=", "*=", "++", "==", "!=", ">=")


class Compiler:
    def __init__(self, cpu: MachineBase) -> None:
        self.cpu = cpu
        self.pc = self.g("cursor")
        self.chain = cpu.chain
        self.sub = cpu.sub
        self.table = cpu.table
        self.lanes = iter(cpu.shared_scratch_lanes())
        self.raw = next(self.lanes)
        self.number = next(self.lanes)
        self.byte = next(self.lanes)
        self.pad = self.g("pad")
        self.gap = self.g("gap")
        self.failed = self.g("failed")
        self.stop = self.g("stop")
        self.begin = self.g("begin")
        self.end = self.g("end")
        self.top = self.g("top")
        self.accept = self.g("accept")
        self.blocks = {name: self.g("block." + name) for name in ("if", "while", "do")}
        self.states = [self.top, *self.blocks.values(), self.accept]
        self.tokens = {word: self.g(word) for word in (*KEYWORDS, *PAIRS)}
        self.tokens.update({c: self.raw[ord(c)] for c in "xab=+-*/<,{}"})
        self.variables = [self.tokens[k] for k in LOAD]
        self.atoms = [*self.number.values(), *self.variables]
        self.negative = [*next(self.lanes).values(), *[self.g("neg." + k) for k in LOAD]]
        self.operands = self.atoms + self.negative
        self.temps = [*self.raw.values(), *self.operands, *self.tokens.values(), self.end]
        self.priority = {s: self.g("priority." + s) for s in "+-"}
        self.temps.extend(self.priority.values())
        self.chunk_names = iter([g for _ in range(3) for g in next(self.lanes).values()])
        self.chunks: dict[str, str] = {}
        self.codes: dict[str, str] = {}
        loads = [constant(i) for i in self.number] + list(LOAD.values())
        self.loads = dict(zip(self.operands, loads + [s + "N" for s in loads], strict=True))
        self.label = self.g("label")
        self.exit = self.g("exit")
        self.back = self.g("back")
        self.forward = self.g("forward")
        self.short = self.g("short")

    def g(self, name: str) -> str:
        return self.cpu.g("cc." + name)

    def multi(self, mapping: dict[str, list[str]]) -> int:
        return self.cpu.multi(mapping, tag=None)

    def code(self, text: str) -> str:
        """Intern an instruction fragment."""
        if not text:
            return self.pad
        if text not in self.codes:
            name = next(self.chunk_names)
            self.codes[text] = name
            self.chunks[name] = text
        return self.codes[text]

    def replace(self, src: GlyphInput, dest: str) -> int:
        return self.cpu.const(src, dest)

    def sweep(self, rules: list[BaseTable], *, reverse: bool = False, padding: bool = False) -> int:
        """Visit all slots in order, including the unchanged filename prefix.

        Only the outer lookup counts physical slots. The nested rules can see
        adjacent tokens through consumed slots without moving any indices.
        """
        cpu = self.cpu
        scope = [*self.temps, self.pad]
        visible = scope if padding else self.temps
        step = self.table(rules, visible)
        slots = [*cpu.ram.values(), *scope]
        indices = range(1, cpu.RAM + 1)
        return cpu.action(
            [
                self.chain(
                    [cpu.pc_all] + [slots] * cpu.RAM,
                    [(i, step) for i in (reversed(indices) if reverse else indices)],
                )
            ],
            [slots],
        )

    def lex(self) -> list[int]:
        cpu, chain, t = self.cpu, self.chain, self.tokens
        raw = self.raw
        chars = list(raw.values())
        ram = list(cpu.ram.values())
        take = cpu.move(cpu.ram, raw)
        # A private end marker stays behind the work area even on bad input.
        last = self.multi({v: [raw[i], self.stop] for i, v in cpu.ram.items()})
        start = cpu.action(
            [
                chain(
                    [cpu.pc_all, cpu.Y[y]] + [ram] * cpu.RAM,
                    [(i + 2, take) for i in range(y, cpu.RAM - 1)] + [(cpu.RAM + 1, last)],
                )
                for y in cpu.Y
            ],
            [cpu.Y, ram],
        )
        trim = self.sweep(
            [
                chain([chars], [(0, self.replace(chars, self.pad))], back=[[self.end, self.pad]]),
                chain([raw[0]], [(0, self.replace(raw[0], self.end))]),
            ],
            padding=True,
        )
        space, quote = raw[32], raw[39]
        literal = {raw[i]: self.number[i] for i in range(32, 127) if i not in (39, 59)}
        omit = self.replace(chars, self.pad)
        digits = [raw[i] for i in range(48, 58)]
        # Fold decimal digits before discarding spaces. A quoted digit is
        # protected by its quotes until the end of this pass.
        rules = [
            chain([quote, literal.keys(), quote], [(0, omit), (1, self.sub(literal)), (2, omit)]),
        ]
        for word in (*KEYWORDS, *PAIRS):
            tail = [space] if word in KEYWORDS and word not in ("do", "nl") else []
            seq = [raw[ord(c)] for c in word]
            rules.append(
                chain(
                    seq,
                    [(0, self.replace(seq[0], t[word]))] + [(i, omit) for i in range(1, len(seq))],
                    ahead=tail,
                )
            )
        decimal = next(self.lanes)
        self.temps.extend(decimal.values())
        rules.append(
            chain([digits], [(0, self.sub({v: decimal[i] for i, v in enumerate(digits)}))])
        )
        tokenize = self.sweep(rules, padding=True)
        numbers = [
            chain(
                [decimal[n], list(decimal.values())[:10]],
                [
                    (0, self.replace(decimal[n], self.pad)),
                    (
                        1,
                        self.sub(
                            {
                                decimal[i]: decimal[10 * n + i] if 10 * n + i < 256 else raw[255]
                                for i in range(10)
                            }
                        ),
                    ),
                ],
            )
            for n in range(26)
        ]
        numbers.append(
            chain(
                [list(decimal.values())[26:]],
                [(0, self.replace(decimal, raw[255]))],
                ahead=[list(decimal.values())[:10]],
            )
        )
        numbers.append(chain([list(decimal.values())], [(0, cpu.move(decimal, self.number))]))
        fold = self.sweep(numbers, padding=True)
        minus = t["-"]
        # Keep exactly the two separators in a pixel argument list. This
        # distinguishes negative coordinates from infix subtraction.
        gap = self.gap
        self.temps.append(gap)
        gaps = self.sweep(
            [
                chain(
                    [space],
                    [(0, self.replace(space, gap))],
                    back=[self.atoms, *sign, head],
                    ahead=[[*self.atoms, minus]],
                )
                for head in (t["px"], gap)
                for sign in ([], [minus])
            ]
            + [chain([space], [(0, omit)])]
        )
        negate = self.sweep(
            [
                chain([minus], [], back=[self.operands]),
                chain(
                    [minus, self.atoms],
                    [(0, omit), (1, self.sub(dict(zip(self.atoms, self.negative, strict=True))))],
                ),
            ]
        )
        # Mark all addends preceding a higher-precedence term.
        priority = self.sweep(
            [
                chain(
                    [t[s]],
                    [(0, self.replace(t[s], self.priority[s]))],
                    ahead=[self.operands, [t["*"], t["/"], *self.priority.values()]],
                )
                for s in "+-"
            ],
            reverse=True,
        )
        # Insert before any leading padding so even a rejected source is
        # fully consumed. Select RAM[0] for b since exec inherits shell Y.
        starters = [*self.temps, self.pad, self.stop]
        first = self.multi({v: [self.pc, self.top, self.begin, v] for v in starters})
        init = cpu.action([chain([cpu.pc_all, starters], [(1, first)])], [starters])
        prologue = cpu.action(
            [
                chain(
                    [self.pc, self.begin],
                    [(1, self.multi({self.begin: [self.code("{"), self.begin]}))],
                    ahead=[[t["b"], self.negative[-1]]],
                )
            ],
            [self.begin, t["b"], self.negative[-1]],
        )
        return [start, trim, tokenize, fold, gaps, negate, priority, init, self.local([prologue])]

    def local(self, steps: list[int]) -> int:
        """Anchor repeated passes at the beginning of the RAM suffix.

        HarfBuzz charges for the full span of a match, including all filtered
        registers between the machine PC and the source.
        """
        return self.cpu.action(
            [self.chain([self.cpu.pc_all, self.pc], [(1, step) for step in steps])],
            [self.pc],
        )

    def load(self, suffix: str = "") -> int:
        return (
            self.multi({v: [self.code(s), self.code(suffix)] for v, s in self.loads.items()})
            if suffix
            else self.sub({v: self.code(s) for v, s in self.loads.items()})
        )

    def defer(self, signs: list[str], held: list[str], boundary: list[str]) -> int:
        """Move one signed addend past a product without a runtime spill.

        The original slot supplies the operand index in two parts. A filtered
        lookup skips already emitted code, so repeatedly inserting before the
        next operator preserves the order of all deferred terms.
        """
        cpu, chain = self.cpu, self.chain
        source = [
            *next(self.lanes).values(),
            *next(self.lanes).values(),
            *list(next(self.lanes).values())[: len(held) - 512],
        ]
        stage = self.sub(dict(zip(held, source, strict=True)))
        width = 32
        index = [self.g(f"index.{i}") for i in range(0, len(source), width)]
        high = self.table(
            [
                chain(
                    [source[i : i + width], index[0]],
                    [(1, self.replace(index[0], index[i // width]))],
                )
                for i in range(0, len(source), width)
            ],
            [*source, *index],
        )
        low = self.table(
            [
                chain(
                    [source[i::width], index],
                    [
                        (
                            1,
                            self.sub(
                                {
                                    index[j // width]: self.code(self.loads[self.operands[j + i]])
                                    for j in range(0, len(source) - i, width)
                                }
                            ),
                        )
                    ],
                )
                for i in range(width)
            ],
            [*source, *index],
        )
        rules = []
        for sign, op in zip(signs, ("u", "sN"), strict=True):
            insert = self.multi({v: [self.code("W"), index[0], self.code(op), v] for v in boundary})
            move = self.table(
                [
                    chain(
                        [source, boundary],
                        [(1, insert), (0, high), (0, low), (0, self.replace(source, self.pad))],
                    )
                ],
                [*source, *boundary],
            )
            rules.append(
                chain(
                    [self.pc, sign, held],
                    [(1, self.replace(sign, self.pad)), (2, stage), (2, move)],
                )
            )
        return cpu.action(rules, [signs, held])

    def parse(self) -> list[int]:
        """Consume the leftmost production. Completed fragments are invisible."""
        cpu, chain, t = self.cpu, self.chain, self.tokens
        atom, begin, pad = self.operands, self.begin, self.pad
        close, done = self.g("close"), self.g("done")
        want = [self.g("first." + s) for s in "+-"]
        more = [self.g("more." + s) for s in "+-"]
        signs = [self.g("defer." + s) for s in "+-"]
        held = [
            *next(self.lanes).values(),
            *next(self.lanes).values(),
            *[self.g(f"held.{i}") for i in range(len(atom) - 512)],
        ]
        delimiters = {t[","]: begin, t["}"]: close, self.end: self.g("finish")}
        finish = delimiters[self.end]
        boundary = [t["+"], t["-"], *delimiters]
        pending: dict[str, str] = {}
        rules = []

        def production(
            inputs: Sequence[GlyphSet], outputs: Sequence[str | int], ahead: Sequence[GlyphSet] = ()
        ) -> None:
            actions = [
                (i, out if isinstance(out, int) else self.replace(src, out))
                for i, (src, out) in enumerate(zip(inputs, outputs, strict=True), 1)
            ]
            # Expand from right to left so all original input indices remain valid.
            rules.append(chain([self.pc, *inputs], reversed(actions), ahead=ahead))

        def expression(head: list[str], suffix: str) -> None:
            marker = pending.setdefault(suffix, self.g(f"pending.{len(pending)}"))
            production([begin, *head], [marker, *[pad] * (len(head) - 1), want[0]])

        for word, op in (("hex", "O"), ("out", "E"), ("send", "!")):
            expression([t[word]], op)
        for name, load in LOAD.items():
            var, store = t[name], STORE[name]
            production([begin, var, t["++"]], [done, self.code(load + "+" + store), pad])
            # Two minus tokens also allow subtraction of a negative atom.
            production(
                [begin, var, t["-"], t["-"]], [done, self.code(load + "-" + store), pad, pad]
            )
            for op, n, one, combine in (
                ("+=", 1, "+", "u"),
                ("-=", 1, "-", "s"),
                ("*=", 2, "D", "*"),
            ):
                production(
                    [begin, var, t[op], self.number[n]],
                    [done, self.code(load + one + store), pad, pad],
                    [list(delimiters)],
                )
                expression([var, t[op]], "W" + load + combine + store)
            expression([var, t["="]], store)
            production([begin, t["recv"], var], [done, pad, self.code("?" + store)])
        production([begin, t["nl"]], [done, self.code("#")])
        gap = self.gap
        production(
            [begin, t["px"], atom, gap, atom, gap, atom],
            [done, pad, self.load(r"\X"), pad, self.load(r"\Y"), pad, self.load(r"\P")],
        )

        # A low-precedence operator marked by the reverse scan has a product
        # to its right. Evaluate that product first, then restore the addends.
        save = self.sub(dict(zip(atom, held, strict=True)))
        for sign, op in enumerate(self.priority.values()):
            production(
                [want, atom, op], [self.sub(dict(zip(want, signs, strict=True))), save, want[sign]]
            )
        production([want, atom], [self.sub(dict(zip(want, more, strict=True))), self.load()])
        for op, n, out in (("*", 2, "D"), ("+", 1, "+"), ("-", 1, "-")):
            state = more if op == "*" else more[0]
            rules.append(
                chain(
                    [self.pc, state, t[op], self.number[n]],
                    [
                        (2, self.replace(t[op], self.code(out))),
                        (3, self.replace(self.number[n], pad)),
                    ],
                )
            )
        for op, pre, post in (
            ("*", "W", "*"),
            ("/", "w", r"Wv\!"),
            ("+", "W", "u"),
            ("-", "W", "sN"),
        ):
            state = more if op in "*/" else more[0]
            rules.append(
                chain(
                    [self.pc, state, t[op], atom],
                    [(2, self.replace(t[op], self.code(pre))), (3, self.load(post))],
                )
            )

        # Delay the sign until after division (the VM divides unsigned).
        negate = self.multi({v: [self.code("N"), v] for v in boundary})
        normalize = cpu.action(
            [
                chain(
                    [self.pc, more[1], boundary], [(1, self.replace(more[1], more[0])), (2, negate)]
                )
            ],
            [more, boundary, t["*"], t["/"], *self.priority.values()],
        )
        flush = self.defer(signs, held, boundary)
        # Finish an expression by inserting its store/output at its delimiter.
        settle = cpu.action(
            [
                chain(
                    [self.pc, marker, list(delimiters)],
                    [
                        (1, self.replace(marker, pad)),
                        (
                            2,
                            self.multi(
                                {v: [self.code(text), after] for v, after in delimiters.items()}
                            ),
                        ),
                    ],
                )
                for text, marker in pending.items()
            ],
            [pending.values(), delimiters.keys()],
        )
        rules.append(
            chain(
                [self.pc, more[0], list(delimiters)], [(1, self.replace(more[0], pad)), (0, settle)]
            )
        )
        production([done, list(delimiters)], [pad, self.sub(delimiters)])

        syntax = list(dict.fromkeys([*self.temps, begin, close, done, *want, *more, finish]))
        control = self.control(syntax, close, done, finish, list(delimiters))
        rules.extend([cpu.apply(self.pc, [control], [head]) for head in (begin, close, finish)])
        advance = cpu.action(rules, [syntax])
        # Ignore completed fragments when looking for pending work, but
        # never look through an unconsumed operand or high-precedence op.
        reduce_sum = cpu.action(
            [cpu.apply(self.pc, [normalize, *[flush] * (cpu.RAM // 2)], [more, boundary])], [syntax]
        )
        self.temps.extend(
            [begin, close, done, *want, *more, finish, *pending.values(), *signs, *held]
        )
        return [reduce_sum, advance] * (cpu.RAM + 2)

    def control(
        self, syntax: list[str], close: str, done: str, finish: str, delimiters: list[str]
    ) -> int:
        """Keep the open block type beside the cursor. Only a top-level EOF can accept."""
        cpu, chain, t = self.cpu, self.chain, self.tokens
        rules = []

        def rule(
            state: str,
            inputs: list[GlyphSet],
            new: str,
            outputs: list[str | int],
            ahead: Sequence[GlyphSet] = (),
        ) -> None:
            rules.append(
                chain(
                    [self.pc, state, *inputs],
                    [
                        (1, self.replace(state, new)),
                        *[
                            (i, out if isinstance(out, int) else self.replace(src, out))
                            for i, (src, out) in enumerate(zip(inputs, outputs, strict=True), 2)
                        ],
                    ],
                    ahead=ahead,
                )
            )

        rule(self.top, [finish], self.accept, [self.code("H")])
        rule(
            self.top,
            [self.begin, t["do"], t["{"]],
            self.blocks["do"],
            [self.label, self.pad, self.begin],
        )
        # Even the smallest while needs five bytes of test, one body
        # byte, a back edge and HALT. Its start always fits a short jump.
        for kind in ("if", "while"):
            tail = (
                self.multi({close: [self.code(SHORT), self.exit, done]})
                if kind == "while"
                else self.multi({close: [self.exit, done]})
            )
            rule(self.blocks[kind], [close], self.top, [tail])
        variables = self.sub({t[k]: self.code(v) for k, v in LOAD.items()})
        for kind in ("if", "while", "do"):
            post = kind == "do"
            state, new = (self.blocks[kind], self.top) if post else (self.top, self.blocks[kind])
            head = [close, t["while"]] if post else [self.begin, t[kind]]
            start = self.label if kind == "while" else self.pad
            for compare, test, truth in (
                ("", "`", False),
                ("==", "s`", True),
                ("!=", "s`", False),
                ("<", "sNM", True),
                (">=", "sNM", False),
            ):
                branch = ("T" if post == truth else "|") + "0" + (BACK if post else FORWARD)
                args: list[GlyphSet] = [*head, self.variables]
                output: list[str | int] = [start, self.pad, variables]
                if compare:
                    args.extend([t[compare], self.operands])
                    output.extend([self.code("W"), self.load()])
                if post:
                    # The final operand also carries the loop test and the
                    # marker requiring a comma or EOF after the condition.
                    source = self.operands if compare else self.variables
                    output[-1] = self.multi(
                        {
                            v: [self.code(self.loads[v]), self.code(test + branch), done]
                            for v in source
                        }
                    )
                    rule(state, args, new, output, [delimiters])
                else:
                    op = t["{"]
                    rule(
                        state,
                        [*args, op],
                        new,
                        [*output, self.multi({op: [self.code(test + branch), self.begin]})],
                    )
        return cpu.action(rules, [self.states, syntax])

    def emit(self) -> list[int]:
        """Expand fragments from the left, retaining the PC at each label."""
        cpu, chain = self.cpu, self.chain
        count = cpu.field("cc.offset", range(cpu.CAP + 2))
        bad = count[cpu.CAP + 1]
        live = list(count.values())[:-1]
        initial = self.sub(dict.fromkeys(self.states, bad) | {self.accept: count[0]})
        reset = cpu.action([chain([self.pc, self.states], [(1, initial)])], [self.states])
        target = cpu.field("cc.target", range(cpu.CAP + 1))
        sites = [self.label, self.exit]
        values = list(target.values())
        refs = {BACK: self.back, FORWARD: self.forward, SHORT: self.short}
        templates = {
            g: [refs.get(c, self.byte[ord(c)]) for c in text] for g, text in self.chunks.items()
        }
        groups: dict[int, list[str]] = defaultdict(list)
        for g, seq in templates.items():
            groups[len(seq)].append(g)
        expand = self.multi(templates)
        rules = []
        for size, group in groups.items():
            add = self.sub({g: count.get(i + size, bad) for i, g in enumerate(live)})
            rules.append(chain([self.pc, live, group], [(1, add), (2, expand)]))
        rules.extend(
            chain([self.pc, v, sites], [(2, self.replace(sites, target[n]))])
            for n, v in enumerate(live)
        )
        work = list(dict.fromkeys([*self.temps, *self.chunks, *sites, self.pad]))
        discard = self.multi({key: [] for key in work})
        rules.extend(
            [
                chain([self.pc, live, self.pad], [(2, discard)]),
                chain(
                    [self.pc, list(count.values()), work],
                    [(1, self.replace(count, bad)), (2, discard)],
                ),
            ]
        )
        take = cpu.action(rules, [count, work])
        # Forward references see the end of this block. A back edge sees its
        # start, even with an adjacent block on either side.
        resolve = []
        for ref in refs.values():
            alphabet = ABC.lower()[:26] if ref == self.short else ABC
            patch = self.table(
                [
                    chain(
                        [ref],
                        [(0, self.replace(ref, self.byte[ord(alphabet[n])]))],
                        back=[] if ref == self.forward else [v],
                        ahead=[v] if ref == self.forward else [],
                    )
                    for n, v in target.items()
                    if n < len(alphabet)
                ],
                [ref, *values],
            )
            resolve.append(cpu.action([chain([self.pc, ref], [(1, patch)])], [ref]))
        drop = cpu.action(
            [chain([self.pc, values], [(1, self.multi({key: [] for key in values}))])], [values]
        )
        return [
            reset,
            *[take] * (3 * cpu.RAM),
            *resolve * (cpu.RAM // 4),
            *[drop] * (cpu.RAM // 2),
            *self.restore(count),
        ]

    def restore(self, count: dict[int, str]) -> list[int]:
        """Reconstitute the suffix as code and zero fill, or just zero fill."""
        cpu, chain = self.cpu, self.chain
        tail = cpu.field("cc.tail", range(1, cpu.RAM + 1))
        failed = self.failed
        sizes = list(count.values())
        check = cpu.action(
            [
                chain(
                    [self.pc, sizes],
                    [
                        (
                            1,
                            self.sub(
                                {
                                    v: tail.get(cpu.RAM - y - n, failed) if n <= cpu.CAP else failed
                                    for n, v in count.items()
                                }
                            ),
                        )
                    ],
                    back=[cpu.Y[y]],
                )
                for y in cpu.Y
            ],
            [count, cpu.Y],
        )
        data = [self.back, self.forward, self.short, *[self.byte[n] for n in BYTES]]
        write = cpu.move(self.byte, cpu.ram)
        erase = self.multi({key: [] for key in data})
        copy = cpu.action(
            [
                chain([self.pc, failed, data], [(2, erase)]),
                chain([self.pc, list(tail.values()), data], [(2, write)]),
            ],
            [tail, failed, data],
        )
        fill = {k: self.multi({self.stop: [cpu.ram[0]] * k}) for k in tail}
        finish = cpu.action(
            [
                chain([self.pc, v, self.stop], [(1, self.replace(v, self.accept)), (2, fill[n])])
                for n, v in tail.items()
            ],
            [tail, self.stop],
        )
        abort = cpu.action(
            [
                chain(
                    [self.pc, failed, self.stop],
                    [(2, fill[cpu.RAM - y])],
                    back=[cpu.Y[y]],
                )
                for y in cpu.Y
            ],
            [failed, cpu.Y, self.stop],
        )
        return [check, *[copy] * (cpu.CAP + 8), finish, abort]

    def instructions(self) -> list[int]:
        cpu = self.cpu
        lex = self.lex()
        # Split the passes so changes in buffer length are bounded per call.
        parse = self.local(self.parse())
        emit = self.local(self.emit())
        failed = self.failed
        drop = self.multi({v: [] for v in (self.pc, self.accept, failed)})
        retire = cpu.action(
            [
                self.chain(
                    [cpu.pc_all, cpu.vals(cpu.F), self.pc, state],
                    [(1, cpu.put("f", ok)), (3, drop), (2, drop)],
                )
                for ok, state in enumerate((failed, self.accept))
            ],
            [cpu.F, self.pc, failed, self.accept],
        )
        return [*lex, parse, emit, retire]
