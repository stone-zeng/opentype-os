"""Clear the terminal and framebuffer without restarting the shell."""

import test_framebuffer as fb
from test_type import A, terminal

machine = fb.machine


def test_cls_leaves_a_live_prompt(machine):
    tt, _, mono, color = machine
    program = "~echo hello;cls;cls;"
    result = fb.shape(mono, program)
    assert result == fb.shape(color, program)
    visible = [tt.getGlyphName(gid) for gid, _, advance, *_ in result if advance]
    assert visible[0] == "prompt"
    assert visible[-1] == "divider"
    assert len(visible) == len(program) + 1


def test_cls_preserves_directory_and_files(machine):
    program = "~mkdir d;cd d;write f hello;  cls  ;pwd;cat f;"
    assert terminal(machine, program) == "/d | hello"


def test_cls_requires_a_complete_command(machine):
    program = "~echo cls;clss;cls now;echo ok;cls"
    assert terminal(machine, program) == "cls | ERR | ERR | ok"


def test_cls_reclaims_all_terminal_cells(machine):
    # Each line occupies 31 text cells and one separator, filling all 192 cells.
    text = "x" * 31
    program = "~" + "echo old;" * 10 + "cls;" + f"echo {text};" * 6
    assert terminal(machine, program) == " | ".join([text] * 6)


def test_cls_removes_inline_glyphs_and_preserves_the_draft(machine):
    program = f"~glyph A {A};type AA;edit A;set 8 8;cls;type A;dump;"
    assert terminal(machine, program) == f"[{A}] | 183C66667E666601"


def test_cls_removes_graphics_and_program_output(machine):
    program = "~write p -OH;run p;vga;vga 2 4 255;cls;echo done;"
    assert fb.run(machine, program) == ("done", {}, [])


def test_drawing_after_cls_starts_with_empty_vram(machine):
    program = "~fill 0 0 255 255 3;cls;vga 0 0;vga 2 4 255;"
    text, pixels, _ = fb.run(machine, program)
    assert text == "0 | OK"
    assert {point: value for point, value in pixels.items() if value} == {(2, 4): 255}


def test_cls_keeps_a_waiting_child_alive(machine):
    program = "~write p ?OH;run p;cls;write q -!H;exec q;"
    assert fb.run(machine, program)[0] == "OK | FFFFFFFF"


def test_cls_clears_prior_process_errors(machine):
    # A failed child and a failed parent leave diagnostics in different PCs.
    for start in [r"~write p ^80\PH;run p;echo hello;", "~run sh;vga 300 1 1;"]:
        assert "[RANGE]" in fb.run(machine, start)[0]
        assert fb.run(machine, start + "cls;echo hi;")[0] == "hi"
