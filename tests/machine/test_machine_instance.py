"""Regression tests for isolated native machine instances and repeatable builds."""

from io import BytesIO

from src.build import build_font
from src.machine.native import NativeMachine


def _font_bytes(font) -> bytes:
    stream = BytesIO()
    font.font.save(stream)
    return stream.getvalue()


def test_native_machine_instances_are_isolated() -> None:
    first = NativeMachine()
    second = NativeMachine()

    original = dict(second.a.glyphs)
    first.a.glyph("instance_only", text="x", width=123)

    assert "instance_only" not in second.a.glyphs
    assert second.a.glyphs == original
    assert first.a is not second.a


def test_build_font_is_repeatable_without_module_reload() -> None:
    first, _ = build_font()
    second, _ = build_font()

    assert _font_bytes(first) == _font_bytes(second)
