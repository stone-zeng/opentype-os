from collections.abc import Callable, Mapping, Sequence
from itertools import product

from src.font.ot import GlyphSet
from src.machine.isa import BYTES
from src.machine.native.core import GlyphField, MachineBase, cached


class ALUMixin(MachineBase):
    def copy(self, src: str, dst: str, fn: Callable[[int], int] = lambda n: n) -> int:
        u, v = (self.reg[src], self.reg[dst])
        first = self.order.index(src) < self.order.index(dst)
        if len(u) < 128 or {src, dst} == {"a", "t"}:
            if first:
                lut = self.table(
                    [
                        self.chain([gv, self.vals(v)], [(1, self.setv(v, fn(i)))])
                        for i, gv in u.items()
                        if fn(i) in v
                    ],
                    self.vis(u, v),
                )
                return self.fixed([src], [(src, lut)])
            lut = self.table(
                [
                    self.chain([self.vals(v)], [(0, self.setv(v, fn(i)))], ahead=[gv])
                    for i, gv in u.items()
                    if fn(i) in v
                ],
                self.vis(u, v),
            )
            return self.fixed([dst], [(dst, lut)])
        return self.fixed(
            [src, dst],
            [
                (src, self.move(u, self.send)),
                (dst, self.const(v, self.empty)),
                (src if first else dst, self.write_link if first else self.read_link),
                (src, self.move(self.send, u)),
                (dst, self.move(self.receive, v, fn)),
            ],
        )

    def flag_if(self, conditions: Mapping[str, GlyphSet]) -> int:
        keys = self.sequence(conditions)
        return self.action(
            [
                self.chain(
                    [self.pc_all, self.vals(self.F)],
                    [(1, self.put("f", 1))],
                    ahead=[conditions[k] for k in keys],
                ),
                self.chain([self.pc_all, self.vals(self.F)], [(1, self.put("f", 0))]),
            ],
            [self.F, *[self.reg[k] for k in keys]],
        )

    def value_test(self, src: GlyphField) -> int:
        return self.action(
            [
                self.chain(
                    [self.pc_all, self.vals(self.F), self.A[n]], [(1, self.put("f", 1))], ahead=[v]
                )
                for n, v in src.items()
            ]
            + [self.chain([self.pc_all, self.vals(self.F)], [(1, self.put("f", 0))])],
            [self.F, self.A, src],
        )

    def immediate(self, op: str, compare: bool = False) -> int:
        rr = []
        for n in BYTES:
            pp = self.literal[op, n]
            if not pp:
                continue
            if compare:
                rr.append(
                    self.chain([pp, self.vals(self.F)], [(1, self.put("f", 1))], ahead=[self.A[n]])
                )
            else:
                rr.append(self.chain([pp, self.vals(self.A)], [(1, self.put("a", n))]))
        if compare:
            rr.append(self.chain([self.pc_all, self.vals(self.F)], [(1, self.put("f", 0))]))
        return self.action(rr, [self.F, self.A] if compare else [self.A])

    def carry_alu(self, op: str) -> list[int]:
        if op == "D":
            rules = []
            for bits in product((0, 1), repeat=3):
                ins = [
                    self.vals(self.reg[k])[b * 128 : b * 128 + 128]
                    for k, b in zip(self.word[:-1], bits, strict=True)
                ]
                acts = [
                    (i + 1, self.move(self.reg[k], self.reg[k], lambda n, c=c: (n * 2 + c) % 256))
                    for i, (k, c) in enumerate(zip(self.word, (0, *bits), strict=True))
                ]
                rules.append(
                    self.chain([self.pc_all, *ins, self.vals(self.reg[self.word[-1]])], acts)
                )
            return [self.action(rules, [self.reg[k] for k in self.word])]
        actions = []
        sign = 1 if op == "+" else -1
        for i in range(3, -1, -1):
            d = self.reg[self.word[i]]
            keys = self.word[: i + 1]
            cond = {k: self.reg[k][255 if sign == 1 else 0] for k in keys[:-1]}
            actions.append(
                self.fixed(
                    keys, [(self.word[i], self.move(d, d, lambda n: (n + sign) % 256))], cond
                )
            )
        return actions

    def copy_word(self, src: Sequence[str], dst: Sequence[str]) -> int:
        """A four-lane transfer only needs to locate the two words once."""
        # Read shared bytes directly from each destination. Moving back
        # and forth over both register banks for every byte is expensive.
        if "mnop" in (src, dst):
            transfers = []
            for u, v in zip(src, dst, strict=True):
                a, b = self.reg[u], self.reg[v]
                copy = self.table(
                    [
                        self.chain(
                            [self.empty],
                            [(0, self.const(self.empty, self.receive[n]))],
                            ahead=[g] if src == "mnop" else [],
                            back=[g] if dst == "mnop" else [],
                        )
                        for n, g in a.items()
                    ],
                    self.vis(a, self.empty),
                )
                transfers.extend(
                    [(v, self.const(b, self.empty)), (v, copy), (v, self.move(self.receive, b))]
                )
            return self.fixed(dst, transfers)
        effects = []
        for u, v in zip(src, dst, strict=True):
            first = self.order.index(u) < self.order.index(v)
            effects.extend(
                [
                    (u, self.move(self.reg[u], self.send)),
                    (v, self.const(self.reg[v], self.empty)),
                    (u if first else v, self.write_link if first else self.read_link),
                    (u, self.move(self.send, self.reg[u])),
                    (v, self.move(self.receive, self.reg[v])),
                ]
            )
        return self.fixed([*src, *dst], effects)

    @cached
    def zero_high(self) -> int:
        upper = [self.reg[k] for k in self.word[1:]]
        clear = self.fixed(self.word[1:], [(k, self.put(k, 0)) for k in self.word[1:]])
        return self.action(
            [
                self.apply(self.pc_all, [clear], [d[0] for d in upper[:i]] + [self.vals(field)[1:]])
                for i, field in enumerate(upper)
            ],
            upper,
        )

    def read_byte(self, src: GlyphField, k: str = "a") -> int:
        A = self.reg[k]
        load = self.table(
            [
                self.chain([self.vals(A)], [(0, self.setv(A, max(n, 0)))], ahead=[v])
                for n, v in src.items()
            ],
            self.vis(A, src),
        )
        return self.fixed([k], [(k, load)])

    def word_add(self, *, report_carry: bool = False) -> int:
        # Fixed arithmetic operations restore their lanes before another operation starts.
        wide = self.arithmetic_scratch(512)
        carry = self.table(
            [
                self.chain(
                    [self.vals(wide)],
                    [self.at(self.move(wide, wide, lambda v: (v + 1) % 512))],
                    back=[self.vals(wide)[256:]],
                )
            ],
            self.vals(wide),
        )
        steps = []
        for i, (key, src) in enumerate(zip(self.word, self.private, strict=True)):
            steps.append((key, self.move(self.reg[key], wide)))
            if i:
                steps.append((key, carry))
            rhs = self.reg[src]
            for scale in [1, 16]:
                rules = []
                for digit in range(1, 16):
                    delta = scale * digit
                    shift = self.move(wide, wide, lambda n, delta=delta: (n + delta) % 512)
                    match = [rhs[n] for n in self.D if n // scale % 16 == digit]
                    rules.append(self.apply(self.vals(wide), [shift], [match]))
                steps.append((key, self.table(rules, self.vis(wide, rhs))))
        restore = [(key, self.move(wide, self.reg[key], lambda n: n % 256)) for key in self.word]
        if not report_carry:
            return self.fixed(self.word, [*steps, *restore])

        # The last temporary lane retains the carry out of the high byte.
        carry_flag = self.action(
            [
                self.chain(
                    [
                        self.pc_all,
                        self.vals(self.F),
                        self.vals(wide),
                        self.vals(wide),
                        self.vals(wide),
                        self.vals(wide)[256:],
                    ],
                    [(1, self.put("f", 1))],
                ),
                self.chain([self.pc_all, self.vals(self.F)], [(1, self.put("f", 0))]),
            ],
            [self.F, wide],
        )
        return self.action(
            [
                self.chain(
                    [self.pc_all, self.vals(self.F), *[self.vals(self.reg[k]) for k in self.word]],
                    [(2 + self.word.index(key), lookup) for key, lookup in steps]
                    + [(0, carry_flag)]
                    + [(2 + self.word.index(key), lookup) for key, lookup in restore],
                )
            ],
            [self.F, *[self.reg[k] for k in self.word]],
        )

    def decimal_shift(self, divide: bool) -> int:
        wide = self.arithmetic_scratch(2560)
        steps = []
        keys = self.word[::-1] if divide else self.word
        for i, key in enumerate(keys):
            lane = self.reg[key]
            rules = []
            for carry in range(10 if i else 1):
                if divide:
                    op = self.move(lane, wide, lambda n, c=carry: n + 256 * c)
                    cond = {"ahead": [self.vals(wide)[carry::10]]} if i else {}
                else:
                    op = self.move(lane, wide, lambda n, c=carry: n * 10 + c)
                    cond = {"back": [self.vals(wide)[carry * 256 : carry * 256 + 256]]} if i else {}
                rules.append(self.chain([self.vals(lane)], [self.at(op)], **cond))
            steps.append((key, self.table(rules, self.vis(wide, lane))))
        if divide:
            digit = self.table(
                [
                    self.chain(
                        [
                            self.vals(wide)[i::10],
                            self.vals(wide),
                            self.vals(wide),
                            self.vals(wide),
                            self.vals(self.reg["t"]),
                        ],
                        [(4, self.put("t", i))],
                    )
                    for i in range(10)
                ],
                self.vis(wide, self.reg["t"]),
            )
            steps.append(("a", digit))
        reduce = (lambda v: v // 10) if divide else lambda v: v % 256
        steps.extend((key, self.move(wide, self.reg[key], reduce)) for key in self.word)
        return self.fixed(self.word, steps)

    def arithmetic(self, handlers: dict[str, list[int]]) -> int:
        add = self.word_add()
        invert = self.fixed(
            self.word,
            [(k, self.move(self.reg[k], self.reg[k], lambda n: 255 - n)) for k in self.word],
        )
        handlers["u"] = [add]
        handlers["s"] = [invert, add, invert]
        handlers["N"] = [invert, *handlers["+"]]
        handlers["M"] = [self.flag_if({"k": self.vals(self.reg["k"])[128:]})]
        handlers["x"] = [self.decimal_shift(False)]
        handlers["/"] = [self.decimal_shift(True)]
        handlers["r"] = [self.mutate("a", lambda n: n ^ 48)]
        handlers["z"] = [self.flag_if({"a": self.vals(self.A)[:10]})]
        handlers["'"] = [self.advance(self.Y, -1, 0)]
        multiply = [*handlers["w"], *handlers["_"]]
        double = handlers["D"][0]
        for key in reversed(self.aux):
            source = self.reg[key]
            byte_steps = []
            for bit in range(7, -1, -1):
                selected = [source[n] for n in self.D if n & 1 << bit]
                gated = self.action([self.apply(self.pc_all, [add], [selected])], [source])
                byte_steps.extend([double, gated])
            multiply.append(
                self.action(
                    [
                        self.chain(
                            [self.pc_all],
                            [],
                            ahead=[self.reg[k][0] for k in self.word] + [source[0]],
                        ),
                        self.apply(self.pc_all, byte_steps),
                    ],
                    [*[self.reg[k] for k in self.word], source],
                )
            )
        handlers["*"] = multiply

        # Unsigned long division. Shift the dividend left through AUX, filling
        # the freed low bits with quotient bits. ACC holds the remainder and P
        # the nonzero divisor. The carry from ~A + P indicates a borrow.
        carry_add = self.word_add(report_carry=True)
        divide = [*handlers["w"], *handlers["_"]]
        high = self.reg[self.aux[-1]]
        add_bit = self.action(
            [self.apply(self.pc_all, handlers["+"], [self.vals(high)[128:]])], [high]
        )
        double_aux = self.action(
            [
                self.chain(
                    [
                        self.pc_all,
                        *[
                            self.vals(self.reg[k])[b * 128 : b * 128 + 128]
                            for k, b in zip(self.aux[:-1], bits, strict=True)
                        ],
                        self.vals(self.reg[self.aux[-1]]),
                    ],
                    [
                        (
                            i + 1,
                            self.move(self.reg[k], self.reg[k], lambda n, c=c: (n * 2 + c) % 256),
                        )
                        for i, (k, c) in enumerate(zip(self.aux, (0, *bits), strict=True))
                    ],
                )
                for bits in product((0, 1), repeat=3)
            ],
            [self.reg[k] for k in self.aux],
        )
        undo = self.action([self.apply(self.pc_all, [add], [self.F[1]])], [self.F])
        low = self.reg[self.aux[0]]
        set_bit = self.fixed(
            ["f", self.aux[0]],
            [(self.aux[0], self.move(low, low, lambda n: n | 1))],
            {"f": self.F[0]},
        )
        # While both the remainder and the next dividend byte are zero,
        # eight quotient bits are known in advance for a nonzero divisor.
        bit_step = [double, add_bit, double_aux, invert, carry_add, invert, undo, set_bit]
        byte_step = self.action(
            [
                self.apply(self.pc_all, bit_step * 8, [self.reg[k][0] for k in self.private]),
                self.apply(
                    self.pc_all,
                    [double_aux] * 8,
                    [self.vals(self.reg[k]) for k in self.private] + [high[0]],
                ),
                self.apply(self.pc_all, bit_step * 8),
            ],
            [*[self.reg[k] for k in self.private], high],
        )
        leading = self.action(
            [
                self.apply(self.pc_all, [byte_step], [self.reg[k][0] for k in self.word]),
                self.apply(self.pc_all, bit_step * 8),
            ],
            [self.reg[k] for k in self.word],
        )
        divide.extend([leading] * 3 + bit_step * 8)
        divide.extend(handlers["v"])
        return self.action(
            [self.apply(self.pc_all, divide)],
            [self.F, *[self.reg[k] for k in (*self.word, *self.private, *self.aux)]],
        )
