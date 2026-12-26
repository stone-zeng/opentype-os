"""Instruction snapshots for the optional disassembly debugger."""

from collections import defaultdict
from collections.abc import Callable, Iterator, Mapping
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.machine.native import NativeMachine

from src.display.framebuffer import Framebuffer
from src.font.color import Color
from src.machine.isa import BRANCH, IMM

TAG = "ss04"

# The byte is always shown alongside the name, including for unknown opcodes.
NAMES = {
    "+": "INC",
    "-": "DEC",
    "D": "DOUBLE",
    "_": "CLEAR",
    '"': "LOAD IMM",
    "=": "CMP IMM",
    "`": "TEST ZERO",
    "I": "INPUT",
    "E": "EMIT",
    ";": "PUTS",
    "#": "NEWLINE",
    "O": "OUTPUT HEX",
    "[": "BANK ZERO",
    "]": "BANK NEXT",
    "B": "SET BANK",
    "G": "GET CODE BANK",
    "V": "GET BANK",
    "(": "X ZERO",
    ")": "X BASE",
    ">": "X NEXT",
    "<": "X PREV",
    "{": "Y ZERO",
    "}": "Y NEXT",
    ",": "RAM LOAD",
    "0": "EXPECT",
    "1": "CALL ONE CHAR",
    "2": "SET Y",
    "3": "J DRAFT CHANGED",
    "4": "CALL REQUIRE END",
    "5": "JUMP OK",
    "6": "ERR IF SET",
    "7": "CALL DRAW NUMBER",
    "8": "ERR IF CLEAR",
    "9": "NEXT LOAD",
    ".": "RAM STORE",
    "R": "PRIVATE LOAD",
    "W": "PRIVATE STORE",
    "L": "SHARED LOAD",
    "S": "SHARED STORE",
    "!": "SEND",
    "?": "RECV",
    "H": "HALT",
    "U": "LOWERCASE",
    "Y": "SAVE Y",
    "y": "RESTORE Y",
    "i": "SWAP Y",
    "d": "GET Y",
    "b": "DEC AUX BYTE",
    "c": "INC PRIV BYTE",
    "e": "DEC PRIV BYTE",
    "l": "INC T",
    "m": "DEC T",
    "n": "SWITCH",
    "o": "PREFETCH",
    "p": "RAM CLEAR",
    ":": "RAM COMPARE",
    "@": "DISK LOAD",
    "%": "DISK COMPARE",
    "$": "DISK STORE",
    "C": "LOAD T",
    "Q": "LOAD Q",
    "t": "STORE T",
    "q": "STORE Q",
    "w": "SAVE AUX",
    "v": "LOAD AUX",
    "F": "FREE",
    "A": "ALLOCATE",
    "K": "BUSY TEST",
    "P": "SPAWN",
    "X": "EXEC",
    "M": "TEST SIGN",
    "N": "NEGATE",
    "s": "SUB",
    "u": "ADD",
    "*": "MUL",
    "x": "MUL BY 10",
    "/": "DIV BY 10",
    "r": "XOR 30",
    "z": "TEST DIGIT",
    "'": "Y PREV",
    "Z": "SKIP IF ZERO",
    "a": "ALLOCATE BODY",
    "f": "FIND NAME",
    "g": "NEXT FILE",
    "h": "SHUTDOWN",
    "j": "SET LENGTH",
    "k": "BITMAP LENGTH",
    "J": "JUMP",
    "T": "JUMP IF SET",
    "|": "JUMP IF CLEAR",
    "&": "CALL",
    "^": "SEEK",
    "~": "RETURN",
    "\\": "VIDEO",
    "\0": "END",
}


# Short jumps in user code reuse byte values assigned to ROM operations.
JUMPS = {ord(ch): f"JUMP {i:02X}" for i, ch in enumerate("0123456789abcdefghijklmnop")}


class StopAddresses:
    """Keep a PC when HALT, EOF or input exhaustion replaces it with a status.

    A patched instruction can stop anywhere in the shell image. Two base-64
    digits cover every ROM and user PC without a separate lookup per address.
    """

    def __init__(self, cpu: NativeMachine) -> None:
        self.high = cpu.field("debug.stop.hi", range((len(cpu.pc_all) + 63) // 64))
        self.low = cpu.field("debug.stop.lo", range(64))
        self.empty = [cpu.g("debug.stop.high"), cpu.g("debug.stop.low")]
        # Only ss04 allocates these marks. Keep them outside the banks swapped
        # during dispatch, including the one allocated on first spawn.
        tails = (cpu.reg[cpu.aux[-1]][0], cpu.g("allocChild"))
        cpu.multi({p: [p, *self.empty] for p in tails}, tag=TAG)
        fences = cpu.vis(cpu.ram, cpu.reg["col0"])
        digits = []
        for digit, blank, stride in zip((self.high, self.low), self.empty, (64, 1), strict=True):
            by_value = defaultdict(list)
            for i, pc in enumerate(cpu.pc_all):
                by_value[i // stride % 64].append(pc)
            digits.append(
                cpu.table(
                    [
                        cpu.chain([pcs, blank], [(1, cpu.const(blank, digit[n]))])
                        for n, pcs in by_value.items()
                    ],
                    cpu.vis(cpu.pc_all, blank, fences),
                )
            )
        self.save = cpu.table(
            [cpu.apply(cpu.pc_all, digits, ahead=[self.empty[0]])],
            cpu.vis(cpu.pc_all, self.empty[0], fences),
        )
        self.clear = cpu.table(
            [
                cpu.chain(
                    [cpu.inactive, cpu.vals(self.high), cpu.vals(self.low)],
                    [
                        (1, cpu.const(self.high, self.empty[0])),
                        (2, cpu.const(self.low, self.empty[1])),
                    ],
                )
            ],
            cpu.vis(cpu.inactive, self.high, self.low, cpu.reg["col0"]),
        )

    def read(self, cpu: NativeMachine) -> None:
        """Borrow the pending-PC encoding for stopped addresses during decoding."""
        for process, pending in enumerate((cpu.pendingPC, cpu.pendingB)):
            stopped = [cpu.otherpc[cpu.end], cpu.inactive] if process else [cpu.end, cpu.done]
            rules = []
            for n, marker in self.high.items():
                page = cpu.pc_all[64 * n : 64 * (n + 1)]
                decode = cpu.sub({self.low[i]: pending[p] for i, p in enumerate(page)})
                rules.append(cpu.chain([marker, cpu.vals(self.low)], [(1, decode)], back=[stopped]))
            cpu.a.add(rules, cpu.vis(stopped, self.high, self.low, cpu.ram), tag=TAG)

    def release(self, cpu: NativeMachine) -> None:
        # Restore the original machine before status decoding. Only borrowed
        # PC glyphs have a high digit immediately before them.
        pending = cpu.vis(cpu.pendingPC, cpu.pendingB)
        cpu.a.add(
            [cpu.a.rule(pending, cpu.const(pending, self.empty[1]), back=[cpu.vals(self.high)])],
            cpu.vis(pending, self.high, cpu.ram),
            tag=TAG,
        )
        cpu.multi({v: [] for v in cpu.vis(self.empty, self.high, self.low)}, tag=TAG)


def capture(
    video: Framebuffer, mode: str, stops: StopAddresses, digits: dict[str, str]
) -> tuple[dict[str, str], dict[str, tuple[int, int, str]]]:
    """Read both processes before the terminal consumes their PC and status."""
    tty = video.terminal
    positions = {}
    outputs = {}
    stops.read(video.cpu)

    def field(values: Mapping[str, int], row: int, name: str, width: int) -> None:
        places = [video.cpu.g(f"debug.disasm.{name}.{i}") for i in range(width)]
        positions.update({p: tty.cells[row, 6 + i] for i, p in enumerate(places)})
        items = list(values.items())
        # Split large PC maps to keep the MultipleSubst sequence offsets local.
        for start in range(0, len(items), 1500):
            mapping = {
                glyph: [
                    glyph,
                    *[
                        v
                        for p, ch in zip(places, f"{n:0{width}X}", strict=True)
                        for v in (p, digits[ch])
                    ],
                ]
                for glyph, n in items[start : start + 1500]
            }
            video.cpu.a.add(
                [video.cpu.a.rule(mapping, video.cpu.multi(mapping, tag=None), back=[mode])],
                video.cpu.vis(mapping.keys(), mode),
                tag=TAG,
            )

    def variants(p: str, process: int) -> Iterator[str]:
        pending = video.cpu.pendingB if process else video.cpu.pendingPC
        yield video.cpu.otherpc[p] if process else p
        yield pending[p]
        if p in video.wait:
            yield video.park[video.wait[p]] if process else video.wait[p]

    for process, bank in enumerate((video.cpu.reg, video.cpu.parked)):
        row = 1 + process * 6
        rom = {v: n for n, p in video.cpu.rom_pc.items() for v in variants(p, process)}
        dynamic = {v: n for n, p in video.cpu.dyn.items() for v in variants(p, process)}
        field(rom | dynamic, row + 2, f"pc{process}", 4)
        field({v: n for n, v in bank["code"].items()}, row + 1, f"bank{process}", 2)
        # The shell normally dispatches its ROM directly, without fetching IR.
        # Only code in writable banks has a reliable last fetched byte.
        code_back = [
            video.cpu.vals(bank["fuel"])[1:],
            [bank["code"][n] for n in video.cpu.slots],
            mode,
        ]
        last = video.cpu.field(f"debug.disasm.last{process}", video.cpu.IR)
        video.cpu.a.add(
            [
                video.cpu.a.rule(
                    bank["ir"].values(), video.cpu.move(bank["ir"], last), back=code_back
                )
            ],
            video.cpu.vis(*code_back, bank["ir"]),
            tag=TAG,
        )
        outputs.update({tag: (row + 4, n, "LAST") for n, tag in last.items()})

        # Use the same three-byte instruction window as CPU fetch. Non-opcode
        # bytes are decoded only when the instruction actually takes operands.
        window = [
            video.cpu.field(f"debug.disasm.byte{process}.{i}", video.cpu.IR) for i in range(3)
        ]
        opcode, first, second = window
        mapping = {
            p: [p, *[byte[ord(video.cpu.PROG[n + i])] for i, byte in enumerate(window)]]
            for p, n in rom.items()
        }
        pairs = list(mapping.items())
        for start in range(0, len(pairs), 2000):
            chunk = dict(pairs[start : start + 2000])
            video.cpu.a.add(
                [video.cpu.a.rule(chunk, video.cpu.multi(chunk, tag=None), back=[mode])],
                video.cpu.vis(chunk.keys(), mode),
                tag=TAG,
            )
        apply_rom_patches(
            video.cpu,
            process,
            {p: n for p, n in rom.items() if n < video.cpu.origins[video.cpu.BF_BANK]},
            window,
        )
        # Keep the two meanings of the short-jump bytes separate.
        aliases = video.cpu.field(f"debug.disasm.rom{process}", JUMPS)
        video.cpu.sub({opcode[n]: tag for n, tag in aliases.items()}, tag=TAG)
        outputs.update({tag: (row + 3, n, "ROM") for n, tag in aliases.items()})
        read_program(video.cpu, mode, process, dynamic, bank["code"], window)
        outputs.update({tag: (row + 3, n, "OP") for n, tag in opcode.items()})
        # Suppress the unused tail of the window before any marks become bases.
        indexed = [opcode[ord(ch)] for ch in BRANCH]
        compact = [p for p, n in rom.items() if n < len(video.cpu.shell.code)]
        branch = [*indexed, opcode[ord("^")]]
        immediate = [opcode[ord(ch)] for ch in IMM] + [aliases[ord("0")]]
        drop = video.cpu.multi({v: [] for v in video.cpu.vis(first, second)}, tag=None)
        video.cpu.a.add(
            [
                video.cpu.chain([video.cpu.vals(first)], [], back=[branch + immediate]),
                video.cpu.chain(
                    [video.cpu.vals(second)],
                    [(0, drop)],
                    back=[video.cpu.vals(first), indexed, compact],
                ),
                video.cpu.chain([video.cpu.vals(second)], [], back=[video.cpu.vals(first), branch]),
                video.cpu.apply(video.cpu.vals(first), [drop]),
                video.cpu.apply(video.cpu.vals(second), [drop]),
            ],
            video.cpu.vis(*window, aliases, compact),
            tag=TAG,
        )
        for label, operands in (("ARG1", first), ("ARG2", second)):
            for n, tag in operands.items():
                outputs[tag] = (row + 3, n, label)
    stops.release(video.cpu)
    return positions, outputs


def apply_rom_patches(
    cpu: NativeMachine, process: int, rom: Mapping[str, int], window: list[dict[int, str]]
) -> None:
    """Apply bank 0's two writable bytes to the captured instruction in write order."""
    # A shared set of 96 actions transfers the patch byte to whichever
    # opcode or operand matched both digits of its address.
    marks = [cpu.g(f"debug.disasm.patch{process}.{i}") for i in range(3)]
    transfer = {
        n: cpu.sub({mark: lane[n] for mark, lane in zip(marks, window, strict=True)})
        for n in cpu.IR
    }
    for patch in range(2):
        col, row, data = (cpu.reg[f"{key}{patch}"] for key in ("col", "row", "byte"))
        for i, lane in enumerate(window):
            columns, rows = defaultdict(list), defaultdict(list)
            for pc, offset in rom.items():
                address = cpu.BASE + offset + i
                if address < cpu.SIZE:
                    y, x = divmod(address, cpu.STRIDE)
                    columns[x].append(pc)
                    rows[y].append(pc)
            mark = cpu.const(lane, marks[i])
            check_row = cpu.table(
                [
                    cpu.chain([pcs, cpu.vals(lane)], [(1, mark)], ahead=[row[y]])
                    for y, pcs in rows.items()
                ],
                cpu.vis(rom.keys(), lane, row),
            )
            cpu.a.add(
                [cpu.chain([rom.keys()], [], ahead=[col[cpu.STRIDE]])]
                + [cpu.apply(pcs, [check_row], ahead=[col[x]]) for x, pcs in columns.items()],
                cpu.vis(rom.keys(), col),
                tag=TAG,
            )
        cpu.a.add(
            [cpu.a.rule(marks, action, ahead=[data[n]]) for n, action in transfer.items()],
            cpu.vis(marks, data),
            tag=TAG,
        )


def read_program(
    cpu: NativeMachine,
    mode: str,
    process: int,
    dynamic: Mapping[str, int],
    code: Mapping[int, str],
    window: list[dict[int, str]],
) -> None:
    """Follow the selected bank through the shared pool in logical order."""
    pointers = cpu.field(f"debug.disasm.ptr{process}", cpu.dyn)
    cpu.a.add(
        [
            cpu.a.rule(
                dynamic,
                cpu.multi({p: [p, pointers[n]] for p, n in dynamic.items()}, tag=None),
                back=[mode],
            )
        ],
        cpu.vis(dynamic.keys(), mode),
        tag=TAG,
    )
    # EOF supplies zero padding. Write from right to left so inserting a mark
    # cannot shift another target of the same chaining substitution.
    disk_bytes = {v: n for slot in cpu.slots.values() for n, v in slot.items()}
    disk_bytes[cpu.disk_end] = 0
    emit = [
        cpu.multi({v: [v, lane[n]] for v, n in disk_bytes.items()}, tag=None) for lane in window
    ]
    for number, slot in cpu.slots.items():
        visible = cpu.vis(slot, cpu.disk_end)
        # A live PC comes before the code register. Its saved copy follows it.
        rules = []
        for prefix, back in (([code[number]], []), ([], [code[number]])):
            for j, pointer in pointers.items():
                start = 1 + len(prefix) + cpu.BASE + j
                rules.append(
                    cpu.chain(
                        [pointer, *prefix, *[visible] * (cpu.BASE + j + 3)],
                        [(start + i, emit[i]) for i in (2, 1, 0)],
                        back=back,
                    )
                )
        cpu.a.add(rules, cpu.vis(pointers, code, visible), tag=TAG)


def render(
    video: Framebuffer,
    state: tuple[dict[str, str], dict[str, tuple[int, int, str]]],
    text: Callable[..., list[str]],
    statuses: Mapping[tuple[int, str], str],
) -> list[str]:
    """Expand the selected data into positioned cells after display removal."""
    positions, outputs = state
    video.cpu.sub(positions, tag=TAG)
    labels = text(0, 0, "INSTRUCTION DISASSEMBLY", Color.COMMAND)
    values = {}
    for (process, label), tag in statuses.items():
        row = 1 + process * 6
        color = Color.ERROR if label in ("FAULT", "TIMEOUT", "OUTPUT LIMIT") else Color.SEPARATOR
        values[tag] = text(row, 12, label, color)
        if label != "NOT CREATED":
            values[tag] += text(row + 1, 0, "BANK")
            if label in (
                "WAIT INPUT",
                "WAIT RECV",
                "WAIT SEND",
                "WAIT VIDEO",
                "RUNNING",
                "PAUSED",
                "HALT",
            ):
                values[tag] += text(row + 2, 0, "PC")
    for process in range(2):
        labels += text(1 + process * 6, 0, f"PROCESS {'AB'[process]}", Color.COMMAND)
    for tag, (row, n, kind) in outputs.items():
        if kind in ("ARG1", "ARG2"):
            values[tag] = text(row, 25 if kind == "ARG1" else 28, f"{n:02X}", Color.NUMBER)
            continue
        name = NAMES.get(chr(n), "NOP")
        if kind != "ROM":
            name = JUMPS.get(n, name)
        values[tag] = (
            text(row, 0, "LAST" if kind == "LAST" else "OP")
            + text(row, 6, f"{n:02X}", Color.NUMBER)
            + text(row, 9, name, Color.COMMAND)
        )
    video.cpu.multi(values, tag=TAG)
    return labels
