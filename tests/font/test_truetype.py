"""Check the assembler against FreeType's native instruction interpreter."""

from io import BytesIO

import pytest
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables.ttProgram import Program

from src.font import outlines
from src.font.ot import Assembler
from src.font.truetype.assembler import FontProgram
from tests.support.fonts import GSUBFont


def test_calls_storage_arithmetic_and_control_flow():
    ft = pytest.importorskip("freetype", reason="optional native interpreter check")
    a = Assembler()
    for name in ("left", "middle", "right"):
        a.glyph(name, internal=False)
    tt = TTFont(BytesIO(GSUBFont(a).font.face.blob.data))
    program = FontProgram()
    program.reserve("padding", 65534)
    address = program.reserve("result")
    with program.function("calculate", inputs=1, outputs=1) as calc:
        calc.push(64).op("ADD").push(128).op("MUL").push(256).op("DIV")
        calc.store(address).load(address).push(64).op("LT", "IF").push(19)
        calc.op("ELSE").load(address).push(1).op("SUB", "EIF")
    with program.function("move", inputs=1) as move:
        move.op("SVTCA").call("calculate").op("DUP").push(96).op("LT").jump_if("draw")
        move.push(2).op("ADD").label("draw").push(0).op("SWAP", "SCFS")
    program.install(tt)
    assert tt["maxp"].maxStorage == 65535
    assert tt["maxp"].maxStackElements == 3
    assert tt["maxp"].maxFunctionDefs == 2
    assert move.operations > calc.operations
    for name, value in zip(("left", "middle", "right"), (0, 64, 192), strict=True):
        glyph = outlines.bitmap(0, 15)
        glyph.program = Program()
        glyph.program.fromBytecode(bytes((0xB1, value, move.index, 0x2B)))
        tt["glyf"][name] = glyph
    tt["maxp"].maxSizeOfInstructions = 4
    data = BytesIO()
    tt.save(data)
    face = ft.Face.from_bytes(data.getvalue())
    face.set_pixel_sizes(0, 10)
    for gid, expected in enumerate((19, 63, 129), 1):
        face.load_glyph(gid, ft.FT_LOAD_NO_AUTOHINT | ft.FT_LOAD_PEDANTIC)
        assert face.glyph.outline.points[0][1] == expected


def test_batch_pushes_and_callee_stack_accounting():
    program = FontProgram()
    with program.function("constants", outputs=266) as fn:
        fn.push(0, 255).push(-32768, 32767).push(*range(256)).push(*range(-6, 0))
    assert fn.code[:10] == bytes.fromhex("b1 00 ff b9 80 00 7f ff 40 ff")
    with program.function("caller", outputs=267) as caller:
        caller.push(42).call("constants")
    assert caller.peak == 267
    assert caller.operations == fn.operations + 4  # Two pushes, CALL and ENDF.


def test_reject_invalid_programs():
    program = FontProgram()
    program.reserve("data", 2)
    for name, count in (("data", 1), ("empty", 0), ("huge", 65534)):
        with pytest.raises(ValueError):
            program.reserve(name, count)
    assert program.size == 2
    for body in (
        lambda f: f.op("POP"),
        lambda f: f.load(2),
        lambda f: f.push(65535),
        lambda f: f.push(-32769),
        lambda f: f.push(1).op("IF"),
        lambda f: f.push(1).op("IF").push(1).op("ELSE", "EIF"),
        lambda f: f.op("EIF"),
        lambda f: f.push(1).jump_if("missing"),
        lambda f: f.push(1).jump_if("target").push(1).label("target"),
        lambda f: f.label("loop").push(1).jump_if("loop"),
        lambda f: f.push(1),
    ):
        with pytest.raises(ValueError), program.function("invalid") as fn:
            body(fn)
    with (
        pytest.raises(ValueError, match="stack exceeds"),
        program.function("huge", inputs=65535) as fn,
    ):
        fn.push(0)
    assert not program.functions
