"""Exercise the Brainfuck guest through the compiled terminal fonts."""

import pytest

from tests.support.terminal import debug_rows, screen, terminal


def test_sample(machine):
    program = "$write p ++++++++[>++++++++<-]>+.;bf p;"
    assert screen(machine, program)[0][-3:] == ["$ bf p", "> A", "$"]
    assert terminal(machine, program) == "OK | A"
    assert debug_rows(machine, program, "ss02")[4].startswith("18  00 41 00 ")


def test_user_bytecode_can_exec_the_interpreter_directly(machine):
    # Select bank 32 ("P"), pass source bank 1 ("1") in ACC, then EXEC.
    program = '$write p ++++++++[>++++++++<-]>+.;write x "PB"1X;exec x;pwd;'
    assert terminal(machine, program) == "OK | OK | A | /"


@pytest.mark.parametrize(
    ("source", "input_text", "expected"),
    [
        # Both loop directions, pointer movement, and nested loops. The
        # conditional read consumes the input only if the computed cell is wrong.
        ("++[>++[>+<-]<-]>>----[,],.", "A", "A"),
        ("[[+]+],.", "B", "B"),
        ("-+[,],.", "C", "C"),  # 0 - 1 + 1 wraps back to zero
        ("+ - words , .", "D", "D"),  # non-instructions are comments
        (",.,.", "$~", "$~"),
        (",.,[.-]", "E", "E"),  # EOF supplies zero
        (",.>++++++++++.<,.", "Hi", "H | i"),  # LF starts another terminal row
        ("x" * 29 + ",.", "F", "F"),  # last two bytes of a full file
    ],
)
def test_interpreter(machine, source, input_text, expected):
    assert terminal(machine, f"$write p {source};bf p {input_text};") == f"OK | {expected}"


def test_fresh_tape_and_program_is_unchanged(machine):
    program = "$write p +,.;bf p A;cat p;write p [,],.;bf p B;"
    assert terminal(machine, program) == "OK | A | +,. | OK | B"


def test_program_across_fragmented_storage(machine):
    program = "$write a 12;write b 34;rm a;write p ,.,.;bf p Hi;cat p;"
    assert terminal(machine, program) == "OK | OK | OK | OK | Hi | ,.,."


def test_input_must_fit_before_tape(machine):
    program = "$write p ,.;bf p A" + "x" * 17
    assert terminal(machine, program + ";") == "OK | A"
    assert terminal(machine, program + "x;") == "OK | ERR"


def test_tape_wrap_and_bounds(machine):
    assert debug_rows(machine, "$write p -;bf p;", "ss02")[4].startswith("18  FF 00 ")
    assert terminal(machine, "$write p " + ">" * 15 + ",.;bf p Z;") == "OK | Z"
    for source in ("<", ">" * 16):
        assert terminal(machine, f"$write p {source};bf p;pwd;") == "OK | ERR | /"


@pytest.mark.parametrize("source", ["+[]", "+[>+<]"])
def test_loop_limit_returns_to_the_shell(machine, source):
    assert terminal(machine, f"$write p {source};bf p;echo alive;") == "OK | LIMIT | alive"


@pytest.mark.parametrize("source", ["[", "]", "][", "[[]", "[]]"])
def test_unmatched_brackets(machine, source):
    assert terminal(machine, f"$write p {source};bf p;") == "OK | ERR"


@pytest.mark.parametrize("command", ["bf", "bf   "])
def test_invalid_arguments(machine, command):
    assert terminal(machine, f"${command};") == "ERR"


def test_missing_file(machine):
    assert terminal(machine, "$bf missing;") == "NOT FOUND"


def test_directory_and_shell_continuation(machine):
    program = "$mkdir d;cd d;write p ,.;bf p Q;pwd;echo done;"
    assert terminal(machine, program) == "OK | OK | OK | Q | /d | done"


def test_builtin_is_read_only_and_other_commands_work(machine):
    program = "$rm bf;write bf test;calc 2 + 3;echo ok;"
    assert terminal(machine, program) == "BUSY | BUSY | 5 | ok"


def test_resident_file_is_executable_and_requires_a_source(machine):
    assert terminal(machine, "$run bf;echo alive;") == "ERR | alive"
    assert terminal(machine, "$exec bf;echo ignored;") == "ERR"
    assert terminal(machine, "$bf sh;bf bf;mkdir d;bf d;") == "ERR | ERR | OK | ERR"
