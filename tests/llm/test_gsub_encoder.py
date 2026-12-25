from dataclasses import replace
from io import BytesIO

import numpy as np
import pytest
import uharfbuzz as hb
from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.tables.ttProgram import Program

from src import ROOT
from src.font import outlines
from src.font.ot import Assembler
from src.llm import tokenizer
from src.llm.compact import POSITION_WEIGHTS, CompactEncoder
from src.llm.gsub.encoder import (
    install_embeddings,
    install_encoder,
    install_encoder_embeddings,
    install_encoder_frontend,
    install_projection,
    install_state_programs,
)
from src.llm.gsub.layout import build_input
from src.llm.quant import div_round
from tests.support.fonts import GSUBFont


def input_glyphs(assembler, markers=("start", "end")):
    owned = {chr(code): f"ascii.{code}" for code in range(32, 127)}
    for glyph in [*markers, *owned.values()]:
        assembler.glyph(glyph, width=600, internal=False)
    return owned


def vector_glyphs(table, vector):
    assert len(vector) == table.dimension
    return [table.marker, *(table.values[value] for value in vector)]


def test_every_emitted_vector_matches_reference_layout():
    assembler = Assembler()
    lanes = build_input(assembler, trigger="start", end="end", owned=input_glyphs(assembler))
    tokens = {i: tuple((i * 7 + j) % 255 - 127 for j in range(64)) for i in range(tokenizer.VOCAB)}
    positions = [(i - 7,) * 64 for i in range(14)]
    context = [{v: (v * 127 + (i if v <= 0 else -i),) * 64 for v in (-1, 0, 1)} for i in range(6)]
    installed = install_encoder_embeddings(assembler, lanes, tokens, positions, context)
    shape = GSUBFont(assembler).shape
    assert installed.token_sources == 3365
    assert installed.context_sources == 18
    assert len(installed.vectors) == 3383
    assert len(installed.embedding.lookups) == 14
    for i, lane in enumerate(lanes.tokens):
        for token, source in lane.items():
            vector = np.clip(np.add(tokens[token], positions[6 + i % 8]), -127, 127)
            assert shape([source]) == [source, *vector_glyphs(installed.embedding, vector)]
    for i, lane in enumerate(lanes.trits):
        for trit, source in lane.items():
            vector = np.clip(np.add(context[i][trit], positions[i]), -127, 127)
            assert shape([source]) == [source, *vector_glyphs(installed.embedding, vector)]


def test_reject_invalid_embedding_vectors():
    assembler = Assembler()
    source = assembler.glyph("source", internal=False)
    valid = (0,) * 64
    for name, vector in [
        ("missing", valid),
        (source, (0,)),
        (source, (128,) * 64),
        (".notdef", valid),
    ]:
        with pytest.raises(ValueError):
            install_embeddings(assembler, {name: vector})
    assert set(assembler.glyphs) == {".notdef", "source"}


def project(vector, weights, bias=0):
    total = np.asarray(weights, dtype=np.int64) @ vector
    return np.clip(div_round(total, 32) + bias, -127, 127)


@pytest.fixture(scope="module")
def projection_font():
    assembler = Assembler()
    vectors = {
        assembler.glyph(f"source.{i}", internal=False): tuple((i + j) % 17 - 8 for j in range(64))
        for i in range(300)
    }
    weights = [tuple((row + j) % 13 - 6 for j in range(64)) for row in range(16)]
    bias = tuple(row % 5 - 2 for row in range(16))
    table = install_projection(assembler, vectors, weights, bias)
    expected = {
        source: [source, *vector_glyphs(table, project(vector, weights, bias))]
        for source, vector in vectors.items()
    }
    return GSUBFont(assembler).shape, expected


def test_all_projection_sources_match_quantized_linear(projection_font):
    shape, expected = projection_font
    for source, output in expected.items():
        assert shape([source]) == output


def test_projection_preserves_multiple_records(projection_font):
    shape, expected = projection_font
    sources = ["source.0", "source.17", "source.299"]
    assert shape(sources) == [glyph for source in sources for glyph in expected[source]]


def test_projection_rejects_invalid_setup():
    assembler = Assembler()
    source = assembler.glyph("source", internal=False)
    vector = (0,) * 64
    for name, rows, bias in [
        ("missing", [vector], [0]),
        (source, [], []),
        (source, [(0,) * 63], [0]),
        (source, [vector], [128]),
        (".notdef", [vector], [0]),
    ]:
        with pytest.raises(ValueError):
            install_projection(assembler, {name: vector}, rows, bias)
    assert set(assembler.glyphs) == {".notdef", "source"}


@pytest.fixture(scope="module")
def encoder_font():
    with np.load(ROOT / "assets/llm/model.npz") as archive:
        weights = {
            name[2:]: archive[name] for name in archive.files if name.startswith("q.encoder.")
        }
    assembler = Assembler()
    owned = input_glyphs(assembler)
    front = install_encoder_frontend(assembler, owned, weights, trigger="start", end="end")
    return GSUBFont(assembler), front, owned, weights


def test_exported_encoder_frontend_shapes_real_input(encoder_font):
    font, front, owned, _ = encoder_font
    output = font.shape(["start", owned["A"], "end"])
    assert output[:3] == ["start", owned["A"], front.input.tokens[0][tokenizer.encode("A", 1)[0]]]
    assert output[-1] == front.input.bos
    assert front.state[tokenizer.state_id([0] * 6)] in output
    assert (front.query.dimension, front.key.dimension, front.value.dimension) == (64, 64, 16)
    for table in (front.embedding, front.query, front.key, front.value):
        assert len(table.lookups) == 14
        assert output.count(table.marker) == 40 + 6
    assert len(font.names) == 5690
    assert len(font.font.face.reference_table("GSUB")) > 1_500_000


@pytest.mark.parametrize("text", ["", "A", "abcdefgh!", "0123456789abcdefghijklmnopqrstuvwxy"])
def test_projection_outputs_match_exported_integer_weights(encoder_font, text):
    font, front, owned, weights = encoder_font
    output = font.shape(["start", *(owned[c] for c in text), "end"])
    positions = weights["encoder.position_embedding.weight"].astype(np.int64)
    tokens = tokenizer.encode(text, 35) + [tokenizer.PAD] * (40 - len(text))
    vectors = {
        front.input.tokens[i][token]: weights["encoder.token_embedding.weight"][token]
        + positions[6 + i % 8]
        for i, token in enumerate(tokens)
    }
    for i, lane in enumerate(front.input.trits):
        vectors[lane[0]] = weights["encoder.trit_embedding.weight"][3 * i + 1] + positions[i]
    cursor = 0
    for source, vector in vectors.items():
        embedding = np.clip(vector, -127, 127)
        expected = [source]
        # Each successive lookup inserts its vector immediately after the original glyph.
        for part, table in (("v", front.value), ("k", front.key), ("q", front.query)):
            projected = project(embedding, weights[f"encoder.attention.{part}.weight"])
            expected.extend(vector_glyphs(table, projected))
        expected.extend(vector_glyphs(front.embedding, embedding))
        start = output.index(source, cursor)
        cursor = start + len(expected)
        assert output[start:cursor] == expected


START, END = "\ue000", "\ue001"


@pytest.fixture(scope="module")
def compact_font():
    model = CompactEncoder.load(ROOT / "assets/llm")
    assembler = Assembler()
    owned = input_glyphs(assembler, ("llmStart", "llmEnd"))
    assembler.glyph("canvas")
    states = install_encoder(assembler, owned, model)
    font = GSUBFont(assembler, {START: "llmStart", END: "llmEnd", **owned})
    return font, model, owned, states


def test_compact_encoder_boundaries_and_record_isolation(compact_font):
    font, model, owned, states = compact_font
    assert len(states) == len(set(states)) == 729
    assert len(font.names) - len(owned) - 4 <= 2200
    assert len(font.font.face.reference_table("GSUB")) < 800_000

    def check(*texts):
        text = "".join(START + prompt + END for prompt in texts)
        expected = []
        clusters = []
        offset = 0
        for prompt in texts:
            expected.extend(["llmStart", *(owned.get(c, ".notdef") for c in prompt), "llmEnd"])
            clusters.extend(range(offset, offset + len(prompt) + 2))
            offset += len(prompt) + 2
            if len(prompt) <= 35 and all(c in owned for c in prompt):
                expected.append(states[tokenizer.state_id(model.encode(prompt))])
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
        assert not np.array_equal(model.encode(a), model.encode(b))


@pytest.mark.parametrize(
    "text", ["~", "copy a b", "read file", "0123456789abcdefghijklmnopqrstuvwxy"]
)
def test_harfbuzz_matches_each_attention_head_and_chunk(compact_font, text):
    font, model, _, states = compact_font
    buf = hb.Buffer()
    buf.add_str(START + text + END)
    buf.guess_segment_properties()
    patterns, totals, heads, projections, contexts = [], [], [], [], []
    lengths = []

    def observe(message):
        if not message.startswith("end lookup"):
            return True
        names = [font.names[info.codepoint] for info in buf.glyph_infos]
        lengths.append(len(names))

        def values(family):
            return [int(g.rsplit(".", 1)[1]) for g in names if g.startswith(f"llm.{family}.")]

        pattern = [int(g.split(".")[3]) for g in names if g.startswith("llm.pattern.")]
        if pattern:
            patterns.append(np.reshape(pattern, (14, 4)))
        if (mass := values("total")) and not values("sum"):
            totals.append(np.reshape(mass, (4, 5)))
        if len(digits := values("digit")) == 16:
            heads.append(np.reshape(digits, (4, 4)) - 1)
        if (output := values("output")) and not values("projected"):
            projections.append(np.array(output) - 10)
        if len(contexts) < len(projections) and (context := values("context")):
            contexts.append(context)
        return True

    buf.set_message_func(observe)
    hb.shape(font.font, buf)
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
    assert (
        font.names[buf.glyph_infos[-1].codepoint] == states[tokenizer.state_id(model.encode(text))]
    )


def test_programmable_states_share_outline_and_call_with_ordered_tokens(compact_font):
    font, _, _, states = compact_font
    tt = TTFont(BytesIO(font.font.face.blob.data))
    tt["glyf"]["canvas"] = outlines.bitmap(0, 15)
    with pytest.raises(ValueError, match="fpgm"):
        install_state_programs(tt, states, "canvas", decoder_function=0)
    # A test FDEF consumes the context. The real decoder owns its stack and storage limits.
    tt["fpgm"] = newTable("fpgm")
    tt["fpgm"].program = Program()
    tt["fpgm"].program.fromAssembly(["PUSHB[ ] 3", "FDEF[ ]", "CLEAR[ ]", "ENDF[ ]"])
    tt["maxp"].maxFunctionDefs = 4
    with pytest.raises(ValueError, match="729"):
        install_state_programs(tt, states[:-1], "canvas", decoder_function=3)
    install_state_programs(tt, states, "canvas", decoder_function=3)
    data = BytesIO()
    tt.save(data)
    with TTFont(data) as saved:
        assert saved["maxp"].maxSizeOfInstructions >= 9
        assert saved["maxp"].maxStackElements >= 7
        for index, name in enumerate(states):
            glyph = saved["glyf"][name]
            assert glyph.getComponentNames(saved["glyf"]) == ["canvas"]
            tokens = [3 * i + index // 3**i % 3 for i in range(6)]
            assert glyph.program.getBytecode() == bytes([0xB6, *tokens, 3, 0x2B])


def test_compact_encoder_rejects_invalid_inputs_and_mixed_weights(compact_font, tmp_path):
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
