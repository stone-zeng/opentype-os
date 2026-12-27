"""Fast tests for the version-three trainer and its exported artifacts."""

import hashlib
import json
from pathlib import Path

import numpy as np

from src.font.ot import Assembler
from src.llm.gsub.decoder_v3 import install_v3_generator
from src.llm.gsub.encoder_v3 import install_bigram_encoder
from src.llm.tools.train_v3 import build_constrained_bpe, tokenize_response, train_v3
from src.llm.v3 import BigramEncoder, BilinearSubwordDecoder
from tests.support.fonts import GSUBFont


def test_constrained_bpe_is_bounded_forbidden_and_lossless() -> None:
    responses = ("abcabc", "abcabd", "abcdx", "xyxyx", "xyxyz")
    vocab = build_constrained_bpe(responses, vocab_size=24, max_tok_len=3)
    forbidden = {response for response in responses if len(response) >= 5}
    assert all(len(token) <= 3 for token in vocab)
    assert not forbidden.intersection(vocab)
    for response in responses:
        tokens = tokenize_response(response, vocab)
        assert all(1 <= token <= len(vocab) for token in tokens)
        assert "".join(vocab[token - 1] for token in tokens) == response


def _rows() -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    train = [
        {
            "prompt": f"read {index % 3}",
            "response": ("a" if index % 3 == 0 else "b" if index % 3 == 1 else "c"),
            "category": "shell" if index % 2 else "reasoning",
            "family": f"read {{x}} {index % 3}",
        }
        for index in range(12)
    ]
    validation = [
        {
            "prompt": f"read {index % 3}",
            "response": ("a" if index % 3 == 0 else "b" if index % 3 == 1 else "c"),
            "category": "shell" if index % 2 else "reasoning",
            "family": f"validation {{x}} {index % 3}",
        }
        for index in range(6)
    ]
    return train, validation


def test_tiny_train_exports_loads_and_compiles(tmp_path: Path) -> None:
    train, validation = _rows()
    train_path = tmp_path / "train.jsonl"
    validation_path = tmp_path / "validation.jsonl"
    train_path.write_text("\n".join(json.dumps(row) for row in train) + "\n", encoding="utf-8")
    validation_path.write_text(
        "\n".join(json.dumps(row) for row in validation) + "\n", encoding="utf-8"
    )
    out_dir = tmp_path / "model"
    train_v3(
        train_path,
        validation_path,
        out_dir,
        channels=12,
        heads=8,
        key_dim=4,
        vocab_size=16,
        enc_epochs=5,
        dec_epochs=5,
        eval_every=2,
        seed=42,
    )
    encoder_path = out_dir / "encoder.npz"
    decoder_path = out_dir / "decoder.npz"
    metrics_path = out_dir / "metrics.json"
    assert encoder_path.is_file()
    assert decoder_path.is_file()
    assert metrics_path.is_file()
    encoder = BigramEncoder.load(out_dir)
    decoder = BilinearSubwordDecoder.load(out_dir)
    assert hashlib.sha256(encoder_path.read_bytes()).hexdigest() == decoder.encoder
    assert decoder.hist_weights.min() >= -1
    assert decoder.hist_weights.max() <= 1
    assert (
        len({tuple(vector) for vector in decoder.hist_weights.reshape(-1, decoder.key_dim)}) <= 81
    )
    assert json.loads(metrics_path.read_text(encoding="utf-8"))["decoder"]["selected"] in {
        "raw",
        "calibrated",
        "phase1",
        "phase2",
    }

    assembler = Assembler()
    owned = {chr(code): f"ascii.{code}" for code in range(32, 127)}
    for glyph in (*owned.values(), "llmStart", "llmEnd"):
        assembler.glyph(glyph, internal=False)
    bits = install_bigram_encoder(assembler, owned, encoder, consume=True)
    program = install_v3_generator(assembler, decoder, bits=bits)
    assert len(bits) == encoder.channels
    assert len(program.bits) == decoder.channels
    assert program.glyphs(np.zeros(encoder.channels, dtype=np.uint8))
    prompt = train[0]["prompt"]
    shaped = GSUBFont(assembler).shape(["llmStart", *(owned[char] for char in prompt), "llmEnd"])
    expected = [
        "llmStart",
        *(program.output[ord(character)] for character in decoder.generate(encoder.encode(prompt))),
        "llmEnd",
    ]
    assert shaped == expected
