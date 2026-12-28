from collections import defaultdict

from src import debugger
from src.display.framebuffer import Framebuffer
from src.machine.isa import ABC, BASE, BRANCH, BYTES, HIABC, IMM, ROM_BRANCHES
from src.machine.native.core import GlyphField, cached
from src.machine.native.memory import MemoryMixin
from src.machine.shell import OutputRole


class ExecMixin(MemoryMixin):
    def advance(self, d: GlyphField, delta: int, *stops: int) -> int:
        """Update a cursor and its boundary flag in a single transaction."""
        step = self.move(d, d, lambda n: (n + delta) % len(d))
        before = [d[(k - delta) % len(d)] for k in stops]
        return self.action(
            [
                self.chain(
                    [self.pc_all, self.vals(self.F), before], [(1, self.put("f", 1)), (2, step)]
                ),
                self.chain(
                    [self.pc_all, self.vals(self.F), self.vals(d)],
                    [(1, self.put("f", 0)), (2, step)],
                ),
            ],
            [self.F, d],
        )

    def assemble(self, video: Framebuffer, stops: debugger.StopAddresses) -> int:
        handlers = {}

        def op(ch: str, *steps: int) -> None:
            handlers[ch] = list(steps)

        for c in "+-D":
            op(c, *self.carry_alu(c))
        op("_", self.fixed(self.word, [(k, self.put(k, 0)) for k in self.word]))
        op("U", self.mutate("a", lambda k: k + 32 if 65 <= k <= 90 else k))
        op('"', self.immediate('"'), self.zero_high())
        op("=", self.immediate("=", True))
        op("`", self.flag_if({k: self.reg[k][0] for k in self.word}))
        op("I", *self.io_input(stops.save))
        screen_guard = self.output_guard()
        generic_emit = self.emit_byte("a", self.shown)
        tagged_sites: dict[tuple[OutputRole, str], list[str]] = defaultdict(list)
        for offset, tag in self.shell.output_roles.items():
            tagged_sites[tag.role, tag.characters].append(self.rom_pc[offset])
        emit_rules = [
            self.apply(
                self.rom_pc[self.shell.labels["chrome_status"]],
                [self.send_byte("t", video.browser.status)],
            )
        ]
        for (role, characters), sites in tagged_sites.items():
            output = {ord(c): self.shown_roles[role][ord(c)] for c in characters}
            emit = self.emit_byte("a", output, generic_emit)
            emit_rules.append(self.apply(sites, [self.fixed("a", [("a", emit)])]))
        emit_rules.append(self.apply(self.pc_all, [self.fixed("a", [("a", generic_emit)])]))
        op("E", screen_guard, self.action(emit_rules, [self.A, self.blank]))
        op("#", screen_guard, self.newline())
        lanes = [
            self.table(
                [
                    self.a.rule(self.blank, self.const(self.blank, self.hexout[n]), back=[v])
                    for n, v in self.reg[k].items()
                ],
                self.vis(self.blank, self.reg[k]),
            )
            for k in reversed(self.word)
        ]
        writes = [*lanes, self.const(self.blank, self.lf)]
        checked = [
            step
            for k in reversed(self.word)
            for step in (screen_guard, self.send_byte(k, self.hexout))
        ]
        op(
            "O",
            self.action(
                [
                    self.chain([self.pc_all] + [self.blank] * len(writes), enumerate(writes, 1)),
                    self.apply(self.pc_all, [*checked, screen_guard, self.newline()]),
                ],
                [self.blank],
            ),
        )
        op("[", self.setreg("b", 0))
        op("]", self.advance(self.B, 1, 0))

        def bank_number(value: int) -> int:
            if value == 48 + self.BF_BANK:
                return self.BF_BANK
            return (value - 48) % self.SLOTS

        op("B", self.copy("a", "b", bank_number))
        for c, k in [("G", "code"), ("V", "b")]:
            op(c, self.copy(k, "a", lambda n: n + 48), self.zero_high())
        for c, k in [("C", "t"), ("Q", "q")]:
            op(c, self.copy(k, "a"), self.zero_high())
        for c, k in [("t", "t"), ("q", "q")]:
            op(c, self.copy("a", k))
        op("(", self.set_x(0))
        op(")", self.set_x(BASE))
        op(">", self.step_x(1))
        op("<", self.step_x(-1))
        op("{", self.setreg("y", 0))
        op("}", self.advance(self.Y, 1, self.RAM - 1))
        op("Y", self.copy("y", "s"))
        op("y", self.copy("s", "y"))
        swap_y = self.field("swapY", range(self.RAM))
        saved_y = self.reg["s"]
        take_saved = self.table(
            [
                self.chain(
                    [self.vals(swap_y)], [(0, self.const(swap_y, self.Y[n]))], ahead=[saved_y[n]]
                )
                for n in saved_y
            ],
            self.vis(swap_y, saved_y),
        )
        swap = self.action(
            [
                self.chain(
                    [self.pc_all, v, self.vals(saved_y)],
                    [(1, take_saved), (2, self.setv(saved_y, n))],
                )
                for n, v in swap_y.items()
            ],
            [swap_y, saved_y],
        )
        op("i", self.fixed("y", [("y", self.move(self.Y, swap_y))]), swap)
        op("d", self.copy("y", "a"), self.zero_high())
        op("2", self.copy("a", "y", lambda n: n % self.RAM))
        for c in ",.:":
            op(c, *self.access_ram(c))
        op("9", *handlers["}"], *handlers[","])
        handlers.update(self.access_disk())
        snapshot, switches = self.file_snapshot()
        op("o", *snapshot)
        op(
            "p",
            self.action(
                [
                    self.chain(
                        [self.pc_all, self.Y[y]] + [self.vals(self.ram)] * self.RAM,
                        [(j + 2, self.setv(self.ram, 0)) for j in range(y, self.RAM)],
                    )
                    for y in self.Y
                ],
                [self.Y, self.ram],
            ),
        )
        op("c", self.mutate("r", lambda n: n + 1 & 255))
        for opcode, key in (("e", "r"), ("b", "aux0")):
            op(
                opcode,
                self.mutate(key, lambda n: n - 1 & 255),
                self.flag_if({key: self.reg[key][0]}),
            )
        op("l", self.mutate("t", lambda n: n + 1 & 255))
        op("m", self.mutate("t", lambda n: n - 1 & 255))
        upper = [self.reg[k] for k in self.word[1:]]
        check_high = self.action(
            [
                self.chain([self.pc_all, self.vals(self.F)], [], ahead=[d[0] for d in upper]),
                self.chain([self.pc_all, self.vals(self.F)], [(1, self.put("f", 0))]),
            ],
            [self.F, *upper],
        )
        for c in "=:%":
            handlers[c].append(check_high)
        for c, src, dst in [
            ("R", self.private, self.word),
            ("W", self.word, self.private),
            ("w", self.word, self.aux),
            ("v", self.aux, self.word),
            ("L", "mnop", self.word),
            ("S", self.word, "mnop"),
        ]:
            steps = [self.copy_word(src, dst)]
            op(
                c,
                *(
                    [
                        self.action(
                            [self.apply(self.pc_all, steps, [self.reg["free"][0]])],
                            [self.reg["free"]],
                        )
                    ]
                    if c in "RW"
                    else steps
                ),
            )
        division = self.arithmetic(handlers)
        # The immediate selects a CPU extension or the existing video device.
        op(
            "\\",
            self.action(
                [
                    self.apply(self.pc_all, [division], [self.IM[ord("!")]]),
                    self.apply(self.pc_all, [video.request()]),
                ],
                [self.IM],
            ),
        )
        op("A", self.setreg("free", 0))
        op(
            "F",
            self.setreg("free", 1),
            self.fixed(self.private, [(k, self.put(k, 0)) for k in self.private]),
        )
        held = self.table(
            [
                self.chain(
                    [
                        self.pc_all,
                        self.vals(self.sleep)[1:],
                        self.vals(self.F),
                        self.B[i],
                        self.parked["code"][i],
                    ],
                    [(2, self.put("f", 1))],
                )
                for i in self.B
            ],
            self.vis(self.pc_all, self.sleep, self.F, self.B, self.parked["code"]),
        )
        op("K", self.flag_if({"b": [self.B[n] for n in self.files]}), held)
        op("P", self.spawn(stops.clear))
        op("X", self.copy("b", "code"), self.exec_bank())
        op("H", stops.save, self.const(self.pc_all, self.done))
        op("\x00", stops.save, self.const(self.pc_all, self.done))
        op("h", self.shutdown(video))
        op("f", *self.probe(False))
        op("g", *self.probe(True))
        op(
            "j",
            self.action(
                [
                    self.chain(
                        [
                            self.pc_all,
                            self.X_HI[0],
                            self.X_LO[n + BASE],
                            self.vals(self.reg["length"]),
                        ],
                        [(3, self.put("length", n))],
                    )
                    for n in range(self.CAP + 1)
                ],
                [self.X_HI, self.X_LO, self.reg["length"]],
            ),
        )
        op("k", self.setreg("length", 16))
        op("a", *self.allocate())
        inc = self.sub(self.next_pc)
        jump = self.sub({p: self.rom_pc.get(n, self.fault) for p, n in self.jump_target.items()})
        addr = {p: i for i, p in self.rom_pc.items()}
        retaddr = {p: addr[self.next_pc[p]] for p in self.group("&") if self.next_pc[p] in addr}
        call = self.action(
            [
                self.chain(
                    [p, self.vals(self.RET_HI), self.vals(self.RET_LO)],
                    [(1, self.setv(self.RET_HI, i // 32)), (2, self.setv(self.RET_LO, i % 32))],
                )
                for p, i in retaddr.items()
            ],
            [self.RET_HI, self.RET_LO],
        )
        ret = self.return_pc(self.rom_pc)
        rules = [
            *switches,
            self.apply(self.group("J"), [jump]),
            self.apply(self.group("&"), [call, jump]),
            self.apply(self.group("~"), [ret]),
        ]
        for c, v in [("T", 1), ("|", 0)]:
            rules.append(self.apply(self.group(c), [jump], [self.F[v]]))
        seeks = defaultdict(list)
        for p in self.group("^"):
            seeks[self.jump_target.get(p, 0)].append(p)
        for address, sites in seeks.items():
            rules.append(self.apply(sites, [self.set_x(address), inc]))
        reject = self.const(self.pc_all, self.rom_pc[self.shell.labels["error"]])
        expect = self.action(
            [self.apply(self.pc_all, [inc], [self.F[1]]), self.apply(self.pc_all, [reject])],
            [self.F],
        )
        rules.append(
            self.apply(self.group("0"), [*handlers["9"], self.immediate("0", True), expect])
        )
        for offset, text in self.rom_lines.items():
            pc = self.rom_pc[offset]
            write = self.multi(
                {self.blank: [*(self.shown[ord(ch)] for ch in text), self.lf]}, tag=None
            )
            send = self.action([self.chain([pc, self.blank], [(1, write)])], [self.blank])
            rules.append(self.apply(pc, [screen_guard, send, inc]))
        for (instruction, byte), sites in self.literal.items():
            if instruction == "\\":
                rules.append(
                    self.apply(sites, [self.setreg("im", byte), *handlers[instruction], inc])
                )
        for c, steps in handlers.items():
            if c != "\\" and self.group(c):
                rules.append(self.apply(self.group(c), steps + ([] if c in "Hh\x00X" else [inc])))
        rules.append(self.apply(self.pc_all, [inc]))
        standard = self.action(rules, [self.F])
        overrides = self.patch_router(standard, self.dynamic(handlers, True))
        timer = self.reg["fuel"]
        tick = self.sub(
            {v: self.budget[n - 1] if n > 1 else self.paused for n, v in self.budget.items()}
        )
        execute = [
            (1, self.move(timer, timer, lambda n: min(n + 1, self.USER_STEPS))),
            self.at(self.fetch()),
            self.at(self.dynamic(handlers)),
        ]
        ram_cycle = self.action(
            [
                self.chain([self.vals(self.dyn), self.vals(timer), self.budget[0]], [(2, tick)]),
                self.apply(
                    self.vals(self.dyn),
                    [self.const(self.dyn, self.timeout)],
                    [timer[self.USER_STEPS]],
                ),
                self.chain(
                    [self.vals(self.dyn), self.vals(timer)], execute, ahead=[self.unlimited]
                ),
                self.chain(
                    [self.vals(self.dyn), self.vals(timer), self.vals(self.budget)],
                    [(2, tick), *execute],
                ),
            ],
            [timer, self.step_state],
        )
        return self.table(
            [
                self.chain([self.pc_all], [], ahead=[self.paused]),
                self.apply(self.vals(self.dyn), [ram_cycle]),
                *overrides,
                self.apply(self.vals(self.rom_pc), [standard]),
            ],
            self.vis(self.pc_all, self.paused, self.reg["col0"], self.reg["col1"]),
        )

    def exec_bank(self) -> int:
        return self.action(
            [
                *[
                    self.apply(self.pc_all, [self.const(self.pc_all, self.rom_pc[pc])], [self.B[n]])
                    for n, pc in self.origins.items()
                ],
                self.apply(self.pc_all, [self.const(self.pc_all, self.dyn[0])]),
            ],
            [self.B],
        )

    def spawn(self, clear_pc: int) -> int:
        alloc = self.g("allocChild")
        expand = self.multi({alloc: [d[0] for d in self.parked.values()]}, tag=None)
        reserve = self.action([self.chain([self.pc_all, alloc], [(1, expand)])], [alloc])
        parked_code = self.parked["code"]
        regs = [d for k, d in self.parked.items() if k != "code"]
        clear = self.table(
            [
                self.chain(
                    [self.inactive, *[self.vals(d) for d in regs]],
                    [(j + 1, self.setv(d, 0)) for j, d in enumerate(regs)],
                )
            ],
            self.vis(self.inactive, *regs),
        )
        scrub = self.table(
            [
                self.chain(
                    [self.inactive] + [self.vals(self.ram)] * self.RAM,
                    [(j + 1, self.setv(self.ram, 0)) for j in range(self.RAM)],
                )
            ],
            self.vis(self.inactive, self.ram),
        )
        clear_draft = self.table(
            [self.chain([self.inactive, self.vals(self.draft["pen"])], [(1, self.put("pen", 0))])],
            self.vis(self.inactive, self.draft["pen"], self.ram),
        )
        start_child = self.table(
            [
                self.chain(
                    [
                        self.pc_all,
                        self.sleep[0],
                        self.vals(self.F),
                        self.B[n],
                        self.inactive,
                        self.vals(parked_code),
                    ],
                    [
                        (4, clear_pc),
                        (4, clear),
                        (4, scrub),
                        (4, clear_draft),
                        (5, self.setv(parked_code, n)),
                        (
                            4,
                            self.const(
                                self.inactive,
                                self.otherpc[
                                    self.rom_pc[self.origins[n]]
                                    if n in self.origins
                                    else self.dyn[0]
                                ],
                            ),
                        ),
                        (2, self.put("f", 1)),
                        (1, self.setv(self.sleep, 1)),
                    ],
                )
                for n in self.B
            ],
            self.vis(self.pc_all, self.sleep, self.F, self.B, self.inactive, parked_code),
        )
        return self.action(
            [self.apply(self.pc_all, [self.setreg("f", 0), reserve, start_child])], []
        )

    def schedule(self, cycle: int, video: Framebuffer) -> None:
        pcB = self.vals(self.otherpc)
        wake = self.sub({v: k for k, v in self.otherpc.items()})
        park = self.sub(
            {
                **self.otherpc,
                **{v: self.pendingB[k] for k, v in self.pendingPC.items()},
                **video.park,
            }
        )

        def swap(source: dict[str, GlyphField], dest: dict[str, GlyphField]) -> int:
            fields = [source[k] for k in self.parked]
            effects = [(i, self.move(source[k], dest[k])) for i, k in enumerate(self.parked)]
            return self.table([self.chain(map(self.vals, fields), effects)], self.vis(*fields))

        inputs = [self.anchor, self.sleep[1], pcB, self.vals(self.parked["f"])]
        act = [
            (2, wake),
            (3, swap(self.parked, self.reg)),
            (2, cycle),
            (3, swap(self.reg, self.parked)),
            (2, park),
        ]
        visible = self.vis(self.anchor, self.sleep, pcB, self.parked["f"])
        dispatch = self.table([self.chain(inputs, act)], visible)
        burst = []
        for step in act:
            burst.extend([step] * (self.QUANTUM if step == (2, cycle) else 1))
        solo = self.table([self.chain(inputs, burst)], visible)
        cleanup = self.table(
            [
                self.chain(
                    [
                        self.anchor,
                        self.sleep[1],
                        [
                            self.inactive,
                            self.otherpc[self.end],
                            self.otherpc[self.fault],
                            self.otherpc[self.timeout],
                            self.otherpc[self.overflow],
                        ],
                    ],
                    [(1, self.setv(self.sleep, 0))],
                ),
                self.chain(
                    [self.anchor, self.sleep[1], self.vals(self.pendingB)],
                    [(1, self.setv(self.sleep, 2))],
                ),
            ]
            + [
                self.chain(
                    [self.anchor, self.sleep[1], pcB, self.parked["blocked"][v + 1]],
                    [(1, self.setv(self.sleep, 3 + v))],
                )
                for v in range(2)
            ],
            self.vis(self.anchor, self.sleep, pcB, self.pendingB, self.parked["blocked"]),
        )
        release = self.table(
            [
                self.chain(
                    [
                        [self.done, self.end, self.fault, self.timeout, self.overflow],
                        self.sleep[2],
                        self.vals(self.pendingB),
                    ],
                    [
                        (1, self.setv(self.sleep, 1)),
                        (2, self.sub({v: self.otherpc[k] for k, v in self.pendingB.items()})),
                    ],
                )
            ],
            self.vis(self.anchor, self.sleep, self.pendingB),
        )
        unblock = self.table(
            [
                self.chain(
                    [self.anchor, self.sleep[3 + v]],
                    [(1, self.setv(self.sleep, 1))],
                    ahead=[self.reg["mailbox"][v]],
                )
                for v in range(2)
            ],
            self.vis(self.anchor, self.sleep, self.reg["mailbox"]),
        )
        bstep = self.table(
            [
                self.chain([self.anchor], [], ahead=[self.vals(self.sleep)[1:], self.paused]),
                self.apply(self.pc_all, [dispatch, cleanup], [self.sleep[1]]),
                self.apply(
                    [self.done, self.end, self.fault, self.timeout, self.overflow],
                    [release],
                    [self.sleep[2]],
                ),
                self.apply(self.anchor, [unblock], [[self.sleep[3], self.sleep[4]]]),
            ],
            self.vis(self.anchor, self.sleep, self.step_state),
        )
        block = self.table(
            [self.chain([self.anchor], [(0, cycle), (0, bstep)] * self.QUANTUM)], self.anchor
        )
        frozen = self.pendingPC | {
            p: self.g("stepHold." + p) for p in self.anchor if p not in self.pendingPC
        }
        suspend = self.sub(frozen)
        wakeable = self.table(
            [
                self.chain(
                    [self.anchor], [self.at(suspend)], ahead=[self.vals(self.sleep), self.paused]
                ),
                self.apply(self.pc_all, [block]),
                self.apply(self.anchor, [solo, cleanup], [self.sleep[1]]),
                self.apply(self.anchor, [release], [self.sleep[2]]),
            ],
            self.vis(self.anchor, self.sleep, self.step_state),
        )
        rounds = 16
        interval = 3
        start_index = len(self.a.features["rlig"])
        self.a.add([self.apply(self.anchor, [wakeable] * interval)])
        for pending in (video.wait, video.park):
            hold = {p: self.g("stepHold." + p) for p in pending.values()}
            frozen.update(hold)
            self.a.add(
                [self.a.rule(self.vals(pending), self.sub(hold), ahead=[self.paused])],
                self.vis(pending, self.step_state),
            )
        video.service()
        end_index = len(self.a.features["rlig"])
        self.a.repeat(start_index, end_index, rounds - 1)
        remaining = 32 - rounds
        tail = (self.STEPS // self.QUANTUM - rounds * interval) // remaining
        assert (interval * rounds + tail * remaining) * self.QUANTUM == self.STEPS
        next_index = len(self.a.features["rlig"])
        self.a.add([self.apply(self.anchor, [wakeable] * tail)])
        self.a.repeat(start_index + 1, end_index)
        self.a.repeat(next_index, len(self.a.features["rlig"]), remaining - 1)
        self.sub({v: k for k, v in frozen.items()}, tag="rlig")

    def peek_instruction(self, bank: int) -> int:
        """Temporarily address each instruction byte relative to the current PC."""
        lane, cursor = self.shared_scratch_lanes()[:2]
        reads = self.payload_digits(bank)

        # Keep the scratch byte adjacent to the cursor during both reads.
        # The destination register may be dozens of glyphs away.
        decoded = {n: lane[i] for i, n in enumerate(BYTES)}
        drop = self.multi({v: [] for v in lane.values()}, tag=None)

        def read(key: str, offset: int) -> int:
            address = self.multi(
                {v: [cursor[j + offset], lane[0]] for j, v in self.dyn.items()}, tag=None
            )
            dst = self.reg[key]
            latch = self.table(
                [
                    self.chain([self.vals(dst)], [(0, self.setv(dst, n))], back=[g])
                    for n, g in decoded.items()
                ],
                self.vis(dst, decoded),
            )
            restore = self.move(cursor, self.dyn, lambda j: j - offset)
            finish = self.table(
                [
                    self.chain(
                        [self.vals(cursor), self.vals(lane), self.vals(dst)],
                        [(2, latch), (1, drop), (0, restore)],
                    )
                ],
                self.vis(cursor, lane, dst),
            )
            return self.action([self.apply(self.vals(self.dyn), [address, *reads, finish])], [])

        imm, high = read("im", 1), read("high", 2)
        operands = self.action(
            [
                self.apply(
                    self.vals(self.dyn), [imm, high], [[self.IR[ord(c)] for c in BRANCH + "^"]]
                ),
                self.apply(self.vals(self.dyn), [imm], [[self.IR[ord(c)] for c in IMM]]),
            ],
            [self.IR],
        )
        # At EOF the legacy bus reads NUL. A jump beyond EOF stops
        # before fetching, preserving the last instruction in the debugger.
        slot = self.slots[bank]
        past_end = self.const(self.dyn, self.done)
        return self.action(
            [
                self.apply(
                    self.vals(self.dyn)[size + 1 :],
                    [past_end],
                    [self.vals(slot)] * (BASE + size) + [self.disk_end],
                )
                for size in range(self.CAP - 1)
            ]
            + [self.apply(self.vals(self.dyn), [read("ir", 0), operands])],
            [slot, self.disk_end],
        )

    def fetch(self) -> int:
        tags = [self.field("fetch" + str(i), (*BYTES, -1)) for i in range(3)]
        rules = []
        imm = self.read_byte(tags[1], "im")
        high = self.read_byte(tags[2], "high")

        def operands(op: str) -> list[tuple[int, int]]:
            if op in BRANCH + "^":
                return [self.at(imm), self.at(high)]
            if op in IMM:
                return [self.at(imm)]
            return []

        for n, slot in self.slots.items():
            if n <= self.FAST_PAYLOAD_BANKS:
                rules.append(
                    self.apply(
                        self.vals(self.dyn), [self.peek_instruction(n)], [self.reg["code"][n]]
                    )
                )
                continue
            slot = {**slot, -1: self.disk_end}
            choose = self.table(
                [
                    self.chain(
                        [self.dyn[j], *[self.vals(slot)] * (BASE + j + 3)],
                        [(1 + BASE + j + i, self.move(slot, d)) for i, d in enumerate(tags)],
                    )
                    for j in range(self.CAP)
                ]
                + [self.apply(self.vals(self.dyn), [self.const(self.dyn, self.done)])],
                self.vis(self.dyn, slot),
            )
            latch = self.action(
                [
                    self.chain(
                        [
                            self.vals(self.dyn),
                            self.vals(self.IR),
                            v,
                            self.vals(tags[1]),
                            self.vals(tags[2]),
                        ],
                        [
                            *operands(chr(max(code, 0))),
                            (1, self.put("ir", max(code, 0))),
                            *[(i + 2, self.move(d, slot)) for i, d in enumerate(tags)],
                        ],
                    )
                    for code, v in tags[0].items()
                ],
                [self.IR, *tags],
            )
            rules.append(self.apply(self.vals(self.dyn), [choose, latch], [self.reg["code"][n]]))
        return self.action(rules, [self.reg["code"]])

    def dynamic(self, base: dict[str, list[int]], patched: bool = False) -> int:
        handlers = base.copy()
        handlers['"'] = [self.copy("im", "a"), self.zero_high()]
        handlers["="] = [self.value_test(self.IM), *base["="][1:]]
        target = self.rom_pc if patched else self.dyn
        scope = self.vals(target)
        handlers["&"] = [self.link_reg(3)]
        handlers["~"] = [self.return_pc(target)]
        nxt = {
            d: self.sub({v: target.get(k + d, self.done) for k, v in target.items()})
            for d in [1, 2, 3]
        }
        jump, select_target, prefix = self.target_address(target)
        handlers["^"] = [self.seek_x()]
        rules = []
        if patched:
            shell_scope = self.vals(self.rom_pc)[: len(self.shell.code)]

            def branch(byte: str, op: str, width: int, target: list[int]) -> None:
                """Decode a patched vector or indexed branch using its actual width."""
                steps = target
                if op in "T|":
                    condition = self.action(
                        [
                            self.apply(shell_scope, target, [self.F[int(op == "T")]]),
                            self.apply(shell_scope, [nxt[width]]),
                        ],
                        [self.F],
                    )
                    steps = [condition]
                elif op == "&":
                    steps = [self.link_reg(width), *target]
                rules.append(self.apply(shell_scope, steps, [self.IR[ord(byte)]]))

            for byte, (op, label) in ROM_BRANCHES.items():
                branch(
                    byte, op, 1, [self.const(shell_scope, self.rom_pc[self.shell.labels[label]])]
                )
            for op, targets in self.shell.compact_targets.items():
                resolve = self.sub(
                    {
                        glyph: self.rom_pc[self.shell.labels[targets[i]]]
                        if i < len(targets)
                        else self.fault
                        for i, glyph in prefix.items()
                    }
                )
                branch(op, op, 2, [select_target, resolve])
        for c in "T|":
            cond = self.action(
                [self.apply(scope, [jump], [self.F[int(c == "T")]]), self.apply(scope, [nxt[3]])],
                [self.F],
            )
            rules.append(self.apply(scope, [cond], [self.IR[ord(c)]]))
        for op, src, dst, full in [("!", self.word, "uvwg", 0), ("?", "uvwg", self.word, 1)]:
            transfer = [self.copy_word(src, dst)]
            ready = self.action(
                [
                    self.apply(
                        scope,
                        [
                            *transfer,
                            self.setreg("mailbox", 1 - full),
                            self.setreg("blocked", 0),
                            nxt[1],
                        ],
                        [self.reg["mailbox"][full]],
                    ),
                    self.apply(scope, [self.setreg("blocked", 1 + full)]),
                ],
                [self.reg["mailbox"]],
            )
            rules.append(self.apply(scope, [ready], [self.IR[ord(op)]]))
        handlers["J"] = []
        for i, c in enumerate("0123456789abcdefghijklmnop"):
            rules.append(
                self.apply(scope, [self.const(target, target.get(i, self.done))], [self.IR[ord(c)]])
            )
        zero = self.action(
            [
                self.apply(scope, [nxt[2]], [self.reg[k][0] for k in self.sequence(self.word)]),
                self.apply(scope, [nxt[1]]),
            ],
            [self.reg[k] for k in self.word],
        )
        rules.append(self.apply(scope, [zero], [self.IR[ord("Z")]]))
        for c, actions in handlers.items():
            after = (
                [jump]
                if c in "J&"
                else []
                if c in "HX~\x00"
                else [nxt[2 if c in IMM else 3 if c == "^" else 1]]
            )
            rules.append(self.apply(scope, actions + after, [self.IR[ord(c)]]))
        rules.append(self.apply(scope, [nxt[1]]))
        return self.action(rules, [self.IR])

    def target_address(self, target: GlyphField) -> tuple[int, int, GlyphField]:
        prefix = self.field("br" + str(len(target)), range(len(HIABC)))
        hi = self.action(
            [
                self.apply(self.vals(target), [self.const(target, prefix[i])], [self.IM[ord(c)]])
                for i, c in enumerate(HIABC)
            ]
            + [self.apply(self.vals(target), [self.const(target, self.fault)])],
            [self.IM],
        )
        lo = self.table(
            [
                self.apply(
                    self.vals(prefix),
                    [self.sub({p: target.get(32 * n + i, self.fault) for n, p in prefix.items()})],
                    [self.HI[ord(c)]],
                )
                for i, c in enumerate(ABC)
            ]
            + [self.apply(self.vals(prefix), [self.const(prefix, self.fault)])],
            self.vis(prefix, self.HI),
        )
        return (self.action([self.apply(self.vals(target), [hi, lo])], []), hi, prefix)

    @cached
    def link_reg(self, width: int) -> int:
        """Save PC + instruction width, including the carry into the next row."""
        digits = []
        for part, scale in ((self.RET_HI, 32), (self.RET_LO, 1)):
            sites = defaultdict(list)
            for target in (self.rom_pc, self.dyn):
                for pc, glyph in target.items():
                    sites[(pc + width) // scale % len(part)].append(glyph)
            digits.append(
                self.action(
                    [
                        self.chain([ps, self.vals(part)], [(1, self.setv(part, n))])
                        for n, ps in sites.items()
                    ],
                    [part],
                )
            )
        return self.action([self.apply(self.pc_all, digits)], [])

    def return_pc(self, target: GlyphField) -> int:
        prefix = self.field("return" + str(len(target)), self.RET_HI)
        hi = self.action(
            [
                self.apply(self.vals(target), [self.const(target, prefix[j])], [v])
                for j, v in self.RET_HI.items()
            ],
            [self.RET_HI],
        )
        lo = self.table(
            [
                self.apply(
                    self.vals(prefix),
                    [self.sub({p: target.get(j * 32 + i, self.fault) for j, p in prefix.items()})],
                    [v],
                )
                for i, v in self.RET_LO.items()
            ],
            self.vis(prefix, self.RET_LO),
        )
        return self.action([self.apply(self.vals(target), [hi, lo])], [])
