from dataclasses import asdict
from itertools import product
from typing import Never

import numpy as np
import pytest
import torch

from src.llm import quant
from src.llm.exact import ExactTransformer, _quantize, _round_div
from src.llm.reference import Reference
from src.llm.torch_model import TorchConfig, TransformerModel


def make_models(seed: int, fake_quant: bool = True) -> tuple[ExactTransformer, Reference]:
    torch.manual_seed(seed)
    v = seed % 3
    config = TorchConfig(
        enc_len=5,
        chunk_size=3,
        enc_dim=8 + v,
        enc_heads=1 + v,
        enc_key=2 + v,
        enc_value=1 + v,
        enc_ff=11 + v,
        context_size=6,
        dec_dim=9 + v,
        dec_heads=1 + v,
        dec_key=2 + v,
        dec_value=1 + v,
        dec_ff=12 + v,
        max_output=4,
        fake_quant=fake_quant,
    )
    model = TransformerModel(config)
    reference = Reference(
        asdict(config),
        {k: v.detach().numpy().copy() for k, v in model.state_dict().items()},
        integer=True,
    )
    return ExactTransformer(model), reference


@pytest.mark.parametrize("seed", [2, 11, 47])
@pytest.mark.parametrize("fake_quant", [False, True])
def test_exact_end_to_end(seed: int, fake_quant: bool):
    model, ref = make_models(seed, fake_quant)
    prompt = torch.tensor([[3, 40, 8, 0, 0], [90, 12, 3, 40, 21], [0, 0, 0, 0, 0]])
    tokens = torch.tensor([[1, 3, 6, 0, 0], [1, 97, 6, 25, 42], [1, 0, 0, 0, 0]])
    logits, trits = model(prompt, tokens, return_trits=True)
    expected_trits = ref.encode(prompt.numpy())
    expected_logits = ref.decode(expected_trits, tokens.numpy())
    np.testing.assert_array_equal(trits.detach().numpy(), expected_trits)
    np.testing.assert_array_equal(logits.detach().numpy() * 32, expected_logits)
    np.testing.assert_array_equal(model.encode(prompt).detach().numpy(), expected_trits)
    np.testing.assert_array_equal(
        model.decode(trits, tokens).detach().numpy() * 32, expected_logits
    )


def test_all_trits_and_masked_softmax():
    model, ref = make_models(3)
    trits = torch.tensor(list(product((-1, 0, 1), repeat=6)))
    tokens = torch.tensor([[1, 4, 0, 0]]).expand(len(trits), -1)
    result = model.decode(trits.float(), tokens).detach().numpy() * 32
    np.testing.assert_array_equal(result, ref.decode(trits.numpy(), tokens.numpy()))
    scores = torch.tensor([[[[0, 0, 0, -127], [127, -127, 0, 0]]]])
    mask = torch.tensor([[[[True, True, True, False], [False, True, True, True]]]])
    np.testing.assert_array_equal(
        model._softmax(scores, mask).numpy(), quant.softmax(scores.numpy(), mask.numpy(), scale=32)
    )
    with pytest.raises(ValueError):
        model._softmax(scores, torch.zeros_like(mask))


def test_rounding_and_gradients():
    vals = torch.arange(-17, 18)
    for divisor in (2, 3, 4, 7):
        np.testing.assert_array_equal(
            _round_div(vals, divisor).numpy(), quant.div_round(vals.numpy(), divisor)
        )
    model, _ = make_models(4)
    logits, _ = model(
        torch.tensor([[3, 4, 5, 0, 0], [7, 8, 9, 10, 11]]),
        torch.tensor([[1, 3, 4], [1, 7, 8]]),
        True,
    )
    torch.nn.functional.cross_entropy(
        logits[..., 2:].reshape(-1, 96), torch.tensor([3, 4, 5, 6, 7, 8])
    ).backward()
    for param in (
        model.model.encoder.trit_embedding.weight,
        model.model.encoder.ff1.weight,
        model.model.decoder.trit_embedding.weight,
        model.model.decoder.output.weight,
    ):
        assert (
            param.grad is not None
            and torch.isfinite(param.grad).all()
            and torch.any(param.grad != 0)
        )


def test_linear_float_bounds_rounding():
    layer = torch.nn.Linear(1, 1, bias=False)
    with torch.no_grad():
        layer.weight.fill_(1 / 32)
    values = torch.tensor([[15], [16], [17], [-15], [-16], [-17]], dtype=torch.int64)
    assert ExactTransformer._linear(values, layer).flatten().tolist() == [0, 1, 1, 0, -1, -1]

    generator = torch.Generator().manual_seed(24)
    layer = torch.nn.Linear(1536, 17)
    with torch.no_grad():
        layer.weight.uniform_(-8, 8, generator=generator)
        layer.bias.uniform_(-8, 8, generator=generator)
    inputs = torch.randint(-127, 128, (3, 5, 1536), generator=generator)
    product = inputs @ _quantize(layer.weight).T
    expected = (_round_div(product, 32) + _quantize(layer.bias)).clamp(-32768, 32767)
    assert torch.equal(ExactTransformer._linear(inputs, layer), expected.clamp(-127, 127))

    # Check the largest permitted dot product before rounding or saturation.
    extreme = torch.full((1, 1_000_000), 127, dtype=torch.int64)
    weights = torch.stack((extreme[0], -extreme[0]), dim=1)
    integer = extreme @ weights
    floating = (extreme.double() @ weights.double()).long()
    assert torch.equal(integer, floating)
    assert integer.tolist() == [[16_129_000_000, -16_129_000_000]]


def test_constraints_and_eos(monkeypatch: pytest.MonkeyPatch):
    model, _ = make_models(5)
    with pytest.raises(ValueError):
        model.encode(torch.tensor([[1, 0, 0, 0, 0]]))
    with pytest.raises(ValueError):
        model.decode(torch.full((1, 6), 0.5), torch.tensor([[1]]))
    monkeypatch.setattr(model, "encode", lambda prompt: torch.zeros((1, 6)))

    def decode(trits, tokens):
        logits = torch.full((1, tokens.shape[1], 98), -10.0)
        logits[0, -1, 2 if tokens.shape[1] == 5 else 3] = 1
        return logits

    monkeypatch.setattr(model, "decode", decode)
    assert model.generate(torch.zeros((1, 5), dtype=torch.long)).tolist() == [[3, 3, 3, 3, 2]]


def test_mid_saturation_int_inputs():
    model, ref = make_models(11)
    layer = model.model.decoder
    with torch.no_grad():
        layer.ff1.weight[0, :4] = torch.tensor([100.0, -100.0, 0.015625, -0.015625])
        layer.ff1.bias[:3] = torch.tensor([100.0, -100.0, 0.015625])
        for name, param in model.model.named_parameters():
            ref.weights[name] = param.detach().numpy().copy()
    x = torch.tensor([[127, -127, 1, -1, 0, 0, 0, 0, 0, 0, 0]])
    np.testing.assert_array_equal(
        model._linear(x, layer.ff1).numpy(), ref._linear(x.numpy(), "decoder.ff1")
    )
    residual = torch.tensor([[254, -254, 0, 1, -1, 2, -2, 12, -12, 127, -127]])
    np.testing.assert_array_equal(
        model._norm(residual, layer.norm1).numpy(), ref._norm(residual.numpy(), "decoder.norm1")
    )
    trits = torch.zeros((1, 6), dtype=torch.int64)
    tokens = torch.tensor([[1, 3]], dtype=torch.int8)
    np.testing.assert_array_equal(
        model.decode(trits, tokens).detach().numpy() * 32, ref.decode(trits.numpy(), tokens.numpy())
    )
    prompt = torch.tensor([[3, 4, 5, 0, 0]], dtype=torch.int8)
    np.testing.assert_array_equal(model.encode(prompt).detach().numpy(), ref.encode(prompt.numpy()))


def test_random_softmax_masks():
    model, _ = make_models(1)
    generator = np.random.default_rng(24)
    scores = generator.integers(-127, 128, size=(4, 3, 9, 11), dtype=np.int64)
    mask = generator.random(scores.shape) > 0.45
    mask[..., 0] = True
    np.testing.assert_array_equal(
        model._softmax(torch.from_numpy(scores), torch.from_numpy(mask)).numpy(),
        quant.softmax(scores, mask, scale=32),
    )


def test_no_grad_match_reference(monkeypatch: pytest.MonkeyPatch):
    model, ref = make_models(14)
    prompt = torch.tensor([[3, 4, 5, 0, 0]])
    tokens = torch.tensor([[1, 3, 4]])
    expected_trits = ref.encode(prompt.numpy())
    expected_logits = ref.decode(expected_trits, tokens.numpy())

    def fail(*args, **kwargs) -> Never:
        raise AssertionError("surrogate ran in inference")

    monkeypatch.setattr(model.model, "forward", fail)
    monkeypatch.setattr(model.model, "encode", fail)
    monkeypatch.setattr(model.model, "decode", fail)
    with torch.no_grad():
        trits = model.encode(prompt)
        logits = model.decode(trits, tokens)
        combined, combined_trits = model(prompt, tokens, return_trits=True)
    np.testing.assert_array_equal(trits.numpy(), expected_trits)
    np.testing.assert_array_equal(combined_trits.numpy(), expected_trits)
    np.testing.assert_array_equal(logits.numpy() * 32, expected_logits)
    np.testing.assert_array_equal(combined.numpy() * 32, expected_logits)
