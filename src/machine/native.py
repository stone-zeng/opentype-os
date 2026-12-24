"""Single-shape OpenType OS processor. The first glyph of the live frame is the PC.

All instruction handlers are nested GSUB lookups. Only time-independent
decoding of the initial ROM is done at build time. Guest comparisons,
branches, I/O, file searches, and writes take place in the shaper.
"""

from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from functools import cache
from itertools import product
from typing import Any

from fontTools.ttLib.tables.otBase import BaseTable

from .. import debugger
from ..display.framebuffer import Framebuffer
from ..font.color import Color
from ..font.ot import Assembler, GlyphSet
from . import brainfuck
from .guest import OutputRole, image
from .guest import assemble as shell_image
from .isa import (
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


# Logical bank geometry stays fixed even when its payload is scattered.
# The final byte in each row reads as NUL at maximum file size.
SLOTS = BANKS
ROW = 48
RAM = 40
SCREEN = 224
STEPS = 16384
QUANTUM = 32
USER_STEPS = 64
shell = shell_image()
resident = {0: shell, BF_BANK: brainfuck.assemble()}
files = image(shell, resident[BF_BANK])
# Both resident executables share the ROM PC space, but each file has its
# own header and starts at logical disk offset BASE.
origins = {0: 0, BF_BANK: len(files[0]) - BASE + 1}
rom_lines = {
    origins[bank] + pc: line
    for bank, program in resident.items()
    for pc, line in program.lines.items()
}
PROG = "\0".join(blob[BASE:] for blob in files.values()).ljust(SIZE - BASE + 2, "\0")
rom_pc = field("pc", range(SIZE - BASE))
fault = g("fault")
end = g("idle")
done = g("halt")
# Unlike a halted process, a powered-off machine has no scheduler anchor.
powered_off = g("powerOff")
overflow = g("overflow")
timeout = g("timeout")
budget = field("step", range(USER_STEPS + 1))
unlimited = g("unlimited")
paused = g("stepPaused")
step_state = vis(unlimited, budget, paused)
start = g("boot")
lit = g("bar")
raw = field("raw", range(32, 127))
inp = field("key", BYTES)
used = field("used", BYTES)
blank = g("blank")
record_start = g("recordStart")
shown = field("print", BYTES)
missing_char = g("missingChar")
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
    "b": range(SLOTS + 1),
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
    "code": range(SLOTS + 1),
    "length": range(32),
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
draft = {
    "pen": field("pen", BYTES),
    **{f"{plane}{i}": field(f"{plane}{i}", range(16)) for plane in "nh" for i in range(16)},
    **{f"p{i}": field(f"p{i}", range(16)) for i in range(6)},
    "colored": field("colored", range(4)),
}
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
ram = field("ram", D)
slots = {i: field(f"disk{i}", BYTES) for i in range(1, SLOTS)}
unused = g("diskFree")
page = g("diskPage")
PAGE_SIZE = 32
disk_end = g("diskEnd")
bus = field("bus", BYTES)
ram_bus = field("ramBus", D)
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
    # Decode a compact ROM vector as the corresponding branch or call.
    # Preserve the encoded width for the fall-through and return PCs.
    compact = op in BRANCH and shell.is_compact(i)
    if compact:
        index = HIABC.find(PROG[i + 1])
        targets = shell.compact_targets[op]
        opcode[op].append(p)
        jump_target[p] = shell.labels[targets[index]] if 0 <= index < len(targets) else -1
    elif op in ROM_BRANCHES:
        branch, label = ROM_BRANCHES[op]
        opcode[branch].append(p)
        jump_target[p] = shell.labels[label]
    else:
        opcode[op].append(p)
    literal[op, ord(PROG[i + 1])].append(p)
    width = 2 if compact or op in IMM + "0" else 3 if op in BRANCH + "^" else 1
    if i in rom_lines:
        width = len(rom_lines[i]) + 2
    next_pc[p] = rom_pc.get(i + width, done)
    if not compact and op in BRANCH + "^":
        u, v = PROG[i + 1 : i + 3]
        if u in HIABC and v in ABC:
            jump_target[p] = 32 * HIABC.index(u) + ABC.index(v)


CAP = ROW - BASE - 1
dyn = field("ip", range(CAP))
pc_all = vis(rom_pc, dyn)
anchor = vis(pc_all, fault, done, end, overflow, timeout)
overrun = g("overrun", "[SHAPING LIMIT]", 9000, internal=False)
limit = g("lastcell")
more_output = g("moreOutput")
SCREEN_PAGE = 32
display = g("display")
outmark = g("outmark")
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
    # Use direct tables for narrow sources and for frequent ACC/T transfers.
    # Other wide register pairs share a single 256-value bus.
    u, v = reg[src], reg[dst]
    first = order.index(src) < order.index(dst)
    if len(u) < 128 or {src, dst} == {"a", "t"}:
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


@cache
def zero_high() -> int:
    # Most byte loads follow another byte load. Avoid crossing all three
    # upper registers when they already contain zero.
    upper = [reg[k] for k in word[1:]]
    clear = fixed(word[1:], [(k, put(k, 0)) for k in word[1:]])
    return action([apply(pc_all, [], [d[0] for d in upper]), apply(pc_all, [clear])], upper)


def read_byte(src: GlyphField, k: str = "a") -> int:
    A = reg[k]
    load = table(
        [chain([vals(A)], [(0, setv(A, max(n, 0)))], ahead=[v]) for n, v in src.items()],
        vis(A, src),
    )
    return fixed([k], [(k, load)])


def io_input(save_pc: int) -> list[int]:
    # A consumed command terminator starts an output record, even for a
    # silent program. Keep the marker outside the guest's cell budget.
    free = [blank, more_output, limit]
    begin = multi({v: [record_start, v] for v in free}, tag=None)
    record = table([chain([vals(A), free], [(1, begin)])], vis(A, free))
    # Stop the PC if the input FIFO is empty.
    read = table(
        [
            chain(
                [vals(A), v],
                [(0, put("a", n)), (1, move(inp, used))] + ([(0, record)] if n == 0 else []),
            )
            for n, v in inp.items()
        ]
        + [apply(vals(A), [const(A, g("noInput"))])],
        vis(A, inp),
    )
    halt = action(
        [
            chain(
                [pc_all, g("noInput")],
                [(0, save_pc), (0, const(pc_all, end)), (1, const(g("noInput"), A[0]))],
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


@cache
def output_guard() -> int:
    assert SCREEN % SCREEN_PAGE == 0
    extend = multi({more_output: [blank] * SCREEN_PAGE}, tag=None)
    return action(
        [
            chain([pc_all, more_output], [(1, extend)]),
            apply(pc_all, [const(pc_all, overflow)], [limit]),
        ],
        [blank, more_output, limit],
    )


def newline() -> int:
    return action([chain([pc_all, blank], [(1, const(blank, lf))])], [blank])


def address(device: GlyphField, offset: str, base: int = 0, store: bool = False) -> int:
    # Only the selected bank is visible to this memory transaction.
    ptr = reg[offset]
    size = RAM if device is ram else ROW
    indices = [n for n in ptr if base + n < size]
    if store:
        # A distinct store marker per device keeps the byte decoders
        # disjoint, so the assembler can pack them into shared lookups.
        marker = g("storing_" + device[0])
        write = table(
            [chain([marker], [(0, const(marker, device[n]))], back=[A[n]]) for n in device]
            + [apply(marker, [const(marker, device[0])])],
            vis(marker, A),
        )
        effects = [const(device, marker), write]
    else:
        effects = [move(device, ram_bus if device is ram else bus)]
    rules = [
        chain(
            [ptr[j]] + [vals(device)] * (1 + base + j),
            [(1 + base + j, k) for k in effects],
        )
        for j in indices
    ]
    return table(rules, vis(ptr, device))


def load_byte(device: GlyphField) -> int:
    # Restore the selected disk byte in the same lookup that writes ACC.
    return action(
        [
            chain([pc_all, vals(A), v], [(1, put("a", n)), (2, move(bus, device))])
            for n, v in bus.items()
        ]
        + [chain([pc_all, vals(A)], [(1, put("a", 0))])],
        [A, bus],
    )


@cache
def peek_ram() -> int:
    """Read RAM[Y] into the low byte without clearing the upper lanes."""
    return peek_byte(ram, Y, range(RAM))


def access_ram(op: str) -> list[int]:
    if op == ".":
        return [fixed("y", [("y", address(ram, "y", store=True))])]
    if op == ",":
        return [peek_ram(), zero_high()]
    locate = fixed("y", [("y", address(ram, "y"))])
    restore = action([chain([pc_all, vals(ram_bus)], [(1, move(ram_bus, ram))])], [ram_bus])
    return [locate, value_test(ram_bus), restore]


def probe(nonempty: bool) -> list[int]:
    """Probe the resident directory first, then the writable banks."""
    hit = field("bankHit", [BF_BANK, *slots])
    match = const(B[0], hit[BF_BANK])
    steps = [fixed("ab", [("b", match)], {} if nonempty else {"a": A[ord(files[BF_BANK][0])]})]
    scans = []
    for i, slot in slots.items():
        before = [B[BF_BANK], *vals(B)[:i]]
        mark = const(before, hit[i])
        if nonempty:
            steps.append(
                action(
                    [chain([pc_all, before], [(1, mark)], ahead=[vals(slot)[1:]])], [B, hit, slot]
                )
            )
        else:
            # Index by A directly. Once matched, B is tagged and subsequent
            # probes cannot move it on to another file with the same prefix.
            scan = table(
                [chain([A[n], before], [(1, mark)], ahead=[value]) for n, value in slot.items()],
                vis(A, B, hit, slot),
            )
            scans.append(("a", scan))
    if scans:
        # Keep the shaping cursor on ACC for all name probes. Each scan
        # checks the live bank tag before looking ahead into its slot.
        steps.append(fixed("a", scans))
    steps.append(
        action(
            [
                chain([pc_all, vals(F), vals(hit)], [(1, put("f", 1)), (2, move(hit, B))]),
                chain([pc_all, vals(F)], [(1, put("f", 0))]),
            ],
            [F, hit, B],
        )
    )
    return steps


@cache
def open_bank() -> int:
    """Expand the rest of a header on first use. Probes need only byte zero."""
    init = {i: g("init" + str(i)) for i in slots}
    expand = multi({init[i]: [slot[0]] * (BASE - 1) for i, slot in slots.items()}, tag=None)
    rules = []
    for i, slot in slots.items():
        split = action([chain([pc_all, vals(slot), init[i]], [(2, expand)])], [slot, init[i]])
        rules.append(apply(pc_all, [split], [B[i]]))
    return action(rules, [B])


@cache
def allocate() -> list[int]:
    """Reserve a replacement body in the shared pool, returning success in F.

    A mark filter exposes just the selected bank's cells in physical order,
    even when other files occupy the holes. Check space including the old
    body before returning any cells. The end marker hides the EOF padding.
    """
    length = reg["length"]
    # Materialize one more page only if the existing free list is too short.
    # A single request never exceeds a page.
    assert POOL % PAGE_SIZE == 0 and PAGE_SIZE >= CAP
    grow = multi({page: [unused] * PAGE_SIZE}, tag=None)
    expand = action([chain([pc_all, page], [(1, grow)])], [page])
    prepare = action(
        [chain([pc_all, size], [], ahead=[unused] * n) for n, size in length.items()]
        + [apply(pc_all, [expand])],
        [length, unused],
    )
    rules = []
    for i, slot in slots.items():
        header = [vals(slot)] * BASE
        # The first BASE visible cells are always the header. Count
        # them in lookahead to keep the input span local to the CPU.
        available = vis(slot, unused)
        check = action(
            [
                chain([pc_all, vals(F), size], [(1, put("f", 1))], ahead=[available] * (BASE + n))
                for n, size in length.items()
            ],
            [F, length, slot, unused, disk_end],
        )
        release = const(slot, unused)
        clear = action(
            [chain([pc_all, F[1]], [], ahead=[*header, disk_end])]
            + [
                chain(
                    [pc_all, F[1], *header] + [vals(slot)] * n,
                    [(2 + BASE + j, release) for j in range(n)],
                )
                for n in range(CAP, 0, -1)
            ],
            [F, slot, disk_end],
        )
        claim = const(unused, slot[0])
        reserve = action(
            [
                chain([pc_all, F[1], size] + [unused] * n, [(3 + j, claim) for j in range(n)])
                for n, size in length.items()
                if n
            ],
            [F, length, unused],
        )
        rules.append(apply(pc_all, [check, clear, reserve], [B[i]]))
    return [open_bank(), prepare, setreg("f", 0), action(rules, [B])]


def compare_name(slot: GlyphField, offsets: Sequence[int]) -> int:
    """Compare ACC with a name byte without copying either onto the disk bus."""
    # Test each possible bit difference in lookahead. The final presence
    # check distinguishes unopened banks, whose headers read as zero.
    rules = []
    for shift in range(max(slot).bit_length()):
        mask = 1 << shift
        for bit in (0, mask):
            acc = [v for n, v in A.items() if n & mask == bit]
            data = [v for n, v in slot.items() if n & mask != bit]
            for j in offsets:
                ahead = [acc, X[j]] + [vals(slot)] * j + [data]
                rules.append(chain([pc_all, vals(F)], [(1, put("f", 0))], ahead=ahead))
    for j in offsets:
        ahead = [[A[n] for n in slot], X[j]] + [vals(slot)] * (j + 1)
        rules.append(chain([pc_all, vals(F)], [(1, put("f", 1))], ahead=ahead))
    rules.append(chain([pc_all, vals(F)], [(1, put("f", 0))]))
    return action(rules, [F, A, X, slot])


def access_disk() -> dict[str, list[int]]:
    select = action(
        [chain([pc_all, B[i], vals(X)], [(2, address(slot, "x"))]) for i, slot in slots.items()],
        [B, X],
    )
    # The name's first byte, its terminator and the directory flag are
    # read for every entry by ls. Keep these accesses local to the CPU.
    # Limit the lookahead tables to common short names and small reads.
    # Other entries and offsets still use the shared bus.
    prefix_offsets = (1, 2, 3)
    fast_banks = 6
    fast = []
    # Header terminators, parent, file type and short payloads can be
    # tested against NUL without moving a disk byte onto the shared bus.
    zero_offsets = (*range(1, 11), BASE, BASE + 1)
    zeros = []
    names = []
    load = action([apply(pc_all, [load_byte(slot)], [B[i]]) for i, slot in slots.items()], [B])
    for i, slot in slots.items():
        first = table(
            [a.rule(vals(A), put("a", n), ahead=[v]) for n, v in slot.items()],
            vis(A, slot),
        )
        payload = []
        if i <= fast_banks:
            prefix = compare_name(slot, prefix_offsets)
            names.append(apply(pc_all, [prefix], [B[i], [X[j] for j in prefix_offsets]]))
            offsets = range(BASE, BASE + (12 if i <= 2 else 1))
            payload.append(
                apply(pc_all, [peek_byte(slot, X, offsets)], [vals(A), [X[j] for j in offsets]])
            )
        decode = action(
            [
                chain([pc_all, vals(A), X[0]], [(1, first)]),
                *[
                    chain(
                        [pc_all, vals(A), X[j]],
                        [(1, put("a", 0))],
                        ahead=[vals(slot)] * j + [slot[0]],
                    )
                    for j in (1, 10)
                ],
                chain(
                    [pc_all, vals(A), X[10]],
                    [(1, put("a", ord("/")))],
                    ahead=[vals(slot)] * 10 + [slot[ord("/")]],
                ),
                *payload,
                apply(pc_all, [select, load]),
            ],
            [A, X, slot],
        )
        fast.append(apply(pc_all, [decode], [B[i]]))
        zero = action(
            [
                chain(
                    [pc_all, vals(F)],
                    [(1, put("f", 0))],
                    ahead=[X[j]] + [vals(slot)] * j + [vals(slot)[1:]],
                )
                for j in zero_offsets
            ]
            + [chain([pc_all, vals(F)], [(1, put("f", 1))])],
            [F, X, slot],
        )
        zeros.append(apply(pc_all, [zero], [B[i]]))
    zero_test = action(zeros, [B])
    read = action(fast, [B])
    compare = action(
        [chain([pc_all, vals(F), A[n]], [(1, put("f", 1))], ahead=[v]) for n, v in bus.items()]
        + [
            chain([pc_all, vals(F)], [(1, put("f", 0))], ahead=[vals(A), vals(bus)]),
            chain([pc_all, vals(F)], [(1, put("f", 1))], ahead=[A[0]]),
            chain([pc_all, vals(F)], [(1, put("f", 0))]),
        ],
        [F, A, bus],
    )
    restore = action(
        [chain([pc_all, B[i], vals(bus)], [(2, move(bus, slot))]) for i, slot in slots.items()],
        [B, bus],
    )
    name_test = action([*names, apply(pc_all, [select, compare, restore])], [B, X])
    test = action(
        [
            apply(pc_all, [zero_test], [A[0], [X[j] for j in zero_offsets]]),
            apply(pc_all, [name_test]),
        ],
        [A, X],
    )

    # Each ROM bank exposes the same logical header and data offsets as
    # a writable file. Group addresses by byte for indexed loads and tests.
    def rom_access(blob: str) -> tuple[int, int]:
        groups = defaultdict(list)
        for i, char in enumerate(blob.ljust(SIZE, "\0")):
            groups[ord(char)].append(X[i])
        get = table(
            [chain([vals(A)], [(0, put("a", n))], ahead=[xs]) for n, xs in groups.items()],
            vis(A, X),
        )
        compare = action(
            [
                chain([pc_all, vals(F), A[n]], [(1, put("f", 1))], ahead=[xs])
                for n, xs in groups.items()
            ]
            + [chain([pc_all, vals(F)], [(1, put("f", 0))])],
            [F, A, X],
        )
        return fixed("a", [("a", get)]), compare

    get, cmp = rom_access(files[0])
    app_get, app_cmp = rom_access(files[BF_BANK])
    store = action(
        [
            chain([pc_all, B[i], vals(X)], [(2, address(slot, "x", store=True))])
            for i, slot in slots.items()
        ],
        [B, X],
    )
    open_header = action(
        [
            apply(vals(dyn), [open_bank()]),
            apply(pc_all, [open_bank()], [X[0]]),
        ],
        [X],
    )
    valid = vals(X)[:ROW]

    def route(rom: list[int], app: int, ops: list[int]) -> int:
        return action(
            [
                apply(pc_all, rom, [B[0]]),
                apply(pc_all, [app], [B[BF_BANK]]),
                apply(pc_all, ops, [vals(B), valid]),
                apply(pc_all, [const(pc_all, fault)]),
            ],
            [B, X],
        )

    return {
        "@": [
            route(read_patch(get, False), app_get, [read]),
            zero_high(),
        ],
        "%": [route(read_patch(cmp, True), app_cmp, [test])],
        "$": [route([write_patch()], const(pc_all, fault), [open_header, store])],
    }


def file_snapshot() -> tuple[list[int], list[BaseTable]]:
    """Take a read-only copy of the current payload for indexed byte loads.

    The copy sits next to the original bytes, even for a fragmented file.
    Each subsequent load only looks ahead, avoiding a round trip to disk.
    """
    cache = field("cache", BYTES)
    empty = multi({v: [] for v in cache.values()}, tag=None)
    discard = action(
        [
            chain([pc_all] + [vals(cache)] * n, [(j, empty) for j in range(n, 0, -1)])
            for n in range(CAP, 0, -1)
        ],
        [cache],
    )
    load = multi({v: [v, cache[n]] for slot in slots.values() for n, v in slot.items()}, tag=None)

    # HarfBuzz tracks at most 64 input positions per context, including
    # the new glyphs. Snapshot the payload in two independent windows.
    def window(slot: GlyphField, start: int, stop: int) -> int:
        return action(
            [
                chain(
                    [pc_all] + [vals(slot)] * (BASE + n),
                    [(BASE + j, load) for j in range(n, start, -1)],
                )
                for n in range(stop, start, -1)
            ],
            [slot],
        )

    rules = [
        apply(pc_all, [window(slot, 0, 16), window(slot, 16, CAP)], [B[bank]])
        for bank, slot in slots.items()
    ]
    return [discard, action(rules, [B])], cached_switches(cache)


def cached_switches(cache: GlyphField) -> list[BaseTable]:
    """Decode inline switch tables using the same absolute PCs as JUMP."""

    # The two default targets precede NUL-terminated (byte, PC) pairs.
    def target(pos: int) -> int:
        address = HIABC.index(PROG[pos]) * 32 + ABC.index(PROG[pos + 1])
        return const(pc_all, rom_pc[address])

    switches = []
    for bank, program in resident.items():
        for offset in program.switches:
            pos = origins[bank] + offset
            pc = rom_pc[pos]
            default, eof = target(pos + 1), target(pos + 3)
            cases = {}
            j = pos + 5
            while PROG[j] != "\0":
                cases[cache[ord(PROG[j])]] = target(j + 1)
                j += 3
            branches = []
            for j in range(CAP):
                prefix = [X[BASE + j]] + [vals(cache)] * j
                for byte, jump in cases.items():
                    branches.append(apply(pc, [jump], [*prefix, byte]))
                branches.append(apply(pc, [default], [*prefix, vals(cache)]))
            branches.append(apply(pc, [eof]))
            switches.append(apply(pc, [table(branches, vis(pc, X, cache))]))
    return switches


def peek_byte(data: GlyphField, ptr: GlyphField, offsets: Sequence[int]) -> int:
    """Read an indexed byte by lookahead, leaving its storage undisturbed."""
    read = [setv(A, 0)]
    for shift in range(max(data).bit_length()):
        mask = 1 << shift
        ones = [v for n, v in data.items() if n & mask]
        bit = move(A, A, lambda n, mask=mask: n | mask)
        read.append(
            table(
                [
                    chain([vals(A)], [(0, bit)], ahead=[ptr[j]] + [vals(data)] * j + [ones])
                    for j in offsets
                ],
                vis(A, ptr, data),
            )
        )
    return fixed("a", [("a", k) for k in read])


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


def assemble(video: Framebuffer, stops: debugger.StopAddresses) -> int:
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
    op("I", *io_input(stops.save))
    screen_guard = output_guard()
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
    # Write the four bytes and the newline in one terminal transaction.
    # At a page boundary the last few cells still need individual guards.
    lanes = [
        table(
            [a.rule(blank, const(blank, hexout[n]), back=[v]) for n, v in reg[k].items()],
            vis(blank, reg[k]),
        )
        for k in reversed(word)
    ]
    writes = [*lanes, const(blank, lf)]
    checked = [step for k in reversed(word) for step in (screen_guard, send_byte(k, hexout))]
    op(
        "O",
        action(
            [
                chain([pc_all] + [blank] * len(writes), enumerate(writes, 1)),
                apply(pc_all, [*checked, screen_guard, newline()]),
            ],
            [blank],
        ),
    )
    op("[", setreg("b", 0))
    op("]", advance(B, 1, 0))

    # Numeric bank IDs continue past '9'. Retain the old four-bank
    # aliases below '0' for short programs that use punctuation.
    def bank_number(value: int) -> int:
        if value == 48 + BF_BANK:
            return BF_BANK
        return (value - 48) % (4 if value < 48 else SLOTS)

    op("B", copy("a", "b", bank_number))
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
    # Exchange two independent RAM cursors without clobbering ACC.
    swap_y = field("swapY", range(RAM))
    saved_y = reg["s"]
    take_saved = table(
        [chain([vals(swap_y)], [(0, const(swap_y, Y[n]))], ahead=[saved_y[n]]) for n in saved_y],
        vis(swap_y, saved_y),
    )
    swap = action(
        [
            chain([pc_all, v, vals(saved_y)], [(1, take_saved), (2, setv(saved_y, n))])
            for n, v in swap_y.items()
        ],
        [swap_y, saved_y],
    )
    op("i", fixed("y", [("y", move(Y, swap_y))]), swap)
    op("d", copy("y", "a"), zero_high())
    op("2", copy("a", "y", lambda n: n % RAM))
    for c in ",.:":
        op(c, *access_ram(c))
    # ROM-only fused cursor advance and byte load for command parsing.
    op("9", *handlers["}"], *handlers[","])
    handlers.update(access_disk())
    snapshot, switches = file_snapshot()
    op("o", *snapshot)
    # In ROM these short-jump bytes provide byte operations and a RAM
    # clear from the current cursor to the end of the process's memory.
    op(
        "p",
        action(
            [
                chain(
                    [pc_all, Y[y]] + [vals(ram)] * RAM,
                    [(j + 2, setv(ram, 0)) for j in range(y, RAM)],
                )
                for y in Y
            ],
            [Y, ram],
        ),
    )
    op("c", mutate("r", lambda n: (n + 1) & 255))
    for opcode, key in (("e", "r"), ("b", "aux0")):
        op(opcode, mutate(key, lambda n: (n - 1) & 255), flag_if({key: reg[key][0]}))
    op("l", mutate("t", lambda n: (n + 1) & 255))
    op("m", mutate("t", lambda n: (n - 1) & 255))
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
    op("K", flag_if({"b": [B[n] for n in files]}), held)
    op("P", spawn(stops.clear))
    op("X", copy("b", "code"), exec_bank())
    op("H", stops.save, const(pc_all, done))
    op("\0", stops.save, const(pc_all, done))
    # ROM bytecodes share encodings with direct jumps in short user programs.
    op("h", shutdown(video))
    op("f", *probe(False))
    op("g", *probe(True))
    op(
        "j",
        action(
            [
                chain([pc_all, X[n + BASE], vals(reg["length"])], [(2, put("length", n))])
                for n in range(CAP + 1)
            ],
            [X, reg["length"]],
        ),
    )
    op("k", setreg("length", 16))
    op("a", *allocate())
    inc = sub(next_pc)
    jump = sub({p: rom_pc.get(n, fault) for p, n in jump_target.items()})
    addr = {p: i for i, p in rom_pc.items()}
    retaddr = {p: addr[next_pc[p]] for p in group("&") if next_pc[p] in addr}
    call = action(
        [chain([p, vals(reg["ret"])], [(1, put("ret", i))]) for p, i in retaddr.items()],
        [reg["ret"]],
    )
    ret = return_pc(rom_pc)
    rules = [
        *switches,
        apply(group("J"), [jump]),
        apply(group("&"), [call, jump]),
        apply(group("~"), [ret]),
    ]
    for c, v in [("T", 1), ("|", 0)]:
        rules.append(apply(group(c), [jump], [F[v]]))
    # Resolve the resident program's immediate SEEK addresses at build time.
    seeks = defaultdict(list)
    for p in group("^"):
        seeks[jump_target.get(p, 0)].append(p)
    for address, sites in seeks.items():
        rules.append(apply(sites, [setreg("x", address), inc]))
    # EXPECT performs NEXT LOAD, CMP IMM and ERR IF CLEAR in one fetch.
    reject = const(pc_all, rom_pc[shell.labels["error"]])
    expect = action([apply(pc_all, [inc], [F[1]]), apply(pc_all, [reject])], [F])
    rules.append(apply(group("0"), [*handlers["9"], immediate("0", True), expect]))
    # PUTS expands one terminal cell, like a bitmap transfer. One write per
    # line avoids exhausting the shaper's work limit on short inputs.
    for offset, text in rom_lines.items():
        pc = rom_pc[offset]
        write = multi({blank: [*(shown[ord(ch)] for ch in text), lf]}, tag=None)
        send = action([chain([pc, blank], [(1, write)])], [blank])
        rules.append(apply(pc, [screen_guard, send, inc]))
    for (instruction, byte), sites in literal.items():
        if instruction == "\\":
            rules.append(apply(sites, [setreg("im", byte), *handlers[instruction], inc]))
    for c, steps in handlers.items():
        if c != "\\" and group(c):
            rules.append(apply(group(c), steps + ([] if c in "Hh\0X" else [inc])))
    rules.append(apply(pc_all, [inc]))
    standard = action(rules, [F])
    overrides = patch_router(standard, dynamic(handlers, True))
    timer = reg["fuel"]
    # A shared countdown follows the register banks. Count the same fetch
    # attempts as fuel, including blocked I/O, but never charge ROM execution.
    tick = sub({v: budget[n - 1] if n > 1 else paused for n, v in budget.items()})
    execute = [
        (1, move(timer, timer, lambda n: min(n + 1, USER_STEPS))),
        at(fetch()),
        at(dynamic(handlers)),
    ]
    ram_cycle = action(
        [
            chain([vals(dyn), vals(timer), budget[0]], [(2, tick)]),
            apply(vals(dyn), [const(dyn, timeout)], [timer[USER_STEPS]]),
            # Avoid moving the shaping cursor past both register banks on
            # every instruction during unrestricted execution.
            chain([vals(dyn), vals(timer)], execute, ahead=[unlimited]),
            chain([vals(dyn), vals(timer), vals(budget)], [(2, tick), *execute]),
        ],
        [timer, step_state],
    )
    return table(
        [
            chain([pc_all], [], ahead=[paused]),
            apply(vals(dyn), [ram_cycle]),
            *overrides,
            apply(vals(rom_pc), [standard]),
        ],
        vis(pc_all, paused, reg["col0"], reg["col1"]),
    )


def fresh_terminal() -> list[str]:
    return [outmark] + [blank] * SCREEN_PAGE + [more_output] * (SCREEN // SCREEN_PAGE - 1) + [limit]


def terminal_output(dma) -> list[str]:
    return vis(shown, missing_char, lf, hexout, dma.printed, dma.colored, *shown_roles.values())


def boot(video: Framebuffer) -> None:
    debugger.history.select_input(video.cpu)
    a.multi(
        {
            start: [
                overrun,
                rom_pc[0],
                sleep[0],
                *[reg[k][0] for k in states],
                g("allocRAM"),
                inactive,
                g("allocChild"),
                video.axis.level[0],
            ]
        }
    )
    a.multi({state: [state, *overlay, lit] for state in vis(budget, unlimited)})
    a.multi({g("allocRAM"): [ram[0]] * RAM})
    # Allocate storage only after boot, keeping ordinary text unchanged.
    rhs = [display, *[slot[0] for slot in slots.values()]]
    rhs += [g("init" + str(i)) for i in slots]
    rhs += [page] * (POOL // PAGE_SIZE) + [disk_end] * 3
    rhs.extend([*[reg[k][0] for k in "mnopuvwg"], reg["mailbox"][0], g("allocB")])
    rhs.extend([video.dma.scratch, video.off])
    input_end = g("inputEnd")
    keys = vis(lit, raw)
    last = a.multi({v: [v, input_end] for v in keys}, tag=None)
    a.add([chain([keys], [], ahead=[vals(raw)]), apply(keys, [last])], keys)
    init_devices = a.multi({input_end: rhs}, tag=None)
    a.add([chain([input_end], [(0, init_devices)], back=[overrun])], vis(overrun, input_end))

    a.multi({display: fresh_terminal()})
    a.multi({g("allocB"): [ram[0]] * RAM})
    sub({v: inp[0 if k == 59 else k] for k, v in raw.items()}, tag="rlig")


def run(video: Framebuffer) -> None:
    boot(video)
    stops = debugger.StopAddresses(video.cpu)
    cycle = assemble(video, stops)
    schedule(cycle, video)
    a.multi({v: [] for v in vis(budget, unlimited)})
    debugger.install(video, stops)
    render(video)
    video.scanout()


def shutdown(video: Framebuffer) -> int:
    """Stop the machine, including a child blocked on input, IPC or video."""
    stop = const(pc_all, powered_off)
    child = vis(otherpc, pendingB, video.park.values())
    return table(
        [
            chain(
                [pc_all, vals(sleep), child],
                [(2, const(child, inactive)), (1, setv(sleep, 0)), (0, stop)],
            ),
            # The second shell can own the terminal after the first exits.
            apply(pc_all, [stop]),
        ],
        vis(pc_all, sleep, child),
    )


def exec_bank() -> int:
    return action(
        [
            *[apply(pc_all, [const(pc_all, rom_pc[pc])], [B[n]]) for n, pc in origins.items()],
            apply(pc_all, [const(pc_all, dyn[0])]),
        ],
        [B],
    )


def spawn(clear_pc: int) -> int:
    # The other context is dormant while its PC is 'done'. Its registers
    # have different glyph names, so that it cannot shadow the active set.
    # Delay the second register bank until the first spawn. Otherwise every
    # shell I/O and directory probe has to skip it, even on a single task.
    alloc = g("allocChild")
    expand = multi({alloc: [d[0] for d in parked.values()]}, tag=None)
    reserve = action([chain([pc_all, alloc], [(1, expand)])], [alloc])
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
    # A zero pen marks the draft unavailable, whether or not it has a
    # second plane. NEW or EDIT initializes all pixels before the next use.
    clear_draft = table(
        [chain([inactive, vals(draft["pen"])], [(1, put("pen", 0))])],
        vis(inactive, draft["pen"], ram),
    )
    start_child = table(
        [
            chain(
                [pc_all, sleep[0], vals(F), B[n], inactive, vals(parked_code)],
                [
                    (4, clear_pc),
                    (4, clear),
                    (4, scrub),
                    (4, clear_draft),
                    (5, setv(parked_code, n)),
                    (4, const(inactive, otherpc[rom_pc[origins[n]] if n in origins else dyn[0]])),
                    (2, put("f", 1)),
                    (1, setv(sleep, 1)),
                ],
            )
            for n in B
        ],
        vis(pc_all, sleep, F, B, inactive, parked_code),
    )
    return action([apply(pc_all, [setreg("f", 0), reserve, start_child])], [])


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
    # After A exits, B can use the whole quantum with one register swap.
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
            chain([anchor], [], ahead=[vals(sleep)[1:], paused]),
            apply(pc_all, [dispatch, cleanup], [sleep[1]]),
            apply([done, end, fault, timeout, overflow], [release], [sleep[2]]),
            apply(anchor, [unblock], [[sleep[3], sleep[4]]]),
        ],
        vis(anchor, sleep, step_state),
    )
    block = table([chain([anchor], [(0, cycle), (0, bstep)] * QUANTUM)], anchor)
    # A paused machine has no scheduler anchor. Borrow the input wait PCs
    # between dispatches (B is already parked) and restore them for inspection.
    frozen = pendingPC | {p: g("stepHold." + p) for p in anchor if p not in pendingPC}
    suspend = sub(frozen)
    wakeable = table(
        [
            chain([anchor], [at(suspend)], ahead=[vals(sleep), paused]),
            apply(pc_all, [block]),
            apply(anchor, [solo, cleanup], [sleep[1]]),
            apply(anchor, [release], [sleep[2]]),
        ],
        vis(anchor, sleep, step_state),
    )
    # Keep the original interrupt cadence for short programs. Longer
    # sessions spend more cycles on file operations between video passes.
    rounds = 16
    interval = 3
    start_index = len(a.features["rlig"])
    a.add([apply(anchor, [wakeable] * interval)])
    # Do not retire a queued DMA request after the selected CPU instruction.
    for pending in (video.wait, video.park):
        hold = {p: g("stepHold." + p) for p in pending.values()}
        frozen.update(hold)
        a.add([a.rule(vals(pending), sub(hold), ahead=[paused])], vis(pending, step_state))
    video.service()
    end_index = len(a.features["rlig"])
    a.repeat(start_index, end_index, rounds - 1)
    remaining = 32 - rounds
    tail = (STEPS // QUANTUM - rounds * interval) // remaining
    assert (interval * rounds + tail * remaining) * QUANTUM == STEPS
    next_index = len(a.features["rlig"])
    a.add([apply(anchor, [wakeable] * tail)])
    a.repeat(start_index + 1, end_index)
    a.repeat(next_index, len(a.features["rlig"]), remaining - 1)
    sub({v: k for k, v in frozen.items()}, tag="rlig")


def fetch() -> int:
    # RAM programs use a raw three-byte instruction window. Restore the
    # selected bytes before executing, including for self-modifying stores.
    tags = [field("fetch" + str(i), (*BYTES, -1)) for i in range(3)]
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
        # Three shared zero bytes finish the fetch window at EOF. Give
        # them distinct tags so restoration never extends the file.
        slot = {**slot, -1: disk_end}
        choose = table(
            [
                chain(
                    [dyn[j], *[vals(slot)] * (BASE + j + 3)],
                    [(1 + BASE + j + i, move(slot, d)) for i, d in enumerate(tags)],
                )
                for j in range(CAP)
            ]
            + [apply(vals(dyn), [const(dyn, done)])],
            vis(dyn, slot),
        )
        # One pass latches the opcode and puts the fetched bytes back in place.
        latch = action(
            [
                chain(
                    [vals(dyn), vals(IR), v, vals(tags[1]), vals(tags[2])],
                    [
                        *operands(chr(max(code, 0))),
                        (1, put("ir", max(code, 0))),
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
    jump, select_target, prefix = target_address(target)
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
    if patched and shell.compact_start is not None:
        # A patched instruction in this section uses the same two-byte
        # branch encoding as the ordinary ROM decoder. Targets are indexed
        # by the possibly patched operand, not by the original PC.
        compact_scope = vals(rom_pc)[shell.compact_start : len(shell.code)]
        # The same alphabet encodes high address digits and vector indices.
        for op, targets in shell.compact_targets.items():
            resolve = sub(
                {
                    glyph: rom_pc[shell.labels[targets[i]]] if i < len(targets) else fault
                    for i, glyph in prefix.items()
                }
            )
            compact_jump = [select_target, resolve]
            if op in "T|":
                compact_branch = action(
                    [
                        apply(compact_scope, compact_jump, [F[int(op == "T")]]),
                        apply(compact_scope, [nxt[2]]),
                    ],
                    [F],
                )
                steps = [compact_branch]
            elif op == "&":
                # Share the full-width link table and back up one byte.
                steps = [*handlers["&"], mutate("ret", lambda n: n - 1), *compact_jump]
            else:
                steps = compact_jump
            rules.append(apply(compact_scope, steps, [IR[ord(op)]]))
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


def render(video: Framebuffer) -> None:
    def glyph(name: str, text: str) -> str:
        return g(name, text, len(text) * 600, internal=False)

    # When the second shell owns the terminal, its shutdown also clears
    # the first process's exit status, which precedes it in the buffer.
    stopped = [done, end, fault, timeout, overflow]
    a.add(
        [
            chain(
                [stopped, vals(sleep), powered_off],
                [
                    (0, const(stopped, powered_off)),
                    (1, setv(sleep, 0)),
                    (2, const(powered_off, inactive)),
                ],
            )
        ],
        vis(stopped, sleep, powered_off),
    )

    # Before scanout, discard output from either process but leave the
    # prompt and input glyphs intact. Each deletion exposes the next cell.
    printed = video.dma.printed
    visible = terminal_output(video.dma)
    clear = vis(outmark, visible, record_start, video.margin, video.storage())
    drop = multi({v: [] for v in clear}, tag=None)
    a.add([a.rule(clear, drop, back=[powered_off])], vis(powered_off, clear))
    video.terminal.index_records()

    # Keep separators between outputs, suppress the final line break.
    a.add(
        [
            chain([lf], [], ahead=[visible]),
            apply(lf, [const(lf, term)]),
        ],
        visible,
    )
    output = {v: glyph("dout" + str(k), chr(k) if k else "") for k, v in shown.items()}
    output[missing_char] = g("missingGlyph", width=600, internal=False)
    for role, field in shown_roles.items():
        for k, value in field.items():
            name = glyph(f"dout{k}.{role}", chr(k))
            output[value] = name
            output_colors[name] = output_roles[role]
    output.update({v: glyph("value" + str(k), f"{k:02X}") for k, v in hexout.items()})
    output[overrun] = g("complete")
    # Live PCs normally indicate that the line exhausted its shaping budget.
    # An intentional stop instead produces one shared terminal diagnostic.
    for live in (pc_all, [otherpc[p] for p in pc_all]):
        a.add([a.rule(live, const(live, g("complete")), ahead=[paused])], vis(live, paused))
    output[paused] = glyph("paused", "[PAUSED] ")
    output[sleep[3]] = output[sleep[4]] = glyph("waiting", "[IPC WAIT] ")
    a.add(
        [chain([vals(sleep)[3:], vals(otherpc)], [(1, const(otherpc, inactive))])],
        vis(sleep, otherpc),
    )
    output[lf] = glyph("separator", " | ")
    output[overflow] = output[otherpc[overflow]] = glyph("full", "[OUTPUT LIMIT] ")
    output[timeout] = output[otherpc[timeout]] = glyph("watchdog", "[CPU LIMIT] ")
    output[otherpc[fault]] = glyph("errorB", "[RANGE] ")
    output[lit] = glyph("prompt", PROMPT)
    output[outmark] = glyph("divider", "  >  ")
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
    video.glyphs.scanout(video)
    video.terminal.layout(output, separator, video.glyphs)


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
        "bf",
        "qr",
        "help",
        "exit",
        "bye",
        "cls",
    )
    numeric = (
        "pal",
        "master",
        "axis",
        "add",
        "sub",
        "mul",
        "vga",
        "game",
        "bow",
        "fill",
        "blit",
        "dma",
        "set",
        "clear",
        "shift",
        "row",
    )
    commands += ("liga", "salt", "ord", "chr", "map", "play")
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
    rules += arguments(
        write_filename,
        [
            *[after(word) for word in ("write", "glyph", "bf", "liga", "salt", "map")],
            [vals(write_filename)],
        ],
    )
    rules += arguments(
        text,
        [
            after("qr"),
            after("ord"),
            after("chr"),
            after("echo"),
            after("type"),
            after("flip"),
            [space, vals(write_filename)],
            [vals(text)],
        ],
    )
    a.add(rules, visible=[])


def target_address(target: GlyphField) -> tuple[int, int, GlyphField]:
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
    return action([apply(vals(target), [hi, lo])], []), hi, prefix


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
    source = files[0].ljust(SIZE + 2, "\0")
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
                if n >= origins[BF_BANK]:
                    continue
                j = n + BASE + d
                if j >= SIZE:
                    continue
                cols[j % STRIDE].append(p)
                high[j // STRIDE].append(p)
                op = source[n + BASE]
                if (
                    not d
                    or op == "^"
                    or (op in BRANCH and (d == 1 or not shell.is_compact(n)))
                    or (d == 1 and op in IMM)
                ):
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
    *(f"{key}{i}" for i in range(2) for key in ("col", "row", "byte")),
    *"mnopuvwg",
    "mailbox",
]
assert len(order) == len(reg) and set(order) == set(reg)


def word_add() -> int:
    # Fixed arithmetic operations restore their lanes before another operation starts.
    wide = field("arith", range(512))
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
    wide = field("arith", range(2560))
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
