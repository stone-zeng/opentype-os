"""Exercise the deployed model as CI does, without requiring a checkpoint."""

from pathlib import Path

import numpy as np
import torch

from src.llm.exact import ExactTransformer
from tools.llm.train import batch_tensors, load_data
from tools.llm.verify import load_models

ROOT = Path(__file__).resolve().parents[2]


def test_exported_model_matches_integer_reference():
    directory = ROOT / "assets" / "llm"
    base, reference = load_models(directory, directory)
    model = ExactTransformer(base).eval()
    model.exp_lut.copy_(torch.from_numpy(reference.exp_lut))
    torch.set_num_threads(1)
    data = load_data(directory)
    samples = [data[split][0] for split in ("train", "validation", "test")]
    prompt, decoder, target = batch_tensors(samples, base.config, torch.device("cpu"))
    with torch.no_grad():
        logits, trits = model(prompt, decoder, return_trits=True)
    reference_trits = reference.encode(prompt.numpy())
    reference_logits = reference.decode(reference_trits, decoder.numpy())
    np.testing.assert_array_equal(trits.numpy(), reference_trits)
    valid = target.numpy() != 0
    np.testing.assert_array_equal((logits.numpy() * 32)[valid], reference_logits[valid])
