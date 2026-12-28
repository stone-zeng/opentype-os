from collections import defaultdict
from collections.abc import Sequence

from fontTools.ttLib.tables.otBase import BaseTable

from src.machine.isa import ABC, BASE, BF_BANK, BRANCH, BYTES, HIABC, IMM, POOL, SIZE
from src.machine.native.alu import ALUMixin
from src.machine.native.core import GlyphField, GlyphInput, cached


class MemoryMixin(ALUMixin):
    def address(self, device: GlyphField, offset: str, base: int = 0, store: bool = False) -> int:
        ptr = self.reg[offset]
        size = self.RAM if device is self.ram else self.ROW
        indices = [n for n in ptr if base + n < size]
        if store:
            marker = self.g("storing_" + device[0])
            write = self.table(
                [
                    self.chain([marker], [(0, self.const(marker, device[n]))], back=[self.A[n]])
                    for n in device
                ]
                + [self.apply(marker, [self.const(marker, device[0])])],
                self.vis(marker, self.A),
            )
            effects = [self.const(device, marker), write]
        else:
            effects = [self.move(device, self.ram_bus if device is self.ram else self.bus)]
        rules = [
            self.chain(
                [ptr[j]] + [self.vals(device)] * (1 + base + j),
                [(1 + base + j, k) for k in effects],
            )
            for j in indices
        ]
        return self.table(rules, self.vis(ptr, device))

    def load_byte(self, device: GlyphField) -> int:
        return self.action(
            [
                self.chain(
                    [self.pc_all, self.vals(self.A), v],
                    [(1, self.put("a", n)), (2, self.move(self.bus, device))],
                )
                for n, v in self.bus.items()
            ]
            + [self.chain([self.pc_all, self.vals(self.A)], [(1, self.put("a", 0))])],
            [self.A, self.bus],
        )

    @cached
    def peek_ram(self) -> int:
        """Read RAM[Y] into the low byte without clearing the upper lanes."""
        return self.peek_byte(self.ram, self.Y, range(self.RAM))

    def access_ram(self, op: str) -> list[int]:
        if op == ".":
            return [self.fixed("y", [("y", self.address(self.ram, "y", store=True))])]
        if op == ",":
            return [self.peek_ram(), self.zero_high()]
        locate = self.fixed("y", [("y", self.address(self.ram, "y"))])
        restore = self.action(
            [
                self.chain(
                    [self.pc_all, self.vals(self.ram_bus)], [(1, self.move(self.ram_bus, self.ram))]
                )
            ],
            [self.ram_bus],
        )
        return [locate, self.value_test(self.ram_bus), restore]

    def probe(self, nonempty: bool) -> list[int]:
        """Probe the resident directory first, then the writable banks."""
        hit = self.field("bankHit", [BF_BANK, *self.slots])
        match = self.const(self.B[0], hit[BF_BANK])
        steps = [
            self.fixed(
                "ab", [("b", match)], {} if nonempty else {"a": self.A[ord(self.files[BF_BANK][0])]}
            )
        ]
        scans = []
        for i, slot in self.slots.items():
            before = [self.B[BF_BANK], *self.vals(self.B)[:i]]
            mark = self.const(before, hit[i])
            if nonempty:
                steps.append(
                    self.action(
                        [
                            self.chain(
                                [self.pc_all, before], [(1, mark)], ahead=[self.vals(slot)[1:]]
                            )
                        ],
                        [self.B, hit, slot],
                    )
                )
            else:
                scan = self.table(
                    [
                        self.chain([self.A[n], before], [(1, mark)], ahead=[value])
                        for n, value in slot.items()
                    ],
                    self.vis(self.A, self.B, hit, slot),
                )
                scans.append(("a", scan))
        if scans:
            steps.append(self.fixed("a", scans))
        steps.append(
            self.action(
                [
                    self.chain(
                        [self.pc_all, self.vals(self.F), self.vals(hit)],
                        [(1, self.put("f", 1)), (2, self.move(hit, self.B))],
                    ),
                    self.chain([self.pc_all, self.vals(self.F)], [(1, self.put("f", 0))]),
                ],
                [self.F, hit, self.B],
            )
        )
        return steps

    @cached
    def open_bank(self) -> int:
        """Expand the rest of a header on first use. Probes need only byte zero."""
        init = {i: self.g("init" + str(i)) for i in self.slots}
        expand = self.multi(
            {init[i]: [slot[0]] * (BASE - 1) for i, slot in self.slots.items()}, tag=None
        )
        rules = []
        for i, slot in self.slots.items():
            split = self.action(
                [self.chain([self.pc_all, self.vals(slot), init[i]], [(2, expand)])],
                [slot, init[i]],
            )
            rules.append(self.apply(self.pc_all, [split], [self.B[i]]))
        return self.action(rules, [self.B])

    @cached
    def allocate(self) -> list[int]:
        """Reserve a replacement body in the shared pool, returning success in F.

        A mark filter exposes just the selected bank's cells in physical order,
        even when other files occupy the holes. Check space including the old
        body before returning any cells. The end marker hides the EOF padding.
        """
        length = self.reg["length"]
        assert POOL % self.PAGE_SIZE == 0 and self.PAGE_SIZE >= self.CAP
        grow = self.multi({self.page: [self.unused] * self.PAGE_SIZE}, tag=None)
        expand = self.action([self.chain([self.pc_all, self.page], [(1, grow)])], [self.page])
        prepare = self.action(
            [
                self.chain([self.pc_all, size], [], ahead=[self.unused] * n)
                for n, size in length.items()
            ]
            + [self.apply(self.pc_all, [expand])],
            [length, self.unused],
        )
        rules = []
        for i, slot in self.slots.items():
            header = [self.vals(slot)] * BASE
            available = self.vis(slot, self.unused)
            check = self.action(
                [
                    self.chain(
                        [self.pc_all, self.vals(self.F), size],
                        [(1, self.put("f", 1))],
                        ahead=[available] * (BASE + n),
                    )
                    for n, size in length.items()
                ],
                [self.F, length, slot, self.unused, self.disk_end],
            )
            release = self.const(slot, self.unused)
            clear = self.action(
                [self.chain([self.pc_all, self.F[1]], [], ahead=[*header, self.disk_end])]
                + [
                    self.chain(
                        [self.pc_all, self.F[1], *header] + [self.vals(slot)] * n,
                        [(2 + BASE + j, release) for j in range(n)],
                    )
                    for n in range(self.CAP, 0, -1)
                ],
                [self.F, slot, self.disk_end],
            )
            claim = self.const(self.unused, slot[0])
            reserve = self.action(
                [
                    self.chain(
                        [self.pc_all, self.F[1], size] + [self.unused] * n,
                        [(3 + j, claim) for j in range(n)],
                    )
                    for n, size in length.items()
                    if n
                ],
                [self.F, length, self.unused],
            )
            rules.append(self.apply(self.pc_all, [check, clear, reserve], [self.B[i]]))
        return [self.open_bank(), prepare, self.setreg("f", 0), self.action(rules, [self.B])]

    def compare_name(self, slot: GlyphField, offsets: Sequence[int]) -> int:
        """Compare ACC with a name byte without copying either onto the disk bus."""
        rules = []
        for shift in range(max(slot).bit_length()):
            mask = 1 << shift
            for bit in (0, mask):
                acc = [v for n, v in self.A.items() if n & mask == bit]
                data = [v for n, v in slot.items() if n & mask != bit]
                for j in offsets:
                    ahead = [acc, self.X_LO[j]] + [self.vals(slot)] * j + [data]
                    rules.append(
                        self.chain(
                            [self.pc_all, self.vals(self.F)], [(1, self.put("f", 0))], ahead=ahead
                        )
                    )
        for j in offsets:
            ahead = [[self.A[n] for n in slot], self.X_LO[j]] + [self.vals(slot)] * (j + 1)
            rules.append(
                self.chain([self.pc_all, self.vals(self.F)], [(1, self.put("f", 1))], ahead=ahead)
            )
        rules.append(self.chain([self.pc_all, self.vals(self.F)], [(1, self.put("f", 0))]))
        return self.action(rules, [self.F, self.A, self.X_LO, slot])

    # Each fast bank trades lookup space for shorter reads in both the
    # instruction decoder and the shell. Other banks use the ordinary bus.
    FAST_PAYLOAD_BANKS = 2

    @cached
    def payload_digits(self, bank: int) -> list[int]:
        """Decode a byte with at most two successful long-distance matches.

        The 96 possible values fit in two base-ten digits. The zero index
        doubles as implicit EOF when the indexed body cell does not exist.
        """
        slot = self.slots[bank]
        lane, cursor = self.shared_scratch_lanes()[:2]
        reads = []
        for scale in (10, 1):
            rules = []
            for digit in range(1, 10):
                group = [slot[n] for i, n in enumerate(BYTES) if i // scale % 10 == digit]
                put = self.move(lane, lane, lambda i, delta=digit * scale: i + delta)
                rules.extend(
                    self.chain(
                        [cursor[j], self.vals(lane)],
                        [(1, put)],
                        ahead=[self.vals(slot)] * (BASE + j) + [group],
                    )
                    for j in range(self.CAP + 2)
                )
            reads.append(self.table(rules, self.vis(cursor, lane, slot)))
        return reads

    def peek_payload(self, bank: int, offsets: range) -> int:
        lane, cursor = self.shared_scratch_lanes()[:2]
        decode = self.sub({lane[i]: self.A[n] for i, n in enumerate(BYTES)})
        drop = self.multi({g: [] for g in cursor.values()}, tag=None)
        finish = self.table(
            [self.chain([self.vals(cursor), self.vals(lane)], [(1, decode), (0, drop)])],
            self.vis(cursor, lane),
        )
        reads = self.payload_digits(bank)
        return self.action(
            [
                self.chain(
                    [self.pc_all, self.vals(self.A), self.X_LO[j]],
                    [
                        (
                            1,
                            self.multi(
                                {g: [cursor[j - BASE], lane[0]] for g in self.A.values()}, tag=None
                            ),
                        ),
                        *[(1, k) for k in reads],
                        (1, finish),
                    ],
                )
                for j in offsets
            ],
            [self.A, self.X_LO],
        )

    def access_disk(self) -> dict[str, list[int]]:
        select = self.action(
            [
                self.chain(
                    [self.pc_all, self.B[i], self.vals(self.X_LO)], [(2, self.address(slot, "xlo"))]
                )
                for i, slot in self.slots.items()
            ],
            [self.B, self.X_LO],
        )
        full_reads, fast_banks = (3, 6)
        prefix_offsets = (1, 2, 3)
        fast = []
        zero_offsets = (*range(1, 11), BASE, BASE + 1)
        zeros = []
        names = []
        load = self.action(
            [
                self.apply(self.pc_all, [self.load_byte(slot)], [self.B[i]])
                for i, slot in self.slots.items()
            ],
            [self.B],
        )
        for i, slot in self.slots.items():
            first = self.table(
                [
                    self.a.rule(self.vals(self.A), self.put("a", n), ahead=[v])
                    for n, v in slot.items()
                ],
                self.vis(self.A, slot),
            )
            payload = []
            if i <= fast_banks:
                prefix = self.compare_name(slot, prefix_offsets)
                names.append(
                    self.apply(
                        self.pc_all, [prefix], [self.B[i], [self.X_LO[j] for j in prefix_offsets]]
                    )
                )
                offsets = range(BASE, self.ROW if i <= full_reads else BASE + 1)
                payload.append(
                    self.apply(
                        self.pc_all,
                        [
                            self.peek_payload(i, offsets)
                            if i <= self.FAST_PAYLOAD_BANKS
                            else self.peek_byte(slot, self.X_LO, offsets)
                        ],
                        [self.vals(self.A), [self.X_LO[j] for j in offsets]],
                    )
                )
            decode = self.action(
                [
                    self.chain([self.pc_all, self.vals(self.A), self.X_LO[0]], [(1, first)]),
                    *[
                        self.chain(
                            [self.pc_all, self.vals(self.A), self.X_LO[j]],
                            [(1, self.put("a", 0))],
                            ahead=[self.vals(slot)] * j + [slot[0]],
                        )
                        for j in (1, 10)
                    ],
                    self.chain(
                        [self.pc_all, self.vals(self.A), self.X_LO[10]],
                        [(1, self.put("a", ord("/")))],
                        ahead=[self.vals(slot)] * 10 + [slot[ord("/")]],
                    ),
                    *payload,
                    self.apply(self.pc_all, [select, load]),
                ],
                [self.A, self.X_LO, slot],
            )
            fast.append(self.apply(self.pc_all, [decode], [self.B[i]]))
            checks = []
            for j in zero_offsets:
                prefix = [self.X_LO[j]] + [self.vals(slot)] * j
                inputs = [self.pc_all, self.vals(self.F)]
                ahead = [self.vals(slot)[1:]]
                if i <= full_reads:
                    ahead = prefix + ahead
                else:
                    inputs += prefix
                checks.append(self.chain(inputs, [(1, self.put("f", 0))], ahead=ahead))
            checks.append(self.chain([self.pc_all, self.vals(self.F)], [(1, self.put("f", 1))]))
            zero = self.action(checks, [self.F, self.X_LO, slot])
            zeros.append(self.apply(self.pc_all, [zero], [self.B[i]]))
        zero_test = self.action(zeros, [self.B])
        read = self.action(fast, [self.B])
        compare = self.action(
            [
                self.chain(
                    [self.pc_all, self.vals(self.F), self.A[n]], [(1, self.put("f", 1))], ahead=[v]
                )
                for n, v in self.bus.items()
            ]
            + [
                self.chain(
                    [self.pc_all, self.vals(self.F)],
                    [(1, self.put("f", 0))],
                    ahead=[self.vals(self.A), self.vals(self.bus)],
                ),
                self.chain(
                    [self.pc_all, self.vals(self.F)], [(1, self.put("f", 1))], ahead=[self.A[0]]
                ),
                self.chain([self.pc_all, self.vals(self.F)], [(1, self.put("f", 0))]),
            ],
            [self.F, self.A, self.bus],
        )
        restore = self.action(
            [
                self.chain(
                    [self.pc_all, self.B[i], self.vals(self.bus)], [(2, self.move(self.bus, slot))]
                )
                for i, slot in self.slots.items()
            ],
            [self.B, self.bus],
        )
        name_test = self.action(
            [*names, self.apply(self.pc_all, [select, compare, restore])], [self.B, self.X_LO]
        )
        test = self.action(
            [
                self.apply(
                    self.pc_all, [zero_test], [self.A[0], [self.X_LO[j] for j in zero_offsets]]
                ),
                self.apply(self.pc_all, [name_test]),
            ],
            [self.A, self.X_LO],
        )

        def rom_access(blob: str) -> tuple[int, int]:
            loads, tests = ([], [])
            for page, high in self.X_HI.items():
                groups = defaultdict(list)
                start = 256 * page
                for i, char in enumerate(blob[start : start + 256].ljust(256, "\x00")):
                    groups[ord(char)].append(self.X_LO[i])
                get = self.table(
                    [
                        self.chain([self.vals(self.A)], [(0, self.put("a", n))], ahead=[xs])
                        for n, xs in groups.items()
                    ],
                    self.vis(self.A, self.X_LO),
                )
                compare = self.action(
                    [
                        self.chain(
                            [self.pc_all, self.vals(self.F), self.A[n]],
                            [(1, self.put("f", 1))],
                            ahead=[xs],
                        )
                        for n, xs in groups.items()
                    ]
                    + [self.chain([self.pc_all, self.vals(self.F)], [(1, self.put("f", 0))])],
                    [self.F, self.A, self.X_LO],
                )
                loads.append(self.chain([self.pc_all, self.vals(self.A)], [(1, get)], ahead=[high]))
                tests.append(self.apply(self.pc_all, [compare], [high]))
            return (self.action(loads, [self.A, self.X_HI]), self.action(tests, [self.X_HI]))

        get, cmp = rom_access(self.files[0])
        app_get, app_cmp = rom_access(self.files[BF_BANK])
        store = self.action(
            [
                self.chain(
                    [self.pc_all, self.B[i], self.vals(self.X_LO)],
                    [(2, self.address(slot, "xlo", store=True))],
                )
                for i, slot in self.slots.items()
            ],
            [self.B, self.X_LO],
        )
        open_header = self.action(
            [
                self.apply(self.vals(self.dyn), [self.open_bank()]),
                self.apply(self.pc_all, [self.open_bank()], [self.X_LO[0]]),
            ],
            [self.X_LO],
        )
        valid = self.vals(self.X_LO)[: self.ROW]

        def route(rom: list[int], app: int, ops: list[int]) -> int:
            return self.action(
                [
                    self.apply(self.pc_all, rom, [self.B[0]]),
                    self.apply(self.pc_all, [app], [self.B[BF_BANK]]),
                    self.apply(self.pc_all, ops, [self.vals(self.B), self.X_HI[0], valid]),
                    self.apply(self.pc_all, [self.const(self.pc_all, self.fault)]),
                ],
                [self.B, self.X_HI, self.X_LO],
            )

        return {
            "@": [route(self.read_patch(get, False), app_get, [read]), self.zero_high()],
            "%": [route(self.read_patch(cmp, True), app_cmp, [test])],
            "$": [
                route(
                    [self.write_patch()], self.const(self.pc_all, self.fault), [open_header, store]
                )
            ],
        }

    def file_snapshot(self) -> tuple[list[int], list[BaseTable]]:
        """Take a read-only copy of the current payload for indexed byte loads.

        The copy sits next to the original bytes, even for a fragmented file.
        Each subsequent load only looks ahead, avoiding a round trip to disk.
        """
        cache = self.field("cache", BYTES)
        empty = self.multi({v: [] for v in cache.values()}, tag=None)
        discard = self.action(
            [
                self.chain(
                    [self.pc_all] + [self.vals(cache)] * n, [(j, empty) for j in range(n, 0, -1)]
                )
                for n in range(self.CAP, 0, -1)
            ],
            [cache],
        )
        load = self.multi(
            {v: [v, cache[n]] for slot in self.slots.values() for n, v in slot.items()}, tag=None
        )

        def window(slot: GlyphField, start: int, stop: int) -> int:
            return self.action(
                [
                    self.chain(
                        [self.pc_all] + [self.vals(slot)] * (BASE + n),
                        [(BASE + j, load) for j in range(n, start, -1)],
                    )
                    for n in range(stop, start, -1)
                ],
                [slot],
            )

        rules = [
            self.apply(
                self.pc_all, [window(slot, 0, 16), window(slot, 16, self.CAP)], [self.B[bank]]
            )
            for bank, slot in self.slots.items()
        ]
        return ([discard, self.action(rules, [self.B])], self.cached_switches(cache))

    def cached_switches(self, cache: GlyphField) -> list[BaseTable]:
        """Decode inline switch tables using the same absolute PCs as JUMP."""

        def target(pos: int) -> int:
            address = HIABC.index(self.PROG[pos]) * 32 + ABC.index(self.PROG[pos + 1])
            return self.const(self.pc_all, self.rom_pc[address])

        switches = []
        for bank, program in self.resident.items():
            for offset in program.switches:
                pos = self.origins[bank] + offset
                pc = self.rom_pc[pos]
                default, eof = (target(pos + 1), target(pos + 3))
                cases = {}
                j = pos + 5
                while self.PROG[j] != "\x00":
                    cases[cache[ord(self.PROG[j])]] = target(j + 1)
                    j += 3
                branches = []
                for j in range(self.CAP):
                    prefix = [self.X_HI[0], self.X_LO[BASE + j]] + [self.vals(cache)] * j
                    for byte, jump in cases.items():
                        branches.append(self.apply(pc, [jump], [*prefix, byte]))
                    branches.append(self.apply(pc, [default], [*prefix, self.vals(cache)]))
                branches.append(self.apply(pc, [eof]))
                switches.append(
                    self.apply(
                        pc, [self.table(branches, self.vis(pc, self.X_HI, self.X_LO, cache))]
                    )
                )
        return switches

    def peek_byte(self, data: GlyphField, ptr: GlyphField, offsets: Sequence[int]) -> int:
        """Read an indexed byte by lookahead, leaving its storage undisturbed."""
        read = [self.setv(self.A, 0)]
        # RAM is on the hot path for both shell parsing and file transfers.
        # Decode two bits together to halve the worst-case successful reads.
        width = 2 if data is self.ram else 1
        for shift in range(0, max(data).bit_length(), width):
            mask = ((1 << width) - 1) << shift
            rules = []
            for value in range(1, 1 << width):
                bits = value << shift
                group = [v for n, v in data.items() if n & mask == bits]
                put = self.move(self.A, self.A, lambda n, bits=bits: n | bits)
                rules.extend(
                    self.chain(
                        [self.vals(self.A)],
                        [(0, put)],
                        ahead=[ptr[j]] + [self.vals(data)] * j + [group],
                    )
                    for j in offsets
                )
            read.append(self.table(rules, self.vis(self.A, ptr, data)))
        return self.fixed("a", [("a", k) for k in read])

    def set_x(self, n: int) -> int:
        high, low = divmod(n, 256)
        return self.fixed(
            ["xhi", "xlo"],
            [("xhi", self.setv(self.X_HI, high)), ("xlo", self.setv(self.X_LO, low))],
        )

    def step_x(self, delta: int) -> int:
        """Advance modulo SIZE. NEXT flags both end markers, PREV preserves F."""
        forward = delta > 0
        fields = [self.F, self.X_HI, self.X_LO] if forward else [self.X_HI, self.X_LO]
        hi_pos, lo_pos = (len(fields) - 1, len(fields))
        prefix = [self.pc_all, self.vals(self.F)] if forward else [self.pc_all]
        rules = []

        def case(
            high: GlyphInput, low: GlyphInput, effects: list[tuple[int, int]], flag: int = 0
        ) -> None:
            updates = [(1, self.put("f", flag))] if forward else []
            rules.append(self.chain([*prefix, self.vals(high), self.vals(low)], updates + effects))

        last, end_byte = divmod(SIZE - 1, 256)
        step = self.move(self.X_LO, self.X_LO, lambda n: (n + delta) % 256)
        if forward:
            case(
                self.X_HI[last],
                self.X_LO[end_byte],
                [(hi_pos, self.setv(self.X_HI, 0)), (lo_pos, self.setv(self.X_LO, 0))],
            )
            case(self.X_HI[0], self.X_LO[self.ROW - 2], [(lo_pos, step)], 1)
            case(self.X_HI[last], self.X_LO[end_byte - 1], [(lo_pos, step)], 1)
        else:
            case(
                self.X_HI[0],
                self.X_LO[0],
                [(hi_pos, self.setv(self.X_HI, last)), (lo_pos, self.setv(self.X_LO, end_byte))],
            )
        carry = self.move(self.X_HI, self.X_HI, lambda n: n + delta)
        case(
            self.vals(self.X_HI),
            self.X_LO[255 if forward else 0],
            [(hi_pos, carry), (lo_pos, step)],
        )
        case(self.vals(self.X_HI), self.vals(self.X_LO), [(lo_pos, step)])
        return self.action(rules, fields)

    @cached
    def seek_x(self) -> int:
        """Decode an absolute base-32 operand into the two byte lanes of X."""
        row = self.field("seek", range(8))
        first = self.action(
            [
                self.chain(
                    [self.pc_all, self.vals(self.X_HI), self.vals(self.X_LO)],
                    [(1, self.setv(self.X_HI, i // 8)), (2, self.const(self.X_LO, row[i % 8]))],
                    ahead=[self.IM[ord(c)]],
                )
                for i, c in enumerate(HIABC)
            ],
            [self.X_HI, self.X_LO, self.IM],
        )
        second = self.action(
            [
                self.chain(
                    [self.pc_all, self.vals(self.X_HI), self.vals(row)],
                    [(2, self.move(row, self.X_LO, lambda k, i=i: k * 32 + i))],
                    ahead=[self.HI[ord(c)]],
                )
                for i, c in enumerate(ABC)
            ]
            + [
                self.chain(
                    [self.pc_all, self.vals(self.X_HI), self.vals(row)],
                    [(1, self.setv(self.X_HI, 0)), (2, self.const(row, self.X_LO[0]))],
                )
            ],
            [self.X_HI, row, self.HI],
        )
        return self.action([self.apply(self.pc_all, [first, second])], [])

    def install_overlay(self) -> list[str]:
        for i in range(2):
            self.reg[f"col{i}"] = self.field(f"patchCol{i}", range(self.STRIDE + 1))
            self.reg[f"row{i}"] = self.field(
                f"patchRow{i}", range((SIZE + self.STRIDE - 1) // self.STRIDE)
            )
            self.reg[f"byte{i}"] = self.field(f"patchVal{i}", range(256))
        return [self.reg[f"col{i}"][self.STRIDE] for i in range(2)]

    def patch_rows(self, field: GlyphField, emit: int | None = None) -> int:
        """Select the 128-byte half-page containing X, including the short final row."""
        rules = []
        for v, row in field.items():
            start = v % 2 * self.STRIDE
            addr = [self.X_HI[v // 2], self.vals(self.X_LO)[start : start + self.STRIDE]]
            if emit is None:
                rules.append(
                    self.chain([self.pc_all, *addr, self.vals(field)], [(3, self.setv(field, v))])
                )
            else:
                rules.append(self.apply(self.pc_all, [emit], [*addr, row]))
        return self.action(rules, [self.X_HI, self.X_LO, field])

    def write_patch(self) -> int:
        rules = []
        for i, empty_col in enumerate(self.overlay):
            col = self.reg[f"col{i}"]
            expand = self.multi(
                {empty_col: [empty_col, self.reg[f"row{i}"][0], self.reg[f"byte{i}"][0]]}, tag=None
            )
            effects = [
                self.action([self.chain([self.pc_all, empty_col], [(1, expand)])], [col]),
                self.patch_rows(self.reg[f"row{i}"]),
                self.action(
                    [
                        self.chain(
                            [self.pc_all, self.vals(self.X_LO)[v :: self.STRIDE], self.vals(col)],
                            [(2, self.setv(col, v))],
                        )
                        for v in range(self.STRIDE)
                    ],
                    [self.X_LO, col],
                ),
            ]
            effects.append(self.copy("a", f"byte{i}", lambda n: n if n in BYTES else 0))
            rules.append(
                self.apply(
                    self.pc_all,
                    effects,
                    [empty_col] if i == 0 else [self.vals(self.reg["col0"]), empty_col],
                )
            )
        rules.append(self.apply(self.pc_all, [self.const(self.pc_all, self.fault)]))
        return self.action(rules, [self.reg["col0"], self.reg["col1"]])

    def read_patch(self, original: int, compare: bool) -> list[int]:
        alter = [original]
        for i in range(2):
            c, r = (self.reg[f"col{i}"], self.reg[f"row{i}"])
            emit = self.value_test(self.reg[f"byte{i}"]) if compare else self.copy(f"byte{i}", "a")
            hit = self.patch_rows(r, emit)
            alter.append(
                self.action(
                    [
                        self.apply(
                            self.pc_all, [hit], [self.vals(self.X_LO)[v :: self.STRIDE], c[v]]
                        )
                        for v in range(self.STRIDE)
                    ],
                    [self.X_LO, c],
                )
            )
        return alter

    def patch_router(self, standard: int, replace: int) -> list[BaseTable]:
        loaded = self.reg["edited"]
        source = self.files[0].ljust(SIZE + 2, "\x00")
        preset = []
        for offset, k in enumerate(["ir", "im", "high"]):
            groups = defaultdict(list)
            for n, p in self.rom_pc.items():
                groups[ord(source[n + BASE + offset])].append(p)
            preset.append(
                self.action(
                    [
                        self.chain([ps, self.vals(self.reg[k])], [(1, self.put(k, v))])
                        for v, ps in groups.items()
                    ],
                    [self.reg[k]],
                )
            )
        prime = self.action(
            [self.apply(self.vals(self.rom_pc), [*preset, self.setreg("edited", 1)], [loaded[0]])],
            [loaded],
        )
        probes = []
        gate = []
        for i in range(2):
            c, r = (self.reg[f"col{i}"], self.reg[f"row{i}"])
            low = []
            first = defaultdict(list)
            for d, k in enumerate(["ir", "im", "high"]):
                store = self.copy(f"byte{i}", k)
                high, cols = (defaultdict(list), defaultdict(list))
                for n, p in self.rom_pc.items():
                    if n >= self.origins[BF_BANK]:
                        continue
                    j = n + BASE + d
                    if j >= SIZE:
                        continue
                    cols[j % self.STRIDE].append(p)
                    high[j // self.STRIDE].append(p)
                    op = source[n + BASE]
                    if (
                        not d
                        or op == "^"
                        or (op in BRANCH and (d == 1 or n >= len(self.shell.code)))
                        or (d == 1 and op in IMM)
                    ):
                        first[j % self.STRIDE].append(p)
                exact = self.action(
                    [self.apply(ps, [prime, store], [r[v]]) for v, ps in high.items()], [r]
                )
                low.extend((self.apply(ps, [exact], [c[v]]) for v, ps in cols.items()))
            probes.append(self.action(low, [c]))
            gate.extend(
                (
                    (ps, [c[v]] if not i else [self.vals(self.reg["col0"]), c[v]])
                    for v, ps in first.items()
                )
            )
        check = self.action(
            [
                self.apply(
                    self.vals(self.rom_pc), [self.setreg("edited", 0), replace], [loaded[1]]
                ),
                self.apply(self.vals(self.rom_pc), [standard]),
            ],
            [loaded],
        )
        return [self.apply(ps, [*probes, check], condition) for ps, condition in gate]
