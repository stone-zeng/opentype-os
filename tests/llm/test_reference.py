from dataclasses import asdict
from itertools import product

import numpy as np
import pytest
import torch

from src.llm import tokenizer
from src.llm.reference import Reference
from src.llm.torch_model import TorchConfig, TransformerModel


def make_pair(seed: int, fake_quant: bool) -> tuple[TransformerModel, Reference]:
    torch.manual_seed(seed)
    variant = seed % 3
    config = TorchConfig(
        enc_len=5,
        chunk_size=3,
        enc_dim=8 + variant,
        enc_heads=1 + variant,
        enc_key=2 + variant,
        enc_value=1 + variant,
        enc_ff=11 + variant,
        context_size=6,
        dec_dim=9 + variant,
        dec_heads=1 + variant,
        dec_key=2 + variant,
        dec_value=1 + variant,
        dec_ff=12 + variant,
        max_output=4,
        fake_quant=fake_quant,
    )
    model = TransformerModel(config).eval()
    weights = {name: value.detach().numpy().copy() for name, value in model.state_dict().items()}
    return model, Reference(asdict(config), weights)


@pytest.mark.parametrize("fake_quant", [False, True])
@pytest.mark.parametrize("seed", [2, 11, 47])
def test_reference_match_decoder(fake_quant: bool, seed: int):
    model, ref = make_pair(seed, fake_quant)
    prompt = np.array([[3, 40, 8, 0, 0], [90, 12, 3, 40, 21], [0, 0, 0, 0, 0]])
    tokens = np.array([[1, 3, 6, 0, 0], [1, 97, 6, 25, 42], [1, 0, 0, 0, 0]])
    with torch.no_grad():
        logits, trits = model(torch.tensor(prompt), torch.tensor(tokens), return_trits=True)
    np.testing.assert_array_equal(ref.encode(prompt), trits.numpy())
    result = ref.decode(trits.numpy(), tokens)
    np.testing.assert_allclose(result[..., 2:], logits.numpy()[..., 2:], atol=2e-5, rtol=2e-5)
    assert np.all(result[..., :2] < -1e5)
    assert torch.all(logits[..., :2] < -1e5)


@pytest.mark.parametrize("fake_quant", [False, True])
def test_all_states_and_position_swaps(fake_quant: bool):
    model, ref = make_pair(21, fake_quant)
    states = np.array(list(product((-1, 0, 1), repeat=6)))
    assert len({tokenizer.state_id(t) for t in states}) == 729
    for state in states:
        assert tokenizer.state_trits(tokenizer.state_id(state)) == list(state)
    tokens = np.tile([tokenizer.BOS, 6, 19], (len(states), 1))
    with torch.no_grad():
        logits = model.decode(
            torch.tensor(states, dtype=torch.float32), torch.tensor(tokens)
        ).numpy()
    np.testing.assert_allclose(
        ref.decode(states, tokens)[..., 2:], logits[..., 2:], atol=2e-5, rtol=2e-5
    )
    first = np.array([[-1, 1, 0, 0, 0, 0], [1, -1, 0, 0, 0, 0]])
    output = ref.decode(first, tokens[:2])
    assert not np.array_equal(output[0], output[1])


def test_shape_and_range_constraints():
    _, ref = make_pair(1, False)
    for prompt in (
        np.zeros((1, 4), int),
        np.array([[1, 0, 0, 0, 0]]),
        np.array([[98, 0, 0, 0, 0]]),
    ):
        with pytest.raises(ValueError):
            ref.encode(prompt)
    trits = np.zeros((1, 6), int)
    for tokens in (np.zeros((1, 0), int), np.zeros((1, 6), int), [[98]], [[-1]]):
        with pytest.raises(ValueError):
            ref.decode(trits, tokens)
    with pytest.raises(ValueError):
        ref.decode(np.full((1, 6), 2), [[1]])
    with pytest.raises(ValueError):
        ref.decode(np.zeros((2, 6), int), [[1]])
    with pytest.raises(ValueError):
        ref.decode(np.full((1, 6), np.iinfo(np.int64).min), [[1]])
    with pytest.raises(ValueError):
        ref.decode(np.full((1, 6), 0.5), [[1]])
    with pytest.raises(ValueError):
        ref.decode(trits, [[1.5]])
    with pytest.raises(ValueError):
        ref.encode([[3.5, 0, 0, 0, 0]])
    with pytest.raises(ValueError):
        tokenizer.encode("x" * 6, 5)
    with pytest.raises(ValueError):
        tokenizer.encode("é", 5)
    with pytest.raises(ValueError):
        tokenizer.state_trits(729)


def test_gen_eos_length_boundary(monkeypatch: pytest.MonkeyPatch):
    _, ref = make_pair(8, False)
    monkeypatch.setattr(ref, "encode", lambda prompt: np.zeros((1, 6), dtype=np.int8))

    def decode(trits, tokens):
        logits = np.full((1, tokens.shape[1], tokenizer.VOCAB), -100.0)
        logits[0, -1, tokenizer.EOS if tokens.shape[1] == 5 else tokenizer.FIRST] = 1
        return logits

    monkeypatch.setattr(ref, "decode", decode)
    assert ref.generate("") == ("    ", True, [0] * 6)

    def no_eos(trits, tokens):
        logits = np.full((1, tokens.shape[1], tokenizer.VOCAB), -100.0)
        logits[0, -1, tokenizer.FIRST] = 1
        return logits

    monkeypatch.setattr(ref, "decode", no_eos)
    assert ref.generate("") == ("    ", False, [0] * 6)
