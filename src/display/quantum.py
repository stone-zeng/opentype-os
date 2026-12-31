"""Three-qubit Clifford circuits evaluated by GSUB during scanout."""

from itertools import combinations, permutations
from typing import TYPE_CHECKING

from src.display import quantum_art

if TYPE_CHECKING:
    from src.display.framebuffer import Framebuffer
    from src.machine.native import NativeMachine

COLUMNS = 10
GATES = (
    *(op + q for op in "hxyzs" for q in "012"),
    *("c" + a + b for a, b in permutations("012", 2)),
    *(op + a + b for op in ("cz", "swap") for a, b in combinations("012", 2)),
)
PHASE = {1: "plus", -1: "minus", 1j: "i", -1j: "negi"}
type State = tuple[complex, ...]


def evolve(state: State, gate: str) -> State:
    """Apply one gate to relative amplitudes in |q0 q1 q2> order.

    Omitting the common scale of H and global phase of Y keeps intermediate
    values Gaussian integers. A stabilizer state's nonzero amplitudes all
    have the same magnitude, so normalization gives exactly ±1 or ±i.
    """
    op = gate.rstrip("012")
    bit = 4 >> int(gate[-1])
    basis = range(8)
    if op == "h":
        values = [state[i ^ bit] + (-state[i] if i & bit else state[i]) for i in basis]
    elif op in ("x", "y"):
        values = [state[i ^ bit] * (-1 if op == "y" and i & bit else 1) for i in basis]
    elif op in ("z", "s"):
        phase = -1 if op == "z" else 1j
        values = [v * phase if i & bit else v for i, v in enumerate(state)]
    else:
        control = 4 >> int(gate[-2])
        if op == "c":
            values = [state[i ^ bit] if i & control else state[i] for i in basis]
        elif op == "cz":
            values = [-v if i & control and i & bit else v for i, v in enumerate(state)]
        else:
            assert op == "swap"
            values = [
                state[i ^ control ^ bit] if bool(i & control) != bool(i & bit) else state[i]
                for i in basis
            ]
    first = next(v for v in values if v)
    return tuple(v / first for v in values)


def transitions() -> tuple[list[State], dict[str, list[int]]]:
    """Enumerate the complete three-qubit stabilizer orbit and its transitions."""
    states: list[State] = [(1, 0, 0, 0, 0, 0, 0, 0)]
    indices = {states[0]: 0}
    table: dict[str, list[int]] = {gate: [] for gate in GATES}
    for state in states:
        for gate, targets in table.items():
            result = evolve(state, gate)
            if result not in indices:
                indices[result] = len(states)
                states.append(result)
            targets.append(indices[result])
    return states, table


class QuantumDisplay:
    def __init__(self, cpu: NativeMachine) -> None:
        self.start = cpu.g("qc.start")
        self.slot = cpu.g("qc.slot")
        self.gates = {gate: cpu.g("qc.token." + gate) for gate in GATES}
        self.selected = {token: cpu.g("qc.selected." + gate) for gate, token in self.gates.items()}
        self.end = cpu.g("qc.end")
        self.storage = [self.start, self.slot, *self.gates.values(), self.end]

    def capture(self, video: Framebuffer) -> list[int]:
        """Stage ten columns between the current screen and its old payload."""
        cpu, pc = video.cpu, video.cpu.pc_all
        stop = cpu.g("qc.stop")
        stage = cpu.multi({v: [v, *([self.slot] * COLUMNS), stop] for v in video.screen}, tag=None)
        begin = cpu.action([cpu.chain([pc, video.screen], [(1, stage)])], [video.screen])
        consume = cpu.move(cpu.inp, cpu.used)
        rules = []
        for gate, token in self.gates.items():
            names = [gate]
            if gate.startswith(("cz", "swap")):
                names.append(gate[:-2] + gate[-1] + gate[-2])
            for name in names:
                word = [cpu.inp[ord(c)] for c in " " + name]
                rules.append(
                    cpu.chain(
                        [pc, *word],
                        [(1, cpu.const(word[0], self.selected[token]))]
                        + [(i, consume) for i in range(2, len(word) + 1)],
                    )
                )
        take = cpu.action(rules, [cpu.inp])
        # Tag the leading space with the gate. A second filter hides the
        # rest of the FIFO so the tag can reach the first free column.
        store = cpu.action(
            [
                cpu.chain(
                    [pc, tag, self.slot],
                    [(1, cpu.const(tag, cpu.used[32])), (2, cpu.const(self.slot, token))],
                )
                for token, tag in self.selected.items()
            ],
            [self.selected, self.slot],
        )
        tokens = list(self.gates.values())
        cells = [self.slot, *tokens]
        # Require an immediate terminator but leave it for the shell. Only
        # a nonempty circuit may insert RESET in front of the old payload.
        check = cpu.action(
            [
                cpu.chain([pc, cpu.vals(cpu.F)], [(1, cpu.put("f", 1))], ahead=[cpu.inp[0]]),
                cpu.chain([pc, cpu.vals(cpu.F)], [(1, cpu.put("f", 0))]),
            ],
            [cpu.F, cpu.inp],
        )
        publish = cpu.multi({stop: [self.end, video.reset]}, tag=None)
        commit = cpu.action(
            [
                cpu.chain(
                    [pc, cpu.F[1], video.screen, tokens, *([cells] * (COLUMNS - 1)), stop],
                    [(2, cpu.const(video.screen, self.start)), (COLUMNS + 3, publish)],
                ),
                cpu.chain([pc, cpu.vals(cpu.F)], [(1, cpu.put("f", 0))]),
            ],
            [cpu.F, video.screen, cells, stop],
        )
        drop = cpu.multi({glyph: [] for glyph in [*cells, stop]}, tag=None)
        rollback = cpu.action(
            [
                cpu.chain(
                    [pc, cpu.F[0], *([cells] * COLUMNS), stop],
                    [(i, drop) for i in reversed(range(2, COLUMNS + 3))],
                )
            ],
            [cpu.F, cells, stop],
        )
        return [begin, *([take, store] * COLUMNS), check, commit, rollback]

    def scanout(self, video: Framebuffer) -> None:
        cpu = video.cpu
        quantum_art.install(video, GATES)
        states, table = transitions()
        # Arithmetic, compilation and blits have retired. QR uses lanes 0–1.
        ids = cpu.vis(*video.transfer[11:])[: len(states)]
        assert len(ids) == len(states) == 1080
        cpu.multi({self.start: [video.margin, "qc.panel", ids[0]]})

        # Hide each visited column so the next pass sees the same state
        # register followed by the next gate. No payload outlives scanout.
        paint = cpu.sub(self.selected)
        rules = []
        for gate, targets in table.items():
            update = cpu.sub({ids[i]: ids[target] for i, target in enumerate(targets)})
            rules.append(cpu.chain([ids, self.gates[gate]], [(0, update), (1, paint)]))
        step = cpu.a.add(rules, cpu.vis(ids, self.gates.values()))
        for _ in range(COLUMNS - 1):
            cpu.a.replay(step)

        left = cpu.g("qc.left", width=1300, internal=False)
        right = cpu.g("qc.right", width=500, internal=False)
        ink = {self.slot: ["qc.gate.blank"], self.end: [right, video.tail]}
        for gate, token in self.gates.items():
            ink[self.selected[token]] = ["qc.gate." + gate]
        for glyph, state in zip(ids, states, strict=True):
            denominator = sum(bool(v) for v in state)
            marks = [f"qc.probability.{denominator}"]
            for i, value in enumerate(state):
                if value:
                    marks.extend((f"qc.bar.{i}.{denominator}", f"qc.phase.{i}.{PHASE[value]}"))
            ink[glyph] = [*marks, left]
        cpu.multi(ink)
