"""Exercise clearing, shutdown and exit in the compiled fonts."""

import pytest

from tests.support import framebuffer as fb
from tests.support.fonts import Machine
from tests.support.terminal import A, terminal


def test_cls_leaves_a_live_prompt(machine: Machine):
    tt, _, mono, color = machine
    program = "$echo hello;cls;cls;"
    result = fb.shape(mono, program)
    assert result == fb.shape(color, program)
    visible = [tt.getGlyphName(gid) for gid, _, advance, *_ in result if advance]
    assert visible[0] == "prompt"
    assert visible[-1] == "divider"
    assert len(visible) == len(program) + 1


def test_cls_keeps_dir_files(machine: Machine):
    program = "$mkdir d;cd d;write f hello;  cls  ;pwd;cat f;"
    assert terminal(machine, program) == "/d | hello"


def test_cls_requires_a_complete_command(machine: Machine):
    program = "$echo cls;clss;cls now;echo ok;cls"
    assert terminal(machine, program) == "cls | ERR | ERR | ok"


def test_cls_reclaims_all_terminal_cells(machine: Machine):
    # Each line occupies 31 text cells and one separator, filling all 224 cells.
    text = "x" * 31
    program = "$" + "echo old;" * 10 + "cls;" + f"echo {text};" * 7
    assert terminal(machine, program) == " | ".join([text] * 7)


def test_cls_removes_glyphs_keeps_draft(machine: Machine):
    program = f"$glyph A {A};type AA;edit A;set 8 8;cls;type A;dump;"
    assert terminal(machine, program) == f"[{A}] | 183C66667E666601"


def test_cls_removes_program_output(machine: Machine):
    program = "$write p -OH;run p;vga;vga 2 4 255;cls;echo done;"
    assert fb.run(machine, program) == ("done", {}, [])


def test_drawing_after_empty_vram(machine: Machine):
    program = "$fill 0 0 255 255 3;cls;vga 0 0;vga 2 4 255;"
    text, pixels, _ = fb.run(machine, program)
    assert text == "0 | OK"
    assert {point: value for point, value in pixels.items() if value} == {(2, 4): 255}


def test_cls_keeps_a_waiting_child_alive(machine: Machine):
    program = "$write p ?OH;run p;cls;write q -!H;exec q;"
    assert fb.run(machine, program)[0] == "OK | FFFFFFFF"


def test_cls_clears_prior_process_errors(machine: Machine):
    # A failed child and a failed parent leave diagnostics in different PCs.
    for start in [r"$write p ^80\PH;run p;echo hello;", "$run sh;vga 300 1 1;"]:
        assert "[RANGE]" in fb.run(machine, start)[0]
        assert fb.run(machine, start + "cls;echo hi;")[0] == "hi"


@pytest.mark.parametrize(
    "program",
    [
        "$bye;",
        "$echo hello;  bye  ;echo ignored;",
        "$glyph A 183C66667E666600;type A;vga 2 4 255;bye;vga;",
        "$write p ?OH;run p;bye;echo ignored;",  # A child is waiting for IPC.
        "$run sh;echo parent;exit;bye;echo ignored;",  # The child shell shuts down.
        "$run sh;vga 300 1 1;bye;",  # Clear the first shell's range error.
        "$write p -OH;run p;bye;",  # Hex output from a finished program.
    ],
)
def test_shutdown_leaves_only_the_input(machine: Machine, program: str):
    tt, _, mono, color = machine
    result = fb.shape(mono, program)
    assert result == fb.shape(color, program)
    visible = []
    for gid, _, advance, *_ in result:
        name = tt.getGlyphName(gid)
        if not advance:
            # Both pixels and parts of inline glyphs can have zero advance.
            assert tt["glyf"][name].numberOfContours == 0
            continue
        assert advance == 600
        visible.append(name)
    assert len(visible) == len(program)
    assert visible[0] == "prompt"
    assert "divider" not in visible
    assert visible.count("input_separator") == program.count(";")


def test_shutdown_needs_full_cmd(machine: Machine):
    program = "$echo bye;byes;bye now;echo ok;bye"
    assert fb.run(machine, program)[0] == "bye | ERR | ERR | ok"


def test_exit_keeps_never_reaches_bye(machine: Machine):
    assert fb.run(machine, "$echo before;exit;bye;echo after;")[0] == "before"
