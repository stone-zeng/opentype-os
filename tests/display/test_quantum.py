"""Check the Clifford permutations and both fonts' rendered circuits."""

import numpy as np
import pytest

from src.display.quantum import GATES, transitions
from tests.support.fonts import Machine, color_layers, instance
from tests.support.terminal import screen, shape


def test_all_transitions_against_matrices():
    """Apply independent one- and two-wire matrices to all 29,160 transitions."""
    states, targets = transitions()
    assert len(set(states)) == len(states) == 1080
    assert states[0] == (1, 0, 0, 0, 0, 0, 0, 0)
    assert len(targets) == 27
    vectors = np.asarray(states, dtype=complex)
    assert set(vectors.flat) == {0, 1, -1, 1j, -1j}
    assert np.all(vectors[np.arange(len(states)), (vectors != 0).argmax(axis=1)] == 1)
    matrices = {
        "h": np.array([[1, 1], [1, -1]]) / np.sqrt(2),
        "x": np.array([[0, 1], [1, 0]]),
        "y": np.array([[0, -1j], [1j, 0]]),
        "z": np.diag([1, -1]),
        "s": np.diag([1, 1j]),
        "c": np.eye(4)[[0, 1, 3, 2]],
        "cz": np.diag([1, 1, 1, -1]),
        "swap": np.eye(4)[[0, 2, 1, 3]],
    }
    for gate, indices in targets.items():
        assert sorted(indices) == list(range(1080))
        op = gate.rstrip("012")
        matrix = matrices[op]
        wires = [int(c) for c in gate[len(op) :]]
        # Permute the addressed wires to the trailing tensor dimensions.
        order = [3, *(i for i in range(3) if i not in wires), *wires]
        batch = vectors.T.reshape(2, 2, 2, -1).transpose(order)
        result = (batch.reshape(-1, len(matrix)) @ matrix.T).reshape(batch.shape)
        result = result.transpose(np.argsort(order)).reshape(8, -1).T
        leading = result[np.arange(len(states)), (result != 0).argmax(axis=1)]
        np.testing.assert_allclose(result / leading[:, None], vectors[indices], atol=1e-14)


def circuit(machine: Machine, text: str, features: dict[str, bool] | None = None) -> list[str]:
    run = shape(machine, text, features)
    assert not any(
        name.startswith(("transfer", "qc_source", "qc.token", "qc.selected")) for name, *_ in run
    )
    return [name for name, *_ in run if name.startswith("qc.")]


@pytest.mark.parametrize(
    ("gates", "outcomes"),
    [
        ("h0 c01", {0: "plus", 6: "plus"}),
        ("h0 c01 c12", {0: "plus", 7: "plus"}),
        ("h0 c01 c12 c12 c01 h0", {0: "plus"}),
        ("h0 h1 h2", dict.fromkeys(range(8), "plus")),
        ("h0 z0 h0", {4: "plus"}),
        ("h0 s0 h0", {0: "plus", 4: "negi"}),
        ("h1 y1 s1 z1", {0: "plus", 2: "i"}),
        ("h0 h2 cz20", {0: "plus", 1: "plus", 4: "plus", 5: "minus"}),
        ("x2 c20 swap21", {6: "plus"}),
        ("h2 h2 h2 h2 h2 h2 h2 h2 h2 x0", {4: "plus", 5: "plus"}),
    ],
)
def test_rendered_circuits(machine: Machine, gates: str, outcomes: dict[int, str]):
    text = f"$qc {gates};"
    prompt = f"$ qc {gates}"
    expected_rows = (
        [prompt[:32], "  " + prompt[32:], "> OK", "$"]
        if len(prompt) > 32
        else [prompt, "> OK", "$"]
    )
    assert screen(machine, text)[0] == expected_rows
    ink = circuit(machine, text)
    count = len(outcomes)
    assert ink[:2] == ["qc.panel", f"qc.probability.{count}"]
    assert [g for g in ink if g.startswith("qc.bar.")] == [f"qc.bar.{i}.{count}" for i in outcomes]
    assert [g for g in ink if g.startswith("qc.phase.")] == [
        f"qc.phase.{i}.{p}" for i, p in outcomes.items()
    ]
    expected = gates.replace("cz20", "cz02").replace("swap21", "swap12").split()
    assert [g.removeprefix("qc.gate.") for g in ink if g.startswith("qc.gate.")] == expected + [
        "blank"
    ] * (10 - len(expected))


def test_all_gate_spellings(machine: Machine):
    for gate in GATES:
        assert f"qc.gate.{gate}" in circuit(machine, f"$qc {gate};")
        if gate.startswith(("cz", "swap")):
            reverse = gate[:-2] + gate[-1] + gate[-2]
            assert circuit(machine, f"$qc {reverse};") == circuit(machine, f"$qc {gate};")


@pytest.mark.parametrize(
    "bad",
    [
        "qc",
        "qc ",
        "qch0",
        "qc  h0",
        "qc h0 ",
        "qc h0  x1",
        "qc h0x1",
        "qc H0",
        "qc c00",
        "qc cz11",
        "qc swap22",
        "qc x3",
        "qc h0 t0",
        "qc h01",
        "qc" + " h0" * 11,
        "qc" + " swap01" * 11,
    ],
)
def test_invalid_circuit_is_atomic(machine: Machine, bad: str):
    text = f"$qc x2;{bad};pwd;"
    assert screen(machine, text)[0][-4:] == ["> ERR", "$ pwd", "> /", "$"]
    assert circuit(machine, text) == circuit(machine, "$qc x2;")


def test_stream_and_replay(machine: Machine):
    command = "qc" + " swap01" * 10
    rows = ["$ " + command[:30], "  " + command[30:60], "  " + command[60:]]
    assert screen(machine, "$" + command)[0] == rows
    assert not circuit(machine, "$" + command)
    text = f"${command};pwd;"
    assert screen(machine, text)[0] == [*rows, "> OK", "$ pwd", "> /", "$"]
    assert circuit(machine, text).count("qc.gate.swap01") == 10
    session = "$qc h0;qc h0 c01;qc h0 c01 c12;"
    for i, gates in enumerate(("h0", "h0 c01", "h0 c01 c12"), 1):
        assert circuit(instance(machine, HIST=i), session) == circuit(machine, f"$qc {gates};")
    assert not circuit(instance(machine, HIST=0), session)


def test_screen_and_scratch_lifetime(machine: Machine):
    reference = circuit(machine, "$qc h0;")
    for prefix in (
        "qc x0;",
        "qr Hi;",
        "game radar;",
        "play pixel;",
        "vga;",
        "blit 0 0 16 16 16 16;",
    ):
        text = f"${prefix}qc h0;"
        assert circuit(machine, text) == reference
        assert sum(width for _, _, _, width, _ in shape(machine, text)) == 33200
    for suffix in ("cls;", "bye;", "vga;", "vga 1 1 9;", "qr Hi;", "game bow;", "play vector;"):
        assert not circuit(machine, "$qc h0;" + suffix)
    assert circuit(machine, "$qc h0;qc x1") == reference
    assert circuit(machine, "$qc h0;calc 12 * 34;cc p hex 2;run p;") == reference
    assert not circuit(machine, "$qc h0;", {"ss03": True})
    assert not circuit(machine, "qc h0;")
    for suffix in ("qc h0 c00;", "qc h0"):
        output = shape(machine, "$qr Hi;" + suffix)
        assert [r for r in output if r[0].startswith("qr.")] == [
            r for r in shape(machine, "$qr Hi;") if r[0].startswith("qr.")
        ]


@pytest.mark.parametrize("calt", [True, False])
def test_panel_geometry_and_layers(machine: Machine, calt: bool):
    text = "$qc h0 s0 c01 swap02;"
    run = [r for r in shape(machine, text, {"calt": calt}) if r[0].startswith("qc.")]
    _, left, y, *_ = run[0]
    assert y == (-6100 if calt else 0)
    assert sum(r[3] for r in run) == 12800
    assert [x - left for name, x, *_ in run if name.startswith("qc.gate.")] == [
        1300 + 1100 * i for i in range(10)
    ]
    layers = color_layers(machine[1])
    for name, x, top, _, _ in run:
        if name in ("qc.left", "qc.right"):
            continue
        assert top == y
        assert name in layers and layers[name][0].name == name
        glyph = machine[0]["glyf"][name]
        assert glyph.numberOfContours > 0
        assert 0 <= x - left + glyph.xMin < x - left + glyph.xMax <= 12800
        assert -6050 <= glyph.yMin < glyph.yMax <= 6750
