from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from src import ROOT
from src.font.ot import Assembler
from src.llm.compact import POSITION_WEIGHTS, CompactEncoder
from src.llm.gsub.encoder import install_encoder
from tests.support.fonts import GSUBFont, HBBuffer, hb_shape


def input_glyphs(
    assembler: Assembler, markers: tuple[str, ...] = ("start", "end")
) -> dict[str, str]:
    owned = {chr(code): f"ascii.{code}" for code in range(32, 127)}
    for glyph in [*markers, *owned.values()]:
        assembler.glyph(glyph, width=600, internal=False)
    return owned


START, END = "\ue000", "\ue001"
type EncoderFixture = tuple[GSUBFont, CompactEncoder, dict[str, str], tuple[tuple[str, ...], ...]]


@pytest.fixture(scope="module")
def compact_font() -> EncoderFixture:
    model = CompactEncoder.load(ROOT / "assets/llm")
    assembler = Assembler()
    owned = input_glyphs(assembler, ("llmStart", "llmEnd"))
    trit_glyphs = install_encoder(assembler, owned, model)
    font = GSUBFont(assembler, {START: "llmStart", END: "llmEnd", **owned})
    return font, model, owned, trit_glyphs


def test_compact_encoder_isolation(compact_font: EncoderFixture):
    font, model, owned, trit_glyphs = compact_font
    assert len(trit_glyphs) == 6
    assert all(len(row) == 3 for row in trit_glyphs)
    assert len({glyph for row in trit_glyphs for glyph in row}) == 18
    assert len(font.names) <= 1700
    assert len(font.font.face.reference_table("GSUB")) < 800_000

    def check(*texts: str) -> None:
        text = "".join(START + prompt + END for prompt in texts)
        expected = []
        clusters = []
        offset = 0
        for prompt in texts:
            expected.extend(["llmStart", *(owned.get(c, ".notdef") for c in prompt)])
            clusters.extend(range(offset, offset + len(prompt) + 1))
            offset += len(prompt) + 2
            if len(prompt) <= 35 and all(c in owned for c in prompt):
                trits = model.encode(prompt)
                expected.extend(row[int(v) + 1] for row, v in zip(trit_glyphs, trits, strict=True))
                clusters.extend([offset - 2] * 6)
            expected.append("llmEnd")
            clusters.append(offset - 1)
        actual, buf = font.shape_text(text)
        assert actual == expected
        assert [info.cluster for info in buf.glyph_infos] == clusters
        assert sum(p.x_advance for p in buf.glyph_positions) == len(text) * 600

    alphabet = "".join(owned)
    for length in range(36):
        check(alphabet[:length])
    for c in alphabet:
        check(c)
    check("a" * 35, "x" * 36, "")
    check("", "a\u0378b", "two words", "abcdefgh", "~" * 35)
    check(*(["a"] * 26))
    for text in ("outside", START + "abc", "a" + END):
        assert font.shape_text(text)[0] == [
            {START: "llmStart", END: "llmEnd", **owned}[c] for c in text
        ]
    for a, b in (("read file", "dear file"), ("copy a b", "copy b a")):
        check(a, b)
    different = 0
    # Individual pairs can collide. Keep the last query fixed to isolate position weights.
    for start in range(len(alphabet) - 7):
        text = alphabet[start : start + 8]
        reordered = text[:7][::-1] + text[7]
        check(text, reordered)
        different += not np.array_equal(model.encode(text), model.encode(reordered))
    assert different > 0


def test_consuming_encoder_chunks(compact_font: EncoderFixture):
    _, base, _, _ = compact_font
    residual = np.zeros_like(base.residual)
    residual[ord("a") - 32, 0] = 1
    residual[ord("b") - 32, 0] = -1
    model = replace(base, projection=np.zeros_like(base.projection), residual=residual)
    assembler = Assembler()
    owned = input_glyphs(assembler, ("llmStart", "llmEnd"))
    trits = install_encoder(assembler, owned, model, consume=True)
    font = GSUBFont(assembler)
    prompts = ("", "a", "a" * 8 + "x" * 8 + "b", "x" * 16 + "a", "x" * 35)
    source, expected = [], []
    for prompt in prompts:
        source.extend(("llmStart", *(owned[c] for c in prompt), "llmEnd"))
        state = model.encode(prompt)
        expected.extend(
            ("llmStart", *(row[int(v) + 1] for row, v in zip(trits, state, strict=True)), "llmEnd")
        )
    assert [chunk.trits[0] for chunk in model.trace(prompts[2])] == [1, 0, -1]
    assert font.shape(source) == expected


@pytest.mark.parametrize(
    "text", ["~", "copy a b", "read file", "0123456789abcdefghijklmnopqrstuvwxy"]
)
def test_harfbuzz_match_attn_head_chunk(compact_font: EncoderFixture, text: str):
    font, model, _, trit_glyphs = compact_font
    buf = HBBuffer()
    buf.add_str(START + text + END)
    buf.guess_segment_properties()
    patterns, totals, heads, projections, contexts = [], [], [], [], []
    lengths = []

    def observe(message: str) -> bool:
        if not message.startswith("end lookup"):
            return True
        names = [font.names[info.codepoint] for info in buf.glyph_infos]
        lengths.append(len(names))

        def values(family: str) -> list[int]:
            return [int(g.rsplit(".", 1)[1]) for g in names if g.startswith(f"llm.{family}.")]

        pattern = [int(g.split(".")[3]) for g in names if g.startswith("llm.pattern.")]
        if pattern:
            patterns.append(np.reshape(pattern, (14, 4)))
        if (mass := values("total")) and not values("sum"):
            denominator = values("denom")
            totals.append(np.column_stack((np.reshape(mass, (4, 4)), denominator)))
        if len(digits := values("digit")) == 16:
            heads.append(np.reshape(digits, (4, 4)) - 1)
        if (output := values("output")) and not values("projected"):
            projections.append(np.array(output) - 10)
        if len(contexts) < len(projections) and (context := values("context")):
            contexts.append(context)
        return True

    buf.set_message_func(observe)
    hb_shape(font.font, buf)
    assert max(lengths) <= 350
    chunks = zip(model.trace(text), patterns, totals, heads, projections, contexts, strict=True)
    for expected, weights, mass, head, projection, trits in chunks:
        n = len(expected.weights) - 6
        assert not weights[6 : 14 - n].any()
        active = np.concatenate((weights[:6], weights[-n:]))
        np.testing.assert_array_equal(active, expected.weights)
        active[6:] //= POSITION_WEIGHTS[-n:]
        np.testing.assert_array_equal(active, 2 ** (expected.scores + 1))
        np.testing.assert_array_equal(mass[:, 4], expected.denominators)
        np.testing.assert_array_equal(2 * mass[:, :4] - mass[:, 4:], expected.numerators)
        np.testing.assert_array_equal(head, expected.heads)
        np.testing.assert_array_equal(projection, expected.projection)
        np.testing.assert_array_equal(trits, expected.trits)
    names = [font.names[i.codepoint] for i in buf.glyph_infos]
    trits = model.encode(text)
    assert names[-7:-1] == [row[int(v) + 1] for row, v in zip(trit_glyphs, trits, strict=True)]


def test_compact_encoder_mixed_weights(compact_font: EncoderFixture, tmp_path: Path):
    _, model, _, _ = compact_font
    for text in ("x" * 36, "é", "\n"):
        with pytest.raises(ValueError):
            model.encode(text)
    for trits in ([0] * 5, [2] * 6, [0.0] * 6):
        with pytest.raises(ValueError):
            model.step("x", trits)
    with pytest.raises(ValueError, match="binary"):
        replace(model, values=np.zeros_like(model.values))
    with pytest.raises(ValueError, match="scores"):
        replace(model, scores=model.scores[:-1])
    (tmp_path / "encoder.npz").write_bytes((ROOT / "assets/llm/encoder.npz").read_bytes())
    (tmp_path / "model.npz").write_bytes(b"other model")
    with pytest.raises(ValueError, match="do not match"):
        CompactEncoder.load(tmp_path)
