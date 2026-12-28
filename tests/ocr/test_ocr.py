"""Check GSUB digit scoring independently and through both complete fonts."""

import hashlib
import json

import numpy as np
import pytest
from fontTools.ttLib import TTFont

from src.font.color import Color
from src.font.ot import Assembler
from src.ocr.gsub import install
from src.ocr.model import ASSETS, DigitModel, nibbles
from src.ocr.train import BITMAPS
from tests.support.bitmap import encoded, variable
from tests.support.fonts import GSUBFont, Machine, color_layers, instance
from tests.support.terminal import INK, PITCH, screen, shape, terminal

MODEL = DigitModel.load()
ZERO, ONE, TWO, THREE, FOUR, FIVE, SIX, SEVEN, EIGHT, NINE = BITMAPS[0]


def packed(text: str) -> np.ndarray:
    return np.array([int(c, 16) for c in text])


def rows(first: str, second: str) -> list[str]:
    bits = [f"{int(value, 16):064b}" for value in (first, second)]
    cells = "".join(".123"[int(x) + 2 * int(y)] for x, y in zip(*bits, strict=True))
    return [cells[i : i + 8] for i in range(0, 64, 8)]


def standalone(model: DigitModel) -> GSUBFont:
    a = Assembler()

    def field(name: str, keys: range) -> dict[int, str]:
        return {n: a.glyph(f"{name}.{n}") for n in keys}

    shown = field("print", range(32, 127))
    numbers = field("number", range(48, 58))
    lanes = [field(f"lane{i}", range(256)) for i in range(16)]
    a.glyph("break")
    install(a, model, lanes, a.glyph("request"), shown, numbers)
    return GSUBFont(a)


def record(payload: str) -> list[str]:
    return ["request", *(f"print.{ord(c)}" for c in payload), "break"]


def result(digit: int) -> list[str]:
    return [f"number.{48 + digit}", "break"]


def test_frozen_digits():
    report = json.loads((ASSETS / "manifest.json").read_text())
    assert (
        hashlib.sha256((ASSETS / "weights.npz").read_bytes()).hexdigest()
        == report["sha256"]["weights.npz"]
    )
    assert report["test_correct"] / report["test_total"] >= 0.9
    for style in BITMAPS:
        for digit, text in enumerate(style):
            pixels = np.unpackbits(np.frombuffer(bytes.fromhex(text), np.uint8)).reshape(8, 8)
            assert np.array_equal(nibbles(pixels), packed(text))
            assert MODEL.predict(packed(text)) == digit


def test_planes_levels_and_adjacent_records():
    font = standalone(MODEL)
    rng = np.random.default_rng(232)
    for level in range(17):
        for _ in range(8):
            first, second = (rng.bytes(8).hex() for _ in range(2))
            grid = rows(first, second)
            color = encoded((0xFA, 0x33, 0), grid)
            masters = "!V" + "0123456789ABCDEFG"[level] + color[3:]
            x, y = packed(first), packed(second)
            plain = record(first)[1:]
            assert font.shape(record(first) + record(color) + plain + record(masters)) == [
                *result(MODEL.predict(x)),
                *result(MODEL.predict(x, y)),
                *plain,
                *result(MODEL.predict(x, y, level)),
            ]


def test_all_scores_equal():
    model = DigitModel(np.zeros((16, 16, 10), np.int8), np.zeros(10, np.int8))
    assert standalone(model).shape(record(NINE)) == result(0)


def test_extremes_and_ties():
    # Reach -80 and +80 exactly. Classes 1 and 9 tie for the maximum on
    # all-one input. At the halfway point 0, 1 and 9 have the same score.
    w = np.zeros((16, 16, 10), np.int8)
    w[:, 0, :] = -4
    w[:, 15, [1, 9]] = 4
    bias = np.full(10, -16, np.int8)
    bias[[1, 9]] = 16
    bias[0] = 16
    w[:, 0, 0] = 0
    model = DigitModel(w, bias)
    font = standalone(model)
    first, second = "0" * 16, "F" * 16
    masters = variable(*rows(first, second))
    x, y = packed(first), packed(second)
    assert min(model.scores(x)) == -80 and max(model.scores(y)) == 80
    for level in range(17):
        payload = masters[:2] + "0123456789ABCDEFG"[level] + masters[3:]
        winner = model.predict(x, y, level)
        assert winner == (level > 8)
        assert font.shape(record(payload) + record(second) + record(first)) == [
            *result(winner),
            *result(1),
            *result(0),
        ]


@pytest.mark.parametrize(("digit", "payload"), list(enumerate(BITMAPS[0])))
def test_saved_numerals(machine: Machine, digit: int, payload: str):
    assert terminal(machine, f"$glyph A {payload.lower()};ocr A;") == f"OK | {digit}"


def test_editor_and_files(machine: Machine):
    edits = "".join(
        f"row {i} {row.replace('1', '#')};" for i, row in enumerate(rows(ZERO, "0" * 16), 1)
    )
    program = f"$new A;{edits}ocr;save;row 4 .#....#.;set 4 4;set 5 4;ocr;ocr A;"
    changed = ZERO[:6] + "5A" + ZERO[8:]
    assert (
        terminal(machine, program)
        == "OK | " * 9 + "0 | " + "OK | " * 4 + f"{MODEL.predict(packed(changed))} | 0"
    )
    program = f"$glyph A {THREE};edit A;flip x;shift 1 0;ocr;dump;ocr A;dump A;"
    moved = "".join(f"{int(f'{byte:08b}'[::-1], 2) >> 1:02X}" for byte in bytes.fromhex(THREE))
    assert (
        terminal(machine, program)
        == "OK | " * 4 + f"{MODEL.predict(packed(moved))} | {moved} | 3 | {THREE}"
    )
    assert (
        terminal(machine, f"$glyph A {FOUR};mkdir d;cd d;ocr A;glyph A {FIVE};ocr A;")
        == "OK | OK | OK | NOT FOUND | OK | 5"
    )


def test_color_draft_and_file(machine: Machine):
    x, y = packed(EIGHT) & 5, packed(EIGHT) & 10
    grid = rows(*("".join(f"{i:X}" for i in plane) for plane in (x, y)))
    color = encoded((0, 255, 81), grid)
    assert MODEL.predict(x, y) == 8
    assert (
        terminal(machine, f"$write X {color};ocr X;edit X;ocr;dump;")
        == f"OK | 8 | OK | 8 | {color}"
    )


def test_session_axis_snapshots(machine: Machine):
    payload = variable(*rows(ZERO, ONE))
    setup = f"$write X {payload};edit X;axis wght 0 16 0;"
    levels = (0, 4, 8, 12, 16)
    program = setup + "".join(f"axis wght {i};ocr{' X' if i % 8 else ''};" for i in levels)
    expected = [str(MODEL.predict(packed(ZERO), packed(ONE), i)) for i in levels]
    assert terminal(machine, program) == "OK | " * 3 + " | ".join(f"OK | {d}" for d in expected)
    assert (
        terminal(machine, setup + "ocr;axis wght 16;ocr X;dump X;axis wght;ocr X;")
        == "OK | " * 3 + f"0 | OK | 1 | {payload} | OK | 0"
    )


def test_all_levels_in_both_fonts(machine: Machine):
    rng = np.random.default_rng(414)
    for level in range(17):
        first, second = (rng.bytes(8).hex() for _ in range(2))
        grid = rows(first, second)
        color = encoded((0, 255, 76), grid)
        masters = variable(*grid)
        setup = f"$write C {color};write M {masters};axis wght 0 16 {level};"
        x, y = packed(first), packed(second)
        assert terminal(machine, setup + "ocr C;ocr M;") == (
            f"OK | OK | OK | {MODEL.predict(x, y)} | {MODEL.predict(x, y, level)}"
        )


def test_errors_and_ord_isolation(machine: Machine):
    assert terminal(machine, "$ocr;ocr Z;write f hi;ocr f;") == "ERR | NOT FOUND | OK | ERR"
    assert terminal(machine, "$ocr AA;ocr /;ocr A B;ocrX;oc;") == " | ".join(["ERR"] * 5)
    assert terminal(machine, r"$write p \OH;run p;") == "OK | U+0000"
    assert terminal(machine, "$ord A;") == "U+0041"
    assert (
        terminal(machine, f"$echo {ZERO};write f !V00000{'A' * 21}Q;ocr f;") == f"{ZERO} | OK | ERR"
    )


def test_highlight_and_layout(machine: Machine, fonts: tuple[TTFont, TTFont]):
    program = f"$glyph A {NINE};ocr A;"
    assert screen(machine, program)[0][-3:] == ["$ ocr A", "> 9", "$"]
    layers = color_layers(fonts[1])
    for prefix, feature in ((INK, True), ("", False)):
        run = shape(machine, program, {"calt": feature})
        names = [g for g, *_ in run]
        command = [prefix + f"command_{ord(c)}" for c in "ocr"]
        assert [g for g in names if g.startswith(prefix + "command_")][-3:] == command
        assert prefix + "filename_65" in names
        number = prefix + "dout57.number"
        assert [(g, dx) for g, _, _, dx, _ in run if g.endswith(".number")] == [
            (number, 0 if feature else PITCH)
        ]
        assert layers[number][0].colorID == Color.NUMBER
        assert not any(g.startswith(("ocrRequest", "transfer")) for g in names)


def test_history_debugger_and_clear(machine: Machine):
    first = f"$glyph A {TWO};ocr A;"
    program = first + "write p +H;run p;ocr A;"

    def digits(m: Machine, text: str, features: dict[str, bool] | None = None) -> list[str]:
        return [g for g, *_ in shape(m, text, features) if g.endswith(".number")]

    reply = [INK + "dout50.number"]
    assert digits(machine, program) == reply * 2
    assert digits(instance(machine, HIST=1), program) == []
    assert digits(instance(machine, HIST=2), program) == reply
    assert digits(instance(machine, STEP=0), program) == reply
    for i in range(1, 6):
        assert not digits(machine, program, {f"ss0{i}": True})
    assert not digits(machine, program + "bye;")
    assert screen(machine, first + "cls;pwd;")[0] == ["$ pwd", "> /", "$"]
    assert terminal(machine, first + "llm hi;ocr A;") == "OK | 2 | Hello! | 2"


def test_repeated_requests(machine: Machine):
    setup = f"$glyph A {EIGHT};"
    assert terminal(machine, setup + "ocr A;" * 12) == "OK" + " | 8" * 12
    assert (
        terminal(machine, "$new A;" + "ocr;" * 12)
        == "OK" + f" | {MODEL.predict(packed('0' * 16))}" * 12
    )
    setup = f"$write A {variable(*rows(ZERO, ONE))};axis wght 0 16 8;"
    assert terminal(machine, setup + "ocr A;" * 8) == "OK | OK" + " | 8" * 8


def test_last_output_cell(machine: Machine):
    # Leave one cell for the number, with no room for a newline.
    prefix = f"$glyph A {EIGHT};" + ("echo " + "x" * 34 + ";") * 6 + "echo xxxxxxxxx;"
    names = [g for g, *_ in shape(machine, prefix + "ocr A;", {"calt": False})]
    assert "full" in names
    assert [g for g in names if g.startswith("dout")][-1] == "dout56.number"
    assert not any(g.startswith(("ocrRequest", "transfer")) for g in names)


def test_blit_ocr_and_qr_scratch(machine: Machine):
    program = f"$glyph A {SIX};vga 1 1 45;blit 1 1 2 2 1 1;ocr A;qr Hi;"
    names = [g for g, *_ in shape(machine, program)]
    reference = [g for g, *_ in shape(machine, "$qr Hi;") if g.startswith("qr.")]
    assert reference and [g for g in names if g.startswith("qr.")] == reference
    assert INK + "dout54.number" in names
    assert not any(g.startswith(("ocrRequest", "transfer")) for g in names)
