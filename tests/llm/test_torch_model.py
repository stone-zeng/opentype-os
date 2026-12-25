"""Behavioral checks for the trainable transformer."""

import pytest
import torch
from torch.nn import functional as F

from src.llm.torch_model import BOS, EOS, TorchConfig, TransformerModel, fake_quantize, ternary


@pytest.fixture
def config():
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


def test_shapes_masks_and_gradients(config):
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


def test_causal_and_padding(config):
    torch.manual_seed(3)
    model = TransformerModel(config).eval()
    prompt = torch.tensor([[4, 5, 6, 0, 0, 0, 0, 0, 0, 0]])
    first = model(prompt, torch.tensor([[BOS, 4, 5]]))
    second = model(prompt, torch.tensor([[BOS, 4, 8]]))
    torch.testing.assert_close(first[:, :2], second[:, :2])
    # Padded decoder keys cannot affect earlier output positions.
    third = model(prompt, torch.tensor([[BOS, 4, 0]]))
    torch.testing.assert_close(first[:, :2], third[:, :2])


def test_generation_respects_eos_and_cap(config):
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


def test_chunk_order_changes_encoder(config):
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


def test_full_length_teacher_forcing_includes_eos(config):
    from tools.llm.train import batch_tensors

    row = {"prompt": "hello", "response": "12345"}
    _, inputs, targets = batch_tensors([row], config, torch.device("cpu"))
    assert inputs.shape == (1, 6)
    assert inputs[0, 0].item() == BOS
    assert targets[0, -1].item() == EOS


def test_balanced_sampling_and_category_metrics(config):
    import random

    from tools.llm.train import balanced_order, evaluate

    rows = [
        {"prompt": "a", "response": "A", "category": "rare"},
        *[{"prompt": "b", "response": "B", "category": "common"} for _ in range(19)],
    ]
    first = balanced_order(rows * 100, random.Random(7))
    assert first == balanced_order(rows * 100, random.Random(7))
    rare = sum((rows * 100)[i]["category"] == "rare" for i in first)
    assert 800 < rare < 1200

    class FixedModel:
        def __init__(self):
            self.config = config

        def eval(self):
            pass

        def encode(self, prompt):
            return torch.zeros(len(prompt), config.context_size)

        def generate(self, prompt):
            return torch.tensor([[ord("A") - 32 + 3, EOS]] * len(prompt))

    metrics = evaluate(FixedModel(), rows, torch.device("cpu"), 7)
    assert metrics["exact_match"] == 1 / 20
    assert metrics["macro_exact_match"] == 0.5
    assert metrics["categories"]["rare"]["exact_match"] == 1
    assert metrics["categories"]["common"]["eos_rate"] == 1
    assert metrics["conflicting_example_rate"] == 1
    assert metrics["categories"]["rare"]["conflicting_state_rate"] == 1


def test_dataset_validation_and_hashes(tmp_path):
    import hashlib
    import json

    from tools.llm.train import load_data

    def write(split, prompt, response, family):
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


def test_restore_artifact_and_cli_resume(config, tmp_path, monkeypatch):
    import hashlib
    import json
    import sys
    from dataclasses import asdict

    from src.llm.artifacts import load
    from src.llm.exact import ExactTransformer
    from tools.llm.export import export
    from tools.llm.train import main, restore_artifact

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
