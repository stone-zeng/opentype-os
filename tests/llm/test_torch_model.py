"""Behavioral checks for the trainable transformer."""

from pathlib import Path

import pytest
import torch
from torch.nn import functional as F

from src.llm.torch_model import BOS, EOS, TorchConfig, TransformerModel, fake_quantize, ternary


@pytest.fixture
def config() -> TorchConfig:
    return TorchConfig(
        enc_len=10,
        chunk_size=4,
        enc_dim=12,
        enc_heads=2,
        enc_key=3,
        enc_value=2,
        enc_ff=16,
        dec_dim=16,
        dec_heads=2,
        dec_key=3,
        dec_value=2,
        dec_ff=24,
        max_output=5,
        fake_quant=False,
    )


def test_shapes_masks_and_gradients(config: TorchConfig):
    torch.manual_seed(2)
    model = TransformerModel(config)
    prompt = torch.tensor([[4, 5, 6, 0, 0, 0, 0, 0, 0, 0], [0] * 10])
    inputs = torch.tensor([[BOS, 4, 5], [BOS, 6, 0]])
    logits, trits = model(prompt, inputs, return_trits=True)
    assert logits.shape == (2, 3, 98)
    assert trits.shape == (2, 6)
    assert set(trits.detach().flatten().tolist()) <= {-1, 0, 1}
    assert trits[1].eq(0).all()
    assert logits[:, :, :2].max() < -1e20
    F.cross_entropy(logits[:, :2].reshape(-1, 98), torch.tensor([4, 5, 6, EOS])).backward()
    assert model.encoder.trit_projection.weight.grad.abs().sum() > 0
    assert model.encoder.attention.q.weight.grad.abs().sum() > 0
    assert model.decoder.attention.q.weight.grad.abs().sum() > 0


def test_causal_and_padding(config: TorchConfig):
    torch.manual_seed(3)
    model = TransformerModel(config).eval()
    prompt = torch.tensor([[4, 5, 6, 0, 0, 0, 0, 0, 0, 0]])
    first = model(prompt, torch.tensor([[BOS, 4, 5]]))
    second = model(prompt, torch.tensor([[BOS, 4, 8]]))
    torch.testing.assert_close(first[:, :2], second[:, :2])
    # Padded decoder keys cannot affect earlier output positions.
    third = model(prompt, torch.tensor([[BOS, 4, 0]]))
    torch.testing.assert_close(first[:, :2], third[:, :2])


def test_generation_respects_eos_and_cap(config: TorchConfig):
    model = TransformerModel(config).eval()
    prompt = torch.zeros(2, config.enc_len, dtype=torch.long)
    with torch.no_grad():
        model.decoder.output.weight.zero_()
        model.decoder.output.bias.zero_()
        model.decoder.output.bias[EOS] = 1
    assert model.generate(prompt).tolist() == [[EOS], [EOS]]
    with torch.no_grad():
        model.decoder.output.bias[EOS] = 0
        model.decoder.output.bias[3] = 1
    assert model.generate(prompt, 3).tolist() == [[3, 3, 3, 3], [3, 3, 3, 3]]


def test_quantization_boundaries_and_ste():
    x = torch.tensor([-5.0, -1.5 / 32, -0.5 / 32, 0.5 / 32, 1.5 / 32, 5.0], requires_grad=True)
    y = fake_quantize(x)
    torch.testing.assert_close(y, torch.tensor([-127.0, -2.0, -1.0, 1.0, 2.0, 127.0]) / 32)
    y.sum().backward()
    assert x.grad.eq(1).all()
    assert ternary(torch.tensor([-0.5, -0.49, 0.49, 0.5])).tolist() == [-1, 0, 0, 1]


def test_chunk_order_changes_encoder(config: TorchConfig):
    # Observe the continuous pre-threshold signal. Trit collisions are expected.
    torch.manual_seed(5)
    model = TransformerModel(config)
    signals = []
    handle = model.encoder.trit_projection.register_forward_hook(
        lambda module, args, output: signals.append(output.detach().clone())
    )
    a = torch.tensor([[4, 5, 6, 7, 0, 0, 0, 0, 0, 0]])
    b = torch.tensor([[7, 5, 6, 4, 0, 0, 0, 0, 0, 0]])
    model.encode(a)
    first = signals[0]
    signals.clear()
    model.encode(b)
    handle.remove()
    assert not torch.allclose(first, signals[0])


def test_distill_use_freeze_int_proj():
    from src.llm.exact import ExactTransformer
    from src.llm.tools.distill import Student, examples
    from src.llm.tools.train import batch_tensors

    torch.manual_seed(19)
    model = TransformerModel(TorchConfig()).eval()
    teacher = ExactTransformer(model).eval()
    rows = [
        {"prompt": text, "response": "unused"}
        for text in ("", "~", "12345678", "12345678x", "a" * 35)
    ]
    (tokens, previous, targets), final = examples(teacher, rows)
    prompt = batch_tensors(rows, model.config, "cpu")[0]
    with torch.no_grad():
        assert torch.equal(final, teacher.encode(prompt).long())
    assert tokens.shape == (9, 8)
    assert tokens[0].tolist() == [-1] * 7 + [94]
    assert tokens[-1].tolist() == [-1] * 5 + [65] * 3
    assert previous[:4].eq(0).all()
    assert torch.equal(previous[4], targets[1])
    assert torch.equal(previous[4], targets[2])
    assert torch.equal(targets[-1], final[-1])

    student = Student(model)
    frozen = student.freeze()
    output = student(tokens, previous)
    for ids, state, signal in zip(tokens, previous, output, strict=True):
        text = "".join(chr(x + 32) for x in ids.tolist() if x >= 0)
        assert signal.tolist() == frozen.step(text, state.numpy()).projection.tolist()
    F.smooth_l1_loss(output, targets.float() * 1.5).backward()
    for parameter in (student.q.weight, student.k.weight, student.v.weight, student.read):
        assert parameter.grad.abs().sum() > 0
    assert all(p.grad is None for p in teacher.parameters())


def test_binary_decoder_keeps_gradients():
    from src import ROOT
    from src.llm import tokenizer
    from src.llm.compact import CompactEncoder
    from src.llm.tools.train_decoder import BinaryDecoder, examples, prepare_evaluation

    torch.manual_seed(27)
    encoder = CompactEncoder.load(ROOT / "assets/llm")
    decoder = BinaryDecoder(TransformerModel(TorchConfig()))
    rows = [
        {"prompt": "", "response": ""},
        {"prompt": "copy b a", "response": "A ~"},
        {"prompt": "x" * 35, "response": "0123456789abcdef"},
    ]
    history, steps, positions, targets = examples(prepare_evaluation(encoder, rows))
    assert history.shape == positions.shape == (1 + 4 + 16, 22)
    assert steps.tolist() == [0, *range(4), *range(16)]
    assert targets[:5].tolist() == [0, 34, 1, 95, 0]
    assert targets[-1] == ord("f") - 31
    assert positions[0].tolist() == [2] * 6 + [4] + [0] * 15
    assert positions[-1].tolist() == [2] * 6 + [1] * 14 + [2, 4]
    logits = decoder(history, steps, positions)
    frozen = decoder.freeze()
    expected = []
    for row in rows:
        trits = encoder.encode(row["prompt"])
        for i in range(min(16, len(row["response"]) + 1)):
            token = frozen.step(trits, row["response"][:i]).token
            expected.append(token - tokenizer.EOS)
    assert logits.argmax(-1).tolist() == expected
    F.cross_entropy(logits, targets).backward()
    for parameter in decoder.parameters():
        assert parameter.grad.abs().sum() > 0


def test_length_teacher_include_eos(config: TorchConfig):
    from src.llm.tools.train import batch_tensors

    row = {"prompt": "hello", "response": "12345"}
    _, inputs, targets = batch_tensors([row], config, torch.device("cpu"))
    assert inputs.shape == (1, 6)
    assert inputs[0, 0].item() == BOS
    assert targets[0, -1].item() == EOS


def test_balanced_sampling_metrics(config: TorchConfig):
    import random

    from src.llm.tools.train import balanced_order, evaluate

    rows = [
        {"prompt": "a", "response": "A", "category": "rare"},
        *[{"prompt": "b", "response": "B", "category": "common"} for _ in range(19)],
    ]
    first = balanced_order(rows * 100, random.Random(7))
    assert first == balanced_order(rows * 100, random.Random(7))
    rare = sum((rows * 100)[i]["category"] == "rare" for i in first)
    assert 800 < rare < 1200

    class FixedModel:
        def __init__(self) -> None:
            self.config = config

        def eval(self) -> None:
            pass

        def encode(self, prompt: torch.Tensor) -> torch.Tensor:
            return torch.zeros(len(prompt), config.context_size)

        def generate(self, prompt: torch.Tensor) -> torch.Tensor:
            return torch.tensor([[ord("A") - 32 + 3, EOS]] * len(prompt))

    metrics = evaluate(FixedModel(), rows, torch.device("cpu"), 7)
    assert metrics["exact_match"] == 1 / 20
    assert metrics["macro_exact_match"] == 0.5
    assert metrics["categories"]["rare"]["exact_match"] == 1
    assert metrics["categories"]["common"]["eos_rate"] == 1
    assert metrics["conflicting_example_rate"] == 1
    assert metrics["categories"]["rare"]["conflicting_state_rate"] == 1


def test_evaluate_generates_batches(config: TorchConfig):
    from src.llm import tokenizer
    from src.llm.tools.train import evaluate

    rows = [
        {"prompt": "a", "response": "A", "category": "x"},
        {"prompt": "b", "response": "BBBBB", "category": "y"},
        {"prompt": "c", "response": "C", "category": "y"},
        {"prompt": "d", "response": "X", "category": "x"},
    ]

    class Model:
        def __init__(self) -> None:
            self.config = config
            self.generated = []

        def eval(self) -> None:
            pass

        def encode(self, prompt: torch.Tensor) -> torch.Tensor:
            result = torch.zeros((len(prompt), config.context_size))
            ids = prompt[:, 0].tolist()
            for index, token in enumerate(ids):
                result[index, 0] = {
                    tokenizer.encode(c, 1)[0]: int(v) for c, v in ["a0", "b1", "c2", "d0"]
                }[token]
            return result

        def generate(self, prompt: torch.Tensor) -> torch.Tensor:
            ids = prompt[:, 0].tolist()
            self.generated.extend(ids)
            outputs = {
                tokenizer.encode("a", 1)[0]: [*tokenizer.encode("A", 1), EOS],
                tokenizer.encode("b", 1)[0]: tokenizer.encode("BBBBB", 5),
                tokenizer.encode("c", 1)[0]: [EOS],
            }
            values = [outputs[token] for token in ids]
            length = max(map(len, values))
            return torch.tensor([value + [0] * (length - len(value)) for value in values])

    model = Model()
    result = evaluate(model, rows, torch.device("cpu"), 2)
    assert model.generated == tokenizer.encode("abc", 3)
    assert result["exact_match"] == 0.5
    assert result["eos_rate"] == 0.75
    assert result["premature_eos_rate"] == 0.25
    assert result["capped_without_eos_rate"] == 0.25
    assert result["invalid_token_rate"] == 0
    assert result["occupied_states"] == 3
    assert result["conflicting_states"] == 1


def test_evaluate_deduplication_model(config: TorchConfig, monkeypatch: pytest.MonkeyPatch):
    from src.llm.exact import ExactTransformer
    from src.llm.tools.train import batch_tensors, evaluate

    with torch.random.fork_rng():
        torch.manual_seed(31)
        model = ExactTransformer(TransformerModel(config)).eval()
    rows = [
        {"prompt": "a", "response": "A", "category": "x"},
        {"prompt": "b", "response": "B", "category": "y"},
        {"prompt": "a", "response": "C", "category": "x"},
    ]
    prompt, _, _ = batch_tensors(rows, config, torch.device("cpu"))
    with torch.no_grad():
        states = model.encode(prompt).tolist()
        generated = [model.generate(prompt[i : i + 1])[0].tolist() for i in range(len(rows))]
    expected = []
    for tokens in generated:
        sequence = tokens[: tokens.index(EOS)] if EOS in tokens else tokens[: config.max_output]
        expected.append("".join(chr(t - 3 + 32) for t in sequence if 3 <= t <= 97))
    generate = model.generate
    seen = []

    def count(batch: torch.Tensor) -> torch.Tensor:
        seen.extend(batch.tolist())
        return generate(batch)

    monkeypatch.setattr(model, "generate", count)
    result = evaluate(model, rows, torch.device("cpu"), 2)
    assert len(seen) == len({tuple(state) for state in states})
    assert result["exact_match"] == sum(
        text == row["response"] for text, row in zip(expected, rows, strict=True)
    ) / len(rows)
    assert result["eos_rate"] == sum(EOS in tokens for tokens in generated) / len(rows)


def test_dataset_validation_and_hashes(tmp_path: Path):
    import hashlib
    import json

    from src.llm.tools.train import load_data

    def write(split: str, prompt: str, response: str, family: str) -> str:
        row = {"prompt": prompt, "response": response, "category": "x", "family": family}
        content = (json.dumps(row) + "\n").encode()
        (tmp_path / f"{split}.jsonl").write_bytes(content)
        return hashlib.sha256(content).hexdigest()

    train_hash = write("train", "hello", "a", "train-family")
    write("validation", "hi", "b", "valid-family")
    write("test", "bye", "c", "test-family")
    _, hashes = load_data(tmp_path, return_hashes=True)
    assert hashes["train"] == train_hash
    write("validation", "hi", "b", "train-family")
    with pytest.raises(ValueError, match="family occurs"):
        load_data(tmp_path)
    write("validation", "hi", "b", "valid-family")
    with (tmp_path / "train.jsonl").open("a") as output:
        output.write(
            json.dumps(
                {
                    "prompt": "HELLO",
                    "response": "different",
                    "category": "x",
                    "family": "train-family",
                }
            )
            + "\n"
        )
    with pytest.raises(ValueError, match="conflicting responses"):
        load_data(tmp_path)


def test_restore_artifact_and_cli_resume(
    config: TorchConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import hashlib
    import json
    import sys
    from dataclasses import asdict

    from src.llm.artifacts import load
    from src.llm.exact import ExactTransformer
    from src.llm.tools.export import export
    from src.llm.tools.train import main, restore_artifact

    torch.manual_seed(19)
    original = TransformerModel(config).eval()
    checkpoint = tmp_path / "source.pt"
    original_provenance = {"dataset_sha256": {}}
    torch.save(
        {
            "config": asdict(config),
            "state_dict": original.state_dict(),
            "provenance": original_provenance,
        },
        checkpoint,
    )
    data = tmp_path / "data"
    data.mkdir()
    for split in ("train", "validation", "test"):
        (data / f"{split}.jsonl").write_text("{}\n", encoding="utf-8")
    artifact = tmp_path / "artifact"
    manifest = export(checkpoint, artifact, data)
    restored, restored_manifest = restore_artifact(artifact)
    assert manifest == restored_manifest
    assert restored.config == config
    for name, tensor in original.state_dict().items():
        assert torch.equal(tensor, restored.state_dict()[name])
    prompt = torch.tensor([[4, 5, 6, 0, 0, 0, 0, 0, 0, 0]])
    decoder = torch.tensor([[BOS, 4]])
    torch.testing.assert_close(original(prompt, decoder), restored(prompt, decoder), rtol=0, atol=0)
    exact_original, exact_restored = ExactTransformer(original), ExactTransformer(restored)
    with torch.no_grad():
        assert torch.equal(exact_original(prompt, decoder), exact_restored(prompt, decoder))
    integer_reference = load(artifact, integer=True)
    assert (
        integer_reference.encode(prompt.numpy()).tolist() == exact_restored.encode(prompt).tolist()
    )

    # An artifact remains valid if datasets have evolved since its export.
    for split in ("train", "validation", "test"):
        row = {"prompt": split, "response": "ok", "category": "demo", "family": split}
        (data / f"{split}.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    output = tmp_path / "output"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "train",
            "--resume-artifact",
            str(artifact),
            "--data",
            str(data),
            "--output",
            str(output),
            "--epochs",
            "1",
            "--batch-size",
            "1",
        ],
    )
    main()
    saved = torch.load(output / "train-checkpoint.pt", map_location="cpu", weights_only=True)
    assert saved["config"] == asdict(config)
    provenance = saved["provenance"]
    assert provenance["resume_artifact_manifest"] == manifest
    assert provenance["resume_provenance"] == manifest["training_provenance"]
    assert (
        provenance["resume_artifact_manifest_sha256"]
        == hashlib.sha256((artifact / "manifest.json").read_bytes()).hexdigest()
    )
    assert (
        provenance["dataset_sha256"]["train"]
        == hashlib.sha256((data / "train.jsonl").read_bytes()).hexdigest()
    )
    report = json.loads((output / "metrics.json").read_text(encoding="utf-8"))
    assert report["splits"]["test"] is None
    assert report["resumed_from"] == str(artifact)
