"""Single-shape TypeOS processor. The first glyph of the live frame is the PC.

All instruction handlers are nested GSUB lookups. Only time-independent
decoding of the initial ROM is done at build time. Guest comparisons,
branches, I/O, file searches, and writes take place in the shaper.
"""

from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from itertools import product
from typing import Any

from fontTools.ttLib.tables.otBase import BaseTable

from .color import Color
from .framebuffer import Framebuffer
from .guest import OutputRole, image
from .guest import assemble as shell_image
from .isa import ABC, BANKS, BASE, BRANCH, BYTES, HIABC, IMM, SIZE
from .ot import Assembler, GlyphSet

# A field maps a value to the glyph that stores it. Glyph inputs also
# accept a single glyph or an iterable of glyph names.
GlyphField = dict[int, str]
GlyphInput = str | Iterable[str] | dict[Any, str]
Effect = tuple[str, int]

a = Assembler()
g, sub, multi, chain = a.glyph, a.single, a.multi, a.chain


def table(rules: Sequence[BaseTable], visible: Iterable[str] | None = None) -> int:
    return a.add(rules, visible, tag=None)


def vals(d: GlyphInput) -> tuple[str, ...]:
    return tuple(d.values()) if isinstance(d, dict) else (d,) if isinstance(d, str) else tuple(d)


def vis(*ds: GlyphInput) -> list[str]:
    return [v for d in ds for v in vals(d)]


def field(name: str, keys: Iterable[int]) -> GlyphField:
    return {k: g(f"{name}_{k}") for k in keys}


def move(d: GlyphField, e: GlyphField, f: Callable[[int], int] = lambda x: x) -> int:
    return sub({v: e[f(k)] for k, v in d.items() if f(k) in e})


def const(d: GlyphInput, v: str) -> int:
    return sub(dict.fromkeys(vals(d), v))


def setv(d: GlyphField, k: int) -> int:
    return const(d, d[k])


def at(k: int) -> tuple[int, int]:
    return (0, k)


def apply(first: GlyphSet, actions: Iterable[int], ahead: Iterable[GlyphSet] = ()) -> BaseTable:
    return chain([first], [at(k) for k in actions], ahead=ahead)


# Geometry is fixed when the font is built. One extra invisible cell at
# the end of each file allows three-byte instruction fetches near EOF.
SLOTS = BANKS
ROW = 48
RAM = 40
SCREEN = 65
STEPS = 3072
QUANTUM = 32
USER_STEPS = 32
shell = shell_image()
ROM = image(shell)[0].ljust(SIZE, "\0")
PROG = ROM[BASE:] + "\0\0"
rom_pc = field("pc", range(SIZE - BASE))
fault = g("fault")
end = g("idle")
done = g("halt")
overflow = g("overflow")
timeout = g("timeout")
start = g("boot")
lit = g("bar")
raw = field("raw", range(32, 127))
inp = field("key", BYTES)
used = field("used", BYTES)
blank = g("blank")
shown = field("print", BYTES)
bitmap_parts = [
    {n: g(f"bitmap{i}_{n}", width=600 if i == 15 else 0, internal=False) for n in range(16)}
    for i in range(16)
]
output_roles = {"success": Color.SUCCESS, "error": Color.ERROR, "number": Color.NUMBER}
output_characters: dict[OutputRole, set[int]] = defaultdict(set)
for tag in shell.output_roles.values():
    output_characters[tag.role].update(map(ord, tag.characters))
shown_roles = {
    role: field("print_" + role, sorted(chars)) for role, chars in output_characters.items()
}
output_colors: dict[str, Color] = {}
lf = g("break")
term = g("term")
hexout = field("hex", range(256))
D = range(256)
states = {
    "f": range(2),
    "a": D,
    "b": range(SLOTS),
    "x": range(SIZE),
    "y": range(RAM),
    "z": D,
    "j": D,
    "k": D,
    "r": D,
    "t": D,
    "q": D,
    "s": range(RAM),
    "h": D,
    "i": D,
    "l": D,
    "ret": range(SIZE),
    "code": range(SLOTS),
    "edited": range(2),
    "free": range(2),
    "fuel": range(USER_STEPS + 1),
    "blocked": range(3),
    "ir": BYTES,
    "im": BYTES,
    "high": BYTES,
    **{key: D for key in ("aux0", "aux1", "aux2", "aux3")},
}
reg = {k: field(k, r) for k, r in states.items()}
draft = {"pen": field("pen", BYTES), **{f"n{i}": field(f"n{i}", range(16)) for i in range(16)}}
reg.update(draft)
word = "azjk"
private = "rhil"
aux = ("aux0", "aux1", "aux2", "aux3")
F, A, B, X, Y, R = (reg[k] for k in "fabxyr")
reg["m"] = field("shared0", D)
reg["n"] = field("shared1", D)
reg["o"] = field("shared2", D)
reg["p"] = field("shared3", D)
for j, k in enumerate("uvwg"):
    reg[k] = field("mail" + str(j), D)
reg["mailbox"] = field("full", range(2))
ram = field("ram", BYTES)
slots = {i: field(f"disk{i}", BYTES) for i in range(1, SLOTS)}
bus = field("bus", BYTES)
cmap = {**raw}
input_colors: dict[str, Color] = {}


# The register and memory layout here is also the order used by chain().
def sequence(keys: Collection[str]) -> list[str]:
    return [k for k in order if k in keys]


def registers(
    keys: Collection[str],
    effects: Iterable[Effect],
    conditions: Mapping[str, GlyphSet] | None = None,
) -> tuple[list[GlyphSet], list[tuple[int, int]], list[GlyphField]]:
    keys = sequence(keys)
    conditions = conditions or {}
    scope = [reg[k] for k in keys]
    return (
        [conditions.get(k, vals(reg[k])) for k in keys],
        [(keys.index(k) + 1, v) for k, v in effects],
        scope,
    )


opcode = defaultdict(list)
literal = defaultdict(list)
jump_target = {}
next_pc = {}
for i, p in rom_pc.items():
    op = PROG[i]
    opcode[op].append(p)
    literal[op, ord(PROG[i + 1])].append(p)
    width = 3 if op in BRANCH + "^" else 2 if op in IMM else 1
    next_pc[p] = rom_pc.get(i + width, done)
    if op in BRANCH + "^":
        u, v = PROG[i + 1 : i + 3]
        if u in HIABC and v in ABC:
            jump_target[p] = 32 * HIABC.index(u) + ABC.index(v)


CAP = ROW - BASE - 1
dyn = field("ip", range(CAP))
pc_all = vis(rom_pc, dyn)
anchor = vis(pc_all, fault, done, end, overflow, timeout)
overrun = g("overrun", "[SHAPING LIMIT]", 9000, internal=False)
limit = g("lastcell")
sleep = field("sleep", range(5))
parked = {k: field("other" + k, domain) for k, domain in states.items()}
otherpc = {v: g("bpc" + str(i)) for i, v in enumerate(anchor)}
inactive = otherpc[done]
pendingPC = {p: g("wait" + str(i)) for i, p in enumerate(pc_all)}
pendingB = {p: g("parkWait" + str(i)) for i, p in enumerate(pc_all)}
IR, IM, HI = reg["ir"], reg["im"], reg["high"]


def group(ops: Iterable[str]) -> list[str]:
    return [p for c in ops for p in opcode[c]]


def action(rules: Sequence[BaseTable], fields: Iterable[GlyphInput]) -> int:
    return table(rules, vis(pc_all, *fields))


def fixed(
    keys: Collection[str],
    effects: Iterable[Effect],
    conditions: Mapping[str, GlyphSet] | None = None,
) -> int:
    ins, acts, fields = registers(keys, effects, conditions)
    return action([chain([pc_all, *ins], acts)], fields)


def put(k: str, n: int) -> int:
    return setv(reg[k], n)


def setreg(k: str, n: int) -> int:
    return fixed([k], [(k, put(k, n))])


def mutate(k: str, fn: Callable[[int], int]) -> int:
    return fixed([k], [(k, move(reg[k], reg[k], fn))])


send = field("send", D)
receive = field("recv", D)
empty = g("recv")
write_link = table(
    [chain([send[i], empty], [(1, const(empty, receive[i]))]) for i in D],
    vis(send, empty),
)
read_link = table(
    [chain([empty], [(0, const(empty, receive[i]))], ahead=[send[i]]) for i in D],
    vis(send, empty),
)


def copy(src: str, dst: str, fn: Callable[[int], int] = lambda n: n) -> int:
    # One shared 256-byte-wide read/write path for every register pair.
    u, v = reg[src], reg[dst]
    first = order.index(src) < order.index(dst)
    if len(u) < 128:
        if first:
            lut = table(
                [chain([gv, vals(v)], [(1, setv(v, fn(i)))]) for i, gv in u.items() if fn(i) in v],
                vis(u, v),
            )
            return fixed([src], [(src, lut)])
        lut = table(
            [
                chain([vals(v)], [(0, setv(v, fn(i)))], ahead=[gv])
                for i, gv in u.items()
                if fn(i) in v
            ],
            vis(u, v),
        )
        return fixed([dst], [(dst, lut)])
    return fixed(
        [src, dst],
        [
            (src, move(u, send)),
            (dst, const(v, empty)),
            (src if first else dst, write_link if first else read_link),
            (src, move(send, u)),
            (dst, move(receive, v, fn)),
        ],
    )


def flag_if(conditions: Mapping[str, GlyphSet]) -> int:
    keys = ["f", *conditions]
    ins, acts, fields = registers(keys, [("f", put("f", 1))], conditions)
    return action(
        [chain([pc_all, *ins], acts), chain([pc_all, vals(F)], [(1, put("f", 0))])],
        fields,
    )


def value_test(src: GlyphField) -> int:
    # Byte comparison on the low lane, upper lanes checked separately.
    return action(
        [chain([pc_all, vals(F), A[n]], [(1, put("f", 1))], ahead=[v]) for n, v in src.items()]
        + [chain([pc_all, vals(F)], [(1, put("f", 0))])],
        [F, A, src],
    )


def immediate(op: str, compare: bool = False) -> int:
    rr = []
    for n in BYTES:
        pp = literal[op, n]
        if not pp:
            continue
        if compare:
            rr.append(chain([pp, vals(F)], [(1, put("f", 1))], ahead=[A[n]]))
        else:
            rr.append(chain([pp, vals(A)], [(1, put("a", n))]))
    if compare:
        rr.append(chain([pc_all, vals(F)], [(1, put("f", 0))]))
    return action(rr, [F, A] if compare else [A])


def carry_alu(op: str) -> list[int]:
    # Inspect the three carry bits before changing any byte, then write all
    # four lanes at once. The uppermost bit is discarded on overflow.
    if op == "D":
        rules = []
        for bits in product((0, 1), repeat=3):
            ins = [vals(reg[k])[b * 128 : b * 128 + 128] for k, b in zip(word, bits)]
            acts = [
                (i + 1, move(reg[k], reg[k], lambda n, c=c: (n * 2 + c) % 256))
                for i, (k, c) in enumerate(zip(word, (0, *bits)))
            ]
            rules.append(chain([pc_all, *ins, vals(reg[word[-1]])], acts))
        return [action(rules, [reg[k] for k in word])]
    actions = []
    sign = 1 if op == "+" else -1
    for i in range(3, -1, -1):
        d = reg[word[i]]
        keys = word[: i + 1]
        cond = {k: reg[k][255 if sign == 1 else 0] for k in keys[:-1]}
        actions.append(fixed(keys, [(word[i], move(d, d, lambda n: (n + sign) % 256))], cond))
    return actions


def copy_word(src: Sequence[str], dst: Sequence[str]) -> int:
    """A four-lane transfer only needs to locate the two words once."""
    effects = []
    for u, v in zip(src, dst, strict=True):
        first = order.index(u) < order.index(v)
        effects.extend(
            [
                (u, move(reg[u], send)),
                (v, const(reg[v], empty)),
                (u if first else v, write_link if first else read_link),
                (u, move(send, reg[u])),
                (v, move(receive, reg[v])),
            ]
        )
    return fixed([*src, *dst], effects)


def zero_high() -> int:
    return fixed(word[1:], [(k, put(k, 0)) for k in word[1:]])


def read_byte(src: GlyphField, k: str = "a") -> int:
    A = reg[k]
    load = table(
        [chain([vals(A)], [(0, setv(A, n))], ahead=[v]) for n, v in src.items()],
        vis(A, src),
    )
    return fixed([k], [(k, load)])


def io_input() -> list[int]:
    # Stop the PC if the input FIFO is empty.
    read = table(
        [chain([vals(A), v], [(0, put("a", n)), (1, move(inp, used))]) for n, v in inp.items()]
        + [apply(vals(A), [const(A, g("noInput"))])],
        vis(A, inp),
    )
    halt = action(
        [
            chain(
                [pc_all, g("noInput")],
                [(0, const(pc_all, end)), (1, const(g("noInput"), A[0]))],
            )
        ],
        [g("noInput"), A],
    )
    # B sees A's program counter behind it. Defer the read without
    # consuming a byte or advancing PC if A still owns the terminal.
    block = table([chain([pc_all], [at(sub(pendingPC))], back=[pc_all])], pc_all)
    return [block, fixed("a", [("a", read)]), halt, zero_high()]


def emit_byte(k: str, output: GlyphField, fallback: int | None = None) -> int:
    d = reg[k]
    rules = [chain([v, blank], [(1, const(blank, output[i]))]) for i, v in d.items() if i in output]
    if fallback is None:
        rules += [chain([vals(d), blank], [(1, const(blank, shown[0]))])]
    else:
        rules += [apply(vals(d), [fallback])]
    return table(rules, vis(d, blank))


def send_byte(k: str, output: GlyphField) -> int:
    return fixed([k], [(k, emit_byte(k, output))])


def newline() -> int:
    return action([chain([pc_all, blank], [(1, const(blank, lf))])], [blank])


def address(device: GlyphField, offset: str, base: int = 0, store: bool = False) -> int:
    # Only the selected bank is visible to this memory transaction.
    ptr = reg[offset]
    size = RAM if device is ram else ROW
    indices = [n for n in ptr if base + n < size]
    if store:
        marker = g("storing")
        write = table(
            [chain([marker], [(0, const(marker, device[n]))], back=[A[n]]) for n in BYTES]
            + [apply(marker, [const(marker, device[0])])],
            vis(marker, A),
        )
        effects = [const(device, marker), write]
    else:
        effects = [move(device, bus)]
    rules = [
        chain(
            [ptr[j]] + [vals(device)] * (1 + base + j),
            [(1 + base + j, k) for k in effects],
        )
        for j in indices
    ]
    return table(rules, vis(ptr, device))


def load_byte(device: GlyphField | None = None) -> int:
    # Restore the selected byte in the same lookup that writes ACC.
    if device is not None:
        return action(
            [
                chain([pc_all, vals(A), v], [(1, put("a", n)), (2, move(bus, device))])
                for n, v in bus.items()
            ],
            [A, bus],
        )
    return action(
        [
            chain([pc_all, vals(A), B[i], v], [(1, put("a", n)), (3, move(bus, slot))])
            for i, slot in slots.items()
            for n, v in bus.items()
        ],
        [A, B, bus],
    )


def access_ram(op: str) -> list[int]:
    if op == ".":
        return [fixed("y", [("y", address(ram, "y", store=True))])]
    locate = fixed("y", [("y", address(ram, "y"))])
    if op == ",":
        return [locate, load_byte(ram), zero_high()]
    restore = action([chain([pc_all, vals(bus)], [(1, move(bus, ram))])], [bus])
    return [locate, value_test(bus), restore]


def access_disk() -> dict[str, list[int]]:
    select = action(
        [chain([pc_all, B[i], vals(X)], [(2, address(slot, "x"))]) for i, slot in slots.items()],
        [B, X],
    )
    compare = action(
        [
            chain(
                [pc_all, vals(F), A[n], B[i], v],
                [(1, put("f", 1)), (4, move(bus, slot))],
            )
            for i, slot in slots.items()
            for n, v in bus.items()
        ]
        + [
            chain(
                [pc_all, vals(F), vals(A), B[i], vals(bus)],
                [(1, put("f", 0)), (4, move(bus, slot))],
            )
            for i, slot in slots.items()
        ],
        [F, A, B, bus],
    )
    # The image is stored once in ROM. X still determines the byte at runtime.
    get = action(
        [
            chain(
                [pc_all, vals(A), B[0], vals(X)],
                [
                    (
                        1,
                        table(
                            [
                                chain(
                                    [vals(A)],
                                    [(0, put("a", n))],
                                    ahead=[[X[i] for i, c in enumerate(ROM) if ord(c) == n]],
                                )
                                for n in sorted(set(map(ord, ROM)))
                            ],
                            vis(A, X),
                        ),
                    )
                ],
            )
        ],
        [A, B, X],
    )
    cmp = action(
        [
            chain(
                [pc_all, vals(F), A[n], B[0]],
                [(1, put("f", 1))],
                ahead=[[X[i] for i, c in enumerate(ROM) if ord(c) == n]],
            )
            for n in sorted(set(map(ord, ROM)))
        ]
        + [chain([pc_all, vals(F)], [(1, put("f", 0))])],
        [F, A, B, X],
    )
    store = action(
        [
            chain([pc_all, B[i], vals(X)], [(2, address(slot, "x", store=True))])
            for i, slot in slots.items()
        ],
        [B, X],
    )
    valid = vals(X)[:ROW]

    def route(rom: list[int], ops: list[int]) -> int:
        return action(
            [
                apply(pc_all, rom, [B[0]]),
                apply(pc_all, ops, [vals(B), valid]),
                apply(pc_all, [const(pc_all, fault)]),
            ],
            [B, X],
        )

    return {
        "@": [
            route(read_patch(get, False), [select, load_byte()]),
            zero_high(),
        ],
        "%": [route(read_patch(cmp, True), [select, compare])],
        "$": [route([write_patch()], [store])],
    }


def advance(d: GlyphField, delta: int, *stops: int) -> int:
    """Update a cursor and its boundary flag in a single transaction."""
    step = move(d, d, lambda n: (n + delta) % len(d))
    before = [d[(k - delta) % len(d)] for k in stops]
    return action(
        [
            chain([pc_all, vals(F), before], [(1, put("f", 1)), (2, step)]),
            chain([pc_all, vals(F), vals(d)], [(1, put("f", 0)), (2, step)]),
        ],
        [F, d],
    )


def assemble(video: Framebuffer) -> int:
    handlers = {}

    def op(ch: str, *steps: int) -> None:
        handlers[ch] = list(steps)

    for c in "+-D":
        op(c, *carry_alu(c))
    op("_", fixed(word, [(k, put(k, 0)) for k in word]))
    op("U", mutate("a", lambda k: k + 32 if 65 <= k <= 90 else k))
    op('"', immediate('"'), zero_high())
    op("=", immediate("=", True))
    op("`", flag_if({k: reg[k][0] for k in word}))
    op("I", *io_input())
    screen_guard = action([apply(pc_all, [const(pc_all, overflow)], [limit])], [blank, limit])
    generic_emit = emit_byte("a", shown)
    tagged_sites: dict[tuple[OutputRole, str], list[str]] = defaultdict(list)
    for offset, tag in shell.output_roles.items():
        tagged_sites[tag.role, tag.characters].append(rom_pc[offset])
    emit_rules = []
    for (role, characters), sites in tagged_sites.items():
        output = {ord(c): shown_roles[role][ord(c)] for c in characters}
        emit = emit_byte("a", output, generic_emit)
        emit_rules.append(apply(sites, [fixed("a", [("a", emit)])]))
    emit_rules.append(apply(pc_all, [fixed("a", [("a", generic_emit)])]))
    op("E", screen_guard, action(emit_rules, [A, blank]))
    op("#", screen_guard, newline())
    op(
        "O",
        *[step for k in reversed(word) for step in (screen_guard, send_byte(k, hexout))],
        screen_guard,
        newline(),
    )
    op("[", setreg("b", 0))
    op("]", advance(B, 1, 0))
    op("B", copy("a", "b", lambda i: (i - 48) % SLOTS))
    for c, k in [("G", "code"), ("V", "b")]:
        op(c, copy(k, "a", lambda n: n + 48), zero_high())
    for c, k in [("C", "t"), ("Q", "q")]:
        op(c, copy(k, "a"), zero_high())
    for c, k in [("t", "t"), ("q", "q")]:
        op(c, copy("a", k))
    op("(", setreg("x", 0))
    op(")", setreg("x", BASE))
    op(">", advance(X, 1, ROW - 1, SIZE - 1))
    op("<", mutate("x", lambda j: (j - 1) % SIZE))
    op("{", setreg("y", 0))
    op("}", advance(Y, 1, RAM - 1))
    op("Y", copy("y", "s"))
    op("y", copy("s", "y"))
    for c in ",.:":
        op(c, *access_ram(c))
    handlers.update(access_disk())
    # Byte operands are zero-extended before comparison with the full ACC.
    upper = [reg[k] for k in word[1:]]
    check_high = action(
        [
            chain([pc_all, vals(F)], [], ahead=[d[0] for d in upper]),
            chain([pc_all, vals(F)], [(1, put("f", 0))]),
        ],
        [F, *upper],
    )
    for c in "=:%":
        handlers[c].append(check_high)
    for c, src, dst in [
        ("R", private, word),
        ("W", word, private),
        ("w", word, aux),
        ("v", aux, word),
        ("L", "mnop", word),
        ("S", word, "mnop"),
    ]:
        steps = [copy_word(src, dst)]
        op(
            c,
            *(
                [action([apply(pc_all, steps, [reg["free"][0]])], [reg["free"]])]
                if c in "RW"
                else steps
            ),
        )
    arithmetic(handlers)
    op("\\", video.request())

    op("A", setreg("free", 0))
    op("F", setreg("free", 1), fixed(private, [(k, put(k, 0)) for k in private]))
    held = table(
        [
            chain(
                [pc_all, vals(sleep)[1:], vals(F), B[i], parked["code"][i]],
                [(2, put("f", 1))],
            )
            for i in B
        ],
        vis(pc_all, sleep, F, B, parked["code"]),
    )
    op("K", flag_if({"b": B[0]}), held)
    op("P", spawn())
    op("X", copy("b", "code"), exec_bank())
    op("H", const(pc_all, done))
    op("\0", const(pc_all, done))
    inc = sub(next_pc)
    jump = sub({p: rom_pc.get(n, fault) for p, n in jump_target.items()})
    addr = {p: i for i, p in rom_pc.items()}
    retaddr = {p: i + 3 for p, i in addr.items() if p in group("&")}
    call = action(
        [chain([p, vals(reg["ret"])], [(1, put("ret", i))]) for p, i in retaddr.items()],
        [reg["ret"]],
    )
    ret = return_pc(rom_pc)
    rules = [
        apply(group("J"), [jump]),
        apply(group("&"), [call, jump]),
        apply(group("~"), [ret]),
    ]
    for c, v in [("T", 1), ("|", 0)]:
        rules.append(apply(group(c), [jump], [F[v]]))
    for (instruction, byte), sites in literal.items():
        if instruction == "\\":
            rules.append(apply(sites, [setreg("im", byte), *handlers[instruction], inc]))
    for c, steps in handlers.items():
        if c != "\\" and group(c):
            rules.append(apply(group(c), steps + ([] if c in "H\0X" else [inc])))
    rules.append(apply(pc_all, [inc]))
    standard = action(rules, [F])
    overrides = patch_router(standard, dynamic(handlers, True))
    timer = reg["fuel"]
    ram_cycle = action(
        [
            apply(vals(dyn), [const(dyn, timeout)], [timer[USER_STEPS]]),
            apply(
                vals(dyn),
                [
                    mutate("fuel", lambda n: min(n + 1, USER_STEPS)),
                    fetch(),
                    dynamic(handlers),
                ],
            ),
        ],
        [timer],
    )
    return table(
        [apply(vals(dyn), [ram_cycle]), *overrides, apply(vals(rom_pc), [standard])],
        vis(pc_all, reg["col0"], reg["col1"]),
    )


def boot(video: Framebuffer) -> None:
    # Permit leading ASCII spaces while keeping other prefixes as plain text.
    nonspace = [value for key, value in raw.items() if key != 32]
    a.add(
        [
            chain([raw[126]], [], back=[vis(nonspace, start, ".notdef")]),
            apply(raw[126], [const(raw[126], start)]),
        ],
        vis(nonspace, start),
    )
    a.multi(
        {
            start: [
                overrun,
                rom_pc[0],
                sleep[0],
                *[reg[k][0] for k in states],
                g("allocRAM"),
                inactive,
                *[parked[k][0] for k in states],
                *overlay,
                lit,
            ]
        }
    )
    a.multi({g("allocRAM"): [ram[0]] * RAM})
    # Allocate storage only after boot, keeping ordinary text unchanged.
    rhs = [g("init" + str(i)) for i in slots]
    rhs.insert(1, g("display"))
    rhs.extend([*[reg[k][0] for k in "mnopuvwg"], reg["mailbox"][0], g("allocB")])
    rhs.extend([video.dma.scratch, video.off])
    input_end = g("inputEnd")
    last = a.multi({v: [v, input_end] for v in raw.values()}, tag=None)
    a.add([chain([vals(raw)], [], ahead=[vals(raw)]), apply(vals(raw), [last])], vals(raw))
    allocate = a.multi({input_end: rhs}, tag=None)
    a.add([chain([input_end], [(0, allocate)], back=[overrun])], vis(overrun, input_end))
    a.multi({g("init" + str(i)): [slot[0]] * (ROW + 1) for i, slot in slots.items()})
    a.multi({g("display"): [g("outmark")] + [blank] * SCREEN + [limit]})
    a.multi({g("allocB"): [ram[0]] * RAM})
    sub({v: inp[0 if k == 59 else k] for k, v in raw.items()}, tag="rlig")


def run(video: Framebuffer) -> None:
    boot(video)
    cycle = assemble(video)
    schedule(cycle, video)
    render(video.dma.printed)
    video.scanout()


def exec_bank() -> int:
    return action(
        [
            apply(pc_all, [const(pc_all, rom_pc[0])], [B[0]]),
            apply(pc_all, [const(pc_all, dyn[0])]),
        ],
        [B],
    )


def spawn() -> int:
    # The other context is dormant while its PC is 'done'. Its registers
    # have different glyph names, so that it cannot shadow the active set.
    parked_code = parked["code"]
    regs = [d for k, d in parked.items() if k != "code"]
    clear = table(
        [
            chain(
                [inactive, *[vals(d) for d in regs]],
                [(j + 1, setv(d, 0)) for j, d in enumerate(regs)],
            )
        ],
        vis(inactive, *regs),
    )
    scrub = table(
        [
            chain(
                [inactive] + [vals(ram)] * RAM,
                [(j + 1, setv(ram, 0)) for j in range(RAM)],
            )
        ],
        vis(inactive, ram),
    )
    clear_draft = table(
        [
            chain(
                [inactive, *map(vals, draft.values())],
                [(1 + i, setv(d, 0)) for i, d in enumerate(draft.values())],
            )
        ],
        vis(inactive, *draft.values(), ram),
    )
    start_child = table(
        [
            chain(
                [pc_all, sleep[0], vals(F), B[n], inactive, vals(parked_code)],
                [
                    (4, clear),
                    (4, scrub),
                    (4, clear_draft),
                    (5, setv(parked_code, n)),
                    (4, const(inactive, otherpc[dyn[0] if n else rom_pc[0]])),
                    (2, put("f", 1)),
                    (1, setv(sleep, 1)),
                ],
            )
            for n in B
        ],
        vis(pc_all, sleep, F, B, inactive, parked_code),
    )
    return action([apply(pc_all, [setreg("f", 0), start_child])], [])


def schedule(cycle: int, video: Framebuffer) -> None:
    # A and B use precisely the same dispatch lookup. Keep B parked except
    # during its time slice. A standalone inactive PC costs no execution.
    pcB = vals(otherpc)
    wake = sub({v: k for k, v in otherpc.items()})
    park = sub(
        {
            **otherpc,
            **{v: pendingB[k] for k, v in pendingPC.items()},
            **video.park,
        }
    )
    inputs = [anchor, sleep[1], pcB, *[vals(q) for q in parked.values()]]
    act = [
        (2, wake),
        *[(3 + j, move(d, reg[k])) for j, (k, d) in enumerate(parked.items())],
        (2, cycle),
        *[(3 + j, move(reg[k], d)) for j, (k, d) in enumerate(parked.items())],
        (2, park),
    ]
    visible = vis(anchor, sleep, pcB, *parked.values())
    dispatch = table([chain(inputs, act)], visible)
    # After A exits, B can have all 32 slices with just one register swap.
    burst = []
    for step in act:
        burst.extend([step] * (QUANTUM if step == (2, cycle) else 1))
    solo = table([chain(inputs, burst)], visible)
    cleanup = table(
        [
            chain(
                [
                    anchor,
                    sleep[1],
                    [
                        inactive,
                        otherpc[end],
                        otherpc[fault],
                        otherpc[timeout],
                        otherpc[overflow],
                    ],
                ],
                [(1, setv(sleep, 0))],
            ),
            chain([anchor, sleep[1], vals(pendingB)], [(1, setv(sleep, 2))]),
        ]
        + [
            chain(
                [anchor, sleep[1], pcB, parked["blocked"][v + 1]],
                [(1, setv(sleep, 3 + v))],
            )
            for v in range(2)
        ],
        vis(anchor, sleep, pcB, pendingB, parked["blocked"]),
    )
    release = table(
        [
            chain(
                [[done, end, fault, timeout, overflow], sleep[2], vals(pendingB)],
                [
                    (1, setv(sleep, 1)),
                    (2, sub({v: otherpc[k] for k, v in pendingB.items()})),
                ],
            )
        ],
        vis(anchor, sleep, pendingB),
    )
    unblock = table(
        [
            chain([anchor, sleep[3 + v]], [(1, setv(sleep, 1))], ahead=[reg["mailbox"][v]])
            for v in range(2)
        ],
        vis(anchor, sleep, reg["mailbox"]),
    )
    bstep = table(
        [
            apply(pc_all, [dispatch, cleanup], [sleep[1]]),
            apply([done, end, fault, timeout, overflow], [release], [sleep[2]]),
            apply(anchor, [unblock], [[sleep[3], sleep[4]]]),
        ],
        vis(anchor, sleep),
    )
    block = table([chain([anchor], [(0, cycle), (0, bstep)] * QUANTUM)], anchor)
    wakeable = table(
        [
            apply(pc_all, [block]),
            apply(anchor, [solo, cleanup], [sleep[1]]),
            apply(anchor, [release], [sleep[2]]),
        ],
        vis(anchor, sleep),
    )
    # Expanding a page inside a register swap would invalidate its
    # remaining sequence indices. Service VRAM between scheduler passes.
    interval = 3
    assert STEPS % (QUANTUM * interval) == 0
    start_index = len(a.features["rlig"])
    a.add([apply(anchor, [wakeable] * interval)])
    video.service()
    a.repeat(start_index, len(a.features["rlig"]), STEPS // QUANTUM // interval - 1)


def fetch() -> int:
    # RAM programs use a raw three-byte instruction window. Restore the
    # selected bytes before executing, including for self-modifying stores.
    tags = [field("fetch" + str(i), BYTES) for i in range(3)]
    rules = []
    imm = read_byte(tags[1], "im")
    high = read_byte(tags[2], "high")

    def operands(op: str) -> list[tuple[int, int]]:
        if op in BRANCH + "^":
            return [at(imm), at(high)]
        if op in IMM:
            return [at(imm)]
        return []

    for n, slot in slots.items():
        choose = table(
            [
                chain(
                    [dyn[j], *[vals(slot)] * (BASE + j + 3)],
                    [(1 + BASE + j + i, move(slot, d)) for i, d in enumerate(tags)],
                )
                for j in range(CAP)
            ],
            vis(dyn, slot),
        )
        # One pass latches the opcode and puts the fetched bytes back in place.
        latch = action(
            [
                chain(
                    [vals(dyn), vals(IR), v, vals(tags[1]), vals(tags[2])],
                    [
                        *operands(chr(code)),
                        (1, put("ir", code)),
                        *[(i + 2, move(d, slot)) for i, d in enumerate(tags)],
                    ],
                )
                for code, v in tags[0].items()
            ],
            [IR, *tags],
        )
        rules.append(apply(vals(dyn), [choose, latch], [reg["code"][n]]))
    return action(rules, [reg["code"]])


def dynamic(base: dict[str, list[int]], patched: bool = False) -> int:
    handlers = base.copy()
    handlers['"'] = [copy("im", "a"), zero_high()]
    handlers["="] = [value_test(IM), *base["="][1:]]
    target = rom_pc if patched else dyn
    scope = vals(target)
    handlers["&"] = [link_reg(target)]
    handlers["~"] = [return_pc(target)]
    nxt = {d: sub({v: target.get(k + d, done) for k, v in target.items()}) for d in [1, 2, 3]}
    jump = target_address(target)
    sea = field("seek", range(len(HIABC)))
    seek = action(
        [
            chain([scope, vals(X)], [(1, const(X, sea[i]))], ahead=[IM[ord(c)]])
            for i, c in enumerate(HIABC)
        ],
        [X, IM],
    )
    count = action(
        [
            chain(
                [scope, vals(sea)],
                [(1, move(sea, X, lambda k, i=i: k * 32 + i))],
                ahead=[HI[ord(c)]],
            )
            for i, c in enumerate(ABC)
        ]
        + [chain([scope, vals(sea)], [(1, const(sea, X[0]))])],
        [sea, HI],
    )
    handlers["^"] = [seek, count]
    rules = []
    for c in "T|":
        cond = action([apply(scope, [jump], [F[int(c == "T")]]), apply(scope, [nxt[3]])], [F])
        rules.append(apply(scope, [cond], [IR[ord(c)]]))
    for op, src, dst, full in [("!", word, "uvwg", 0), ("?", "uvwg", word, 1)]:
        transfer = [copy_word(src, dst)]
        ready = action(
            [
                apply(
                    scope,
                    [
                        *transfer,
                        setreg("mailbox", 1 - full),
                        setreg("blocked", 0),
                        nxt[1],
                    ],
                    [reg["mailbox"][full]],
                ),
                apply(scope, [setreg("blocked", 1 + full)]),
            ],
            [reg["mailbox"]],
        )
        rules.append(apply(scope, [ready], [IR[ord(op)]]))
    handlers["J"] = []
    for i, c in enumerate("0123456789abcdefghijklmnop"):
        rules.append(apply(scope, [const(target, target.get(i, done))], [IR[ord(c)]]))
    zero = action(
        [
            apply(scope, [nxt[2]], [reg[k][0] for k in sequence(word)]),
            apply(scope, [nxt[1]]),
        ],
        [reg[k] for k in word],
    )
    rules.append(apply(scope, [zero], [IR[ord("Z")]]))
    for c, actions in handlers.items():
        after = (
            [jump]
            if c in "J&"
            else []
            if c in "HX~\0"
            else [nxt[2 if c in IMM else 3 if c == "^" else 1]]
        )
        rules.append(apply(scope, actions + after, [IR[ord(c)]]))
    rules.append(apply(scope, [nxt[1]]))
    return action(rules, [IR])


def render(printed: GlyphField) -> None:
    def glyph(name: str, text: str) -> str:
        return g(name, text, len(text) * 600, internal=False)

    # Keep separators between outputs, suppress the final line break.
    visible = vis(shown, lf, hexout, printed, *shown_roles.values())
    a.add(
        [
            chain([lf], [], ahead=[visible]),
            apply(lf, [const(lf, term)]),
        ],
        visible,
    )
    output = {v: glyph("dout" + str(k), chr(k) if k else "") for k, v in shown.items()}
    for role, field in shown_roles.items():
        for k, value in field.items():
            name = glyph(f"dout{k}.{role}", chr(k))
            output[value] = name
            output_colors[name] = output_roles[role]
    output.update({v: glyph("value" + str(k), f"{k:02X}") for k, v in hexout.items()})
    output[overrun] = g("complete")
    output[sleep[3]] = output[sleep[4]] = glyph("waiting", "[IPC WAIT] ")
    a.add(
        [chain([vals(sleep)[3:], vals(otherpc)], [(1, const(otherpc, inactive))])],
        vis(sleep, otherpc),
    )
    output[lf] = glyph("separator", " | ")
    output[overflow] = output[otherpc[overflow]] = glyph("full", "[OUTPUT LIMIT] ")
    output[timeout] = output[otherpc[timeout]] = glyph("watchdog", "[CPU LIMIT] ")
    output[otherpc[fault]] = glyph("errorB", "[RANGE] ")
    output[lit] = glyph("prompt", "~")
    output[g("outmark")] = glyph("divider", "  >  ")
    output[fault] = glyph("invalid", "[RANGE] ")
    output[done] = glyph("halted", "")
    output.update(
        dict.fromkeys(vis(dyn, rom_pc, [otherpc[v] for v in pc_all]), glyph("more", "[LIMIT] "))
    )
    for d in (inp, used):
        output.update({v: glyph("literal" + str(k), chr(k or 59)) for k, v in d.items()})

    # Mark delimiters only when a boot marker precedes the input. The mark
    # filter skips machine state while retaining previously marked delimiters.
    delimiters = [inp[0], used[0]]
    separator = glyph("input_separator", ";")
    input_colors[separator] = Color.SEPARATOR
    a.add(
        [a.rule(delimiters, const(delimiters, separator), back=[[lit, separator]])],
        visible=[lit, *delimiters],
    )
    sub(output, tag="rlig")
    # Shape each 16-digit snapshot from left to right. The preceding
    # half-row selects the next position, and only the last one advances.
    decode = [sub({v: part[int(chr(n), 16)] for n, v in printed.items()}) for part in bitmap_parts]
    a.add(
        [a.rule(vals(printed), decode[i], back=[vals(bitmap_parts[i - 1])]) for i in range(1, 16)]
        + [apply(vals(printed), [decode[0]])],
        vals(printed),
    )
    highlight_input(glyph, separator)


def highlight_input(glyph: Callable[[str, str], str], separator: str) -> None:
    """Apply display-only syntax coloring after the CPU has finished."""

    def literal(c: str) -> str:
        return "literal" + str(ord(c))

    def colored(prefix: str, chars: Iterable[str], role: Color) -> dict[str, str]:
        forms = {c: glyph(f"{prefix}_{ord(c)}", c) for c in sorted(set(chars))}
        input_colors.update(dict.fromkeys(forms.values(), role))
        return forms

    def replacement(forms: dict[str, str]) -> int:
        return sub({literal(c): name for c, name in forms.items()})

    commands = (
        "ls",
        "pwd",
        "cd",
        "mkdir",
        "write",
        "cat",
        "rm",
        "echo",
        "run",
        "exec",
        "help",
        "exit",
    )
    numeric = ("add", "sub", "mul", "vga", "fill", "blit", "dma", "set", "clear", "shift", "row")
    commands += (*numeric, "wall", "glyph", "type", "show", "new", "edit", "save", "dump", "flip")
    space = literal(" ")
    gap = glyph("input_gap", " ")
    # Propagate across spaces at a command boundary without changing their
    # appearance or the bytes consumed by the guest.
    a.add(
        [a.rule(space, const(space, gap), back=[["prompt", separator, gap]])],
        visible=[],
    )
    command = colored("command", "".join(commands), Color.COMMAND)
    replace_command = replacement(command)
    a.add(
        [
            chain(
                [literal(c) for c in word],
                [(i, replace_command) for i in range(len(word))],
                back=[["prompt", separator, gap]],
                ahead=[[literal(" "), separator, "divider"]],
            )
            for word in commands
        ],
        visible=[],
    )

    def after(word: str) -> list[GlyphSet]:
        return [space, *[command[c] for c in reversed(word)]]

    def arguments(forms: dict[str, str], contexts: Iterable[list[GlyphSet]]) -> list[BaseTable]:
        action = replacement(forms)
        subjects = [literal(c) for c in forms]
        return [a.rule(subjects, action, back=context) for context in contexts]

    printable = [chr(k) for k in range(33, 127) if k != 59]
    number = colored("number", "0123456789+-", Color.NUMBER)
    filename = colored("filename", printable, Color.FILENAME)
    write_filename = colored("write_filename", printable, Color.FILENAME)
    text = colored("text", [*printable, " "], Color.TEXT)

    rules = arguments(
        number,
        [
            *[after(word) for word in numeric],
            [vals(number)],
            [space, vals(number)],
        ],
    )
    files = ("mkdir", "cat", "cd", "rm", "run", "exec", "show", "new", "edit", "save", "dump")
    rules += arguments(filename, [*[after(word) for word in files], [vals(filename)]])
    rules += arguments(write_filename, [after("write"), after("glyph"), [vals(write_filename)]])
    rules += arguments(
        text,
        [after("echo"), after("type"), after("flip"), [space, vals(write_filename)], [vals(text)]],
    )
    a.add(rules, visible=[])


def target_address(target: GlyphField) -> int:
    prefix = field("br" + str(len(target)), range(len(HIABC)))
    hi = action(
        [apply(vals(target), [const(target, prefix[i])], [IM[ord(c)]]) for i, c in enumerate(HIABC)]
        + [apply(vals(target), [const(target, fault)])],
        [IM],
    )
    lo = table(
        [
            apply(
                vals(prefix),
                [sub({p: target.get(32 * n + i, fault) for n, p in prefix.items()})],
                [HI[ord(c)]],
            )
            for i, c in enumerate(ABC)
        ]
        + [apply(vals(prefix), [const(prefix, fault)])],
        vis(prefix, HI),
    )
    return action([apply(vals(target), [hi, lo])], [])


def link_reg(target: GlyphField) -> int:
    # Copy PC+3 via a temporary low digit and a row selector.
    prefix = field("link" + str(len(target)), range(32))
    lo = action(
        [
            chain(
                [vals(target)[i::32], vals(reg["ret"])],
                [(1, const(reg["ret"], prefix[i]))],
            )
            for i in range(min(32, len(target)))
        ],
        [reg["ret"]],
    )
    hi = action(
        [
            chain(
                [vals(target)[j : j + 32], vals(prefix)],
                [(1, move(prefix, reg["ret"], lambda v, j=j: j + v + 3))],
            )
            for j in range(0, len(target), 32)
        ],
        [prefix],
    )
    return action([apply(vals(target), [lo, hi])], [])


def return_pc(target: GlyphField) -> int:
    prefix = field("return" + str(len(target)), range(32))
    lo = action(
        [
            apply(vals(target), [const(target, prefix[i])], [vals(reg["ret"])[i::32]])
            for i in range(32)
        ],
        [reg["ret"]],
    )
    hi = table(
        [
            apply(
                vals(prefix),
                [sub({p: target.get(j + v, fault) for v, p in prefix.items()})],
                [vals(reg["ret"])[j : j + 32]],
            )
            for j in range(0, SIZE, 32)
        ],
        vis(prefix, reg["ret"]),
    )
    return action([apply(vals(target), [lo, hi])], [])


# Slot 0 is a sparse writable image. Keep two (address, byte) records in
# write order. Reads and fetches see the last write to a given address.
STRIDE = 128


def install_overlay() -> list[str]:
    for i in range(2):
        reg[f"col{i}"] = field(f"patchCol{i}", range(STRIDE + 1))
        reg[f"row{i}"] = field(f"patchRow{i}", range(SIZE // STRIDE))
        reg[f"byte{i}"] = field(f"patchVal{i}", range(256))
    return [
        reg[f"{k}{i}"][STRIDE if k == "col" else 0]
        for i in range(2)
        for k in ("col", "row", "byte")
    ]


def write_patch() -> int:
    rules = []
    for i in range(2):
        effects = []
        for k, scale in [("row", STRIDE), ("col", 1)]:
            dest = f"{k}{i}"
            field = reg[dest]
            len_digit = SIZE // STRIDE if k == "row" else STRIDE
            effects.append(
                action(
                    [
                        chain(
                            [
                                pc_all,
                                [X[n] for n in X if (n // scale) % len_digit == v],
                                vals(field),
                            ],
                            [(2, put(dest, v))],
                        )
                        for v in range(len_digit)
                    ],
                    [X, field],
                )
            )
        effects.append(copy("a", f"byte{i}", lambda n: n if n in BYTES else 0))
        rules.append(
            apply(
                pc_all,
                effects,
                [reg[f"col{i}"][STRIDE]] if i == 0 else [vals(reg["col0"]), reg["col1"][STRIDE]],
            )
        )
    rules.append(apply(pc_all, [const(pc_all, fault)]))
    return action(rules, [reg["col0"], reg["col1"]])


def read_patch(original: int, compare: bool) -> list[int]:
    # Only override a load if both address digits match.
    alter = [original]
    for i in range(2):
        c, r = reg[f"col{i}"], reg[f"row{i}"]
        emit = value_test(reg[f"byte{i}"]) if compare else copy(f"byte{i}", "a")
        hit = action(
            [
                apply(pc_all, [emit], [vals(X)[v * STRIDE : v * STRIDE + STRIDE], r[v]])
                for v in range(SIZE // STRIDE)
            ],
            [X, r],
        )
        alter.append(
            action(
                [apply(pc_all, [hit], [vals(X)[v::STRIDE], c[v]]) for v in range(STRIDE)],
                [X, c],
            )
        )
    return alter


def patch_router(standard: int, replace: int) -> list[BaseTable]:
    # First test a single address digit. The chain with no matching patch
    # is the ordinary fast path and costs no extra register copies.
    loaded = reg["edited"]
    source = ROM + "\0\0"
    preset = []
    for offset, k in enumerate(["ir", "im", "high"]):
        groups = defaultdict(list)
        for n, p in rom_pc.items():
            groups[ord(source[n + BASE + offset])].append(p)
        preset.append(
            action(
                [chain([ps, vals(reg[k])], [(1, put(k, v))]) for v, ps in groups.items()],
                [reg[k]],
            )
        )
    prime = action([apply(vals(rom_pc), [*preset, setreg("edited", 1)], [loaded[0]])], [loaded])
    probes = []
    gate = []
    for i in range(2):
        c, r = reg[f"col{i}"], reg[f"row{i}"]
        low = []
        first = defaultdict(list)
        for d, k in enumerate(["ir", "im", "high"]):
            store = copy(f"byte{i}", k)
            high, cols = defaultdict(list), defaultdict(list)
            for n, p in rom_pc.items():
                j = n + BASE + d
                if j >= SIZE:
                    continue
                cols[j % STRIDE].append(p)
                high[j // STRIDE].append(p)
                if not d or source[n + BASE] in (BRANCH + "^" + (IMM if d == 1 else "")):
                    first[j % STRIDE].append(p)
            exact = action([apply(ps, [prime, store], [r[v]]) for v, ps in high.items()], [r])
            low.extend(apply(ps, [exact], [c[v]]) for v, ps in cols.items())
        probes.append(action(low, [c]))
        gate.extend((ps, [c[v]] if not i else [vals(reg["col0"]), c[v]]) for v, ps in first.items())
    check = action(
        [
            apply(vals(rom_pc), [setreg("edited", 0), replace], [loaded[1]]),
            apply(vals(rom_pc), [standard]),
        ],
        [loaded],
    )
    return [apply(ps, [*probes, check], condition) for ps, condition in gate]


overlay = install_overlay()
order = [
    *states,
    *draft,
    *(k for k in reg if k.startswith(("col", "row", "byte"))),
    *"mnopuvwg",
    "mailbox",
]
assert set(order) == set(reg)


def word_add() -> int:
    wide = field("sum9", range(512))
    carry = table(
        [
            chain(
                [vals(wide)],
                [at(move(wide, wide, lambda v: (v + 1) % 512))],
                back=[vals(wide)[256:]],
            )
        ],
        vals(wide),
    )
    steps = []
    for i, (key, src) in enumerate(zip(word, private)):
        steps.append((key, move(reg[key], wide)))
        if i:
            steps.append((key, carry))
        # Two half-byte choices select a single-substitution shift for
        # each lane. The ninth bit survives until the next carry is read.
        rhs = reg[src]
        for scale in [1, 16]:
            rules = []
            for digit in range(1, 16):
                delta = scale * digit
                shift = move(wide, wide, lambda n, delta=delta: (n + delta) % 512)
                match = [rhs[n] for n in D if n // scale % 16 == digit]
                rules.append(apply(vals(wide), [shift], [match]))
            steps.append((key, table(rules, vis(wide, rhs))))
    steps.extend((key, move(wide, reg[key], lambda n: n % 256)) for key in word)
    return fixed(word, steps)


def decimal_shift(divide: bool) -> int:
    # Long division goes from MSB to LSB. Scaling runs in the other
    # direction. A temporary glyph holds the byte and its carry together.
    wide = field("radix10", range(2560))
    steps = []
    keys = word[::-1] if divide else word
    for i, key in enumerate(keys):
        lane = reg[key]
        rules = []
        for carry in range(10 if i else 1):
            if divide:
                op = move(lane, wide, lambda n, c=carry: n + 256 * c)
                cond = {"ahead": [vals(wide)[carry::10]]} if i else {}
            else:
                op = move(lane, wide, lambda n, c=carry: n * 10 + c)
                cond = {"back": [vals(wide)[carry * 256 : carry * 256 + 256]]} if i else {}
            rules.append(chain([vals(lane)], [at(op)], **cond))
        steps.append((key, table(rules, vis(wide, lane))))
    if divide:
        # The last remainder belongs to the low byte, which is the first
        # lane in memory. Read it before restoring the quotient lanes.
        digit = table(
            [
                chain(
                    [
                        vals(wide)[i::10],
                        vals(wide),
                        vals(wide),
                        vals(wide),
                        vals(reg["t"]),
                    ],
                    [(4, put("t", i))],
                )
                for i in range(10)
            ],
            vis(wide, reg["t"]),
        )
        steps.append(("a", digit))
    reduce = (lambda v: v // 10) if divide else (lambda v: v % 256)
    steps.extend((key, move(wide, reg[key], reduce)) for key in word)
    return fixed(word, steps)


def arithmetic(handlers: dict[str, list[int]]) -> None:
    add = word_add()
    invert = fixed(word, [(k, move(reg[k], reg[k], lambda n: 255 - n)) for k in word])
    handlers["u"] = [add]
    # ~(~A + P) equals A - P modulo 2**32.
    handlers["s"] = [invert, add, invert]
    handlers["N"] = [invert, *handlers["+"]]
    handlers["M"] = [flag_if({"k": vals(reg["k"])[128:]})]
    handlers["x"] = [decimal_shift(False)]
    handlers["/"] = [decimal_shift(True)]
    handlers["r"] = [mutate("a", lambda n: n ^ 48)]
    handlers["z"] = [flag_if({"a": vals(A)[:10]})]
    handlers["'"] = [advance(Y, -1, 0)]

    # Preserve the input in AUX, then scan its bits from high to low.
    # Each step doubles the partial product and optionally adds P.
    multiply = [*handlers["w"], *handlers["_"]]
    double = handlers["D"][0]
    for key in reversed(aux):
        source = reg[key]
        byte_steps = []
        for bit in range(7, -1, -1):
            selected = [source[n] for n in D if n & (1 << bit)]
            gated = action([apply(pc_all, [add], [selected])], [source])
            byte_steps.extend([double, gated])
        # Suppress a whole leading zero byte while the product is zero.
        multiply.append(
            action(
                [
                    chain([pc_all], [], ahead=[reg[k][0] for k in word] + [source[0]]),
                    apply(pc_all, byte_steps),
                ],
                [*[reg[k] for k in word], source],
            )
        )
    handlers["*"] = multiply
