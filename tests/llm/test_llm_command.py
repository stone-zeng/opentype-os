"""Exercise shell command highlighting and isolation."""

from tests.support.terminal import INK, screen, shape


def test_prompt_boundaries_and_highlighting(machine):
    run = shape(machine, "$  llm   hello;")
    for role, text in [("command_", "llm"), ("text_", "  hello")]:
        prefix = INK + role
        assert [g for g, *_ in run if g.startswith(prefix)] == [prefix + str(ord(c)) for c in text]
    assert screen(machine, "$llm hello")[0] == ["$ llm hello"]


def test_non_command_and_user_program_isolation(machine):
    assert screen(machine, "$echo llm hello;")[0] == ["$ echo llm hello", "> llm hello", "$"]
    assert screen(machine, "llm hello;")[0] == []
    run = shape(machine, r"$write p \MH;run p;")
    assert [g for g, *_ in run if g.startswith(INK + "dout")] == [
        INK + "dout79.success",
        INK + "dout75.success",
    ]
