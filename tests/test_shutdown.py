"""Verify shutdown and ordinary shell exit in both compiled fonts."""

import pytest
import test_framebuffer as fb

machine = fb.machine


@pytest.mark.parametrize(
    "program",
    [
        "~bye;",
        "~echo hello;  bye  ;echo ignored;",
        "~glyph A 183C66667E666600;type A;vga 2 4 255;bye;vga;",
        "~write p ?OH;run p;bye;echo ignored;",  # A child is waiting for IPC.
        "~run sh;echo parent;exit;bye;echo ignored;",  # The child shell shuts down.
        "~run sh;vga 300 1 1;bye;",  # Clear the first shell's range error.
        "~write p -OH;run p;bye;",  # Hex output from a finished program.
    ],
)
def test_shutdown_leaves_only_the_input(machine, program):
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


def test_shutdown_requires_a_complete_command(machine):
    program = "~echo bye;byes;bye now;echo ok;bye"
    assert fb.run(machine, program)[0] == "bye | ERR | ERR | ok"


def test_exit_preserves_output_and_never_reaches_bye(machine):
    assert fb.run(machine, "~echo before;exit;bye;echo after;")[0] == "before"
