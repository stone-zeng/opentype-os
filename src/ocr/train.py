"""Fit and freeze the nibble classifier using UCI Optical Recognition of Handwritten Digits.

Read the UCI Optdigits splits from assets/ocr/ and run
`uv run python -m src.ocr.train` to regenerate the weights and manifest.
See assets/README.md for dataset attribution and source information.
"""

import hashlib
import json

import numpy as np

from src.ocr.model import ASSETS, DigitModel, nibbles

# Thin pen strokes, a narrower hand and heavier display digits, in editor hex.
BITMAPS = (
    (
        "3C42424242423C00",
        "1030101010103800",
        "3C42020C30407E00",
        "3C42021C02423C00",
        "040C1424447E0400",
        "7E407C0202423C00",
        "1C20407C42423C00",
        "7E02040810101000",
        "3C42423C42423C00",
        "3C42423E02043800",
    ),
    (
        "3844444444443800",
        "1030501010107C00",
        "3844040810207C00",
        "7804043804047800",
        "081828487C080800",
        "7C40780404443800",
        "1820407844443800",
        "7C04081020202000",
        "3844443844443800",
        "3844443C04083000",
    ),
    (
        "3C666E7666663C00",
        "1838181818187E00",
        "3C66060C30607E00",
        "3C66061C06663C00",
        "0C1C3C6C7E0C0C00",
        "7E607C0606663C00",
        "1C30607C66663C00",
        "7E66060C18181800",
        "3C66663C66663C00",
        "3C66663E060C3800",
    ),
    (
        "3C4242424242423C",
        "081828080808083E",
        "3C4202040810207E",
        "3C42021C0202423C",
        "040C1424447E0404",
        "7E40407C0202423C",
        "3C42407C4242423C",
        "7E02040810202020",
        "3C42423C4242423C",
        "3C4242423E02423C",
    ),
)


def bitmap_samples() -> np.ndarray:
    """Shift by at most one pixel, clipping strokes at the editor boundaries."""
    images = np.unpackbits(
        np.frombuffer(bytes.fromhex("".join(glyph for row in BITMAPS for glyph in row)), np.uint8)
    )
    padded = np.pad(images.reshape(-1, 8, 8), ((0, 0), (1, 1), (1, 1)))
    return nibbles(
        np.concatenate(
            [padded[:, 1:9, 1:9]] * 6
            + [padded[:, y : y + 8, x : x + 8] for y in range(3) for x in range(3)]
        )
    )


def fit(images: np.ndarray, labels: np.ndarray) -> DigitModel:
    # Weight the synthetic styles by repetition. The official test split
    # has different writers and is used only to evaluate the frozen asset.
    samples = np.tile(bitmap_samples(), (4, 1))
    thresholds = (5, 7, 8, 9, 11)
    values = np.concatenate([*(nibbles(images >= t) for t in thresholds), samples])
    targets = np.concatenate([np.tile(labels, len(thresholds)), np.arange(len(samples)) % 10])
    features = np.eye(16)[values].reshape(len(values), 256)
    x = np.column_stack([features, np.ones(len(values))])
    y = np.eye(10)[targets]
    w = np.zeros((257, 10))
    # Full-batch softmax with a straight-through estimator. Compute gradients
    # at the rounded weights, keeping the optimizer state in floating point.
    avg, var = np.zeros_like(w), np.zeros_like(w)
    for epoch in range(320):
        z = x @ np.rint(w) / 1.8
        prob = np.exp(z - z.max(axis=1, keepdims=True))
        prob /= prob.sum(axis=1, keepdims=True)
        grad = x.T @ (prob - y) / len(y) + 0.00004 * w
        avg = 0.9 * avg + 0.1 * grad
        var = 0.999 * var + 0.001 * grad**2
        w -= 0.09 * (1 - epoch / 325) * avg / (np.sqrt(var) + 1e-8)
        np.clip(w, -4, 4, out=w)
    q = np.rint(w).astype(np.int8)
    return DigitModel(q[:-1].reshape(16, 16, 10), q[-1])


def main() -> None:
    hashes = {}

    def read(split: str) -> tuple[np.ndarray, np.ndarray]:
        path = ASSETS / f"optdigits.{split}"
        hashes[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        data = np.loadtxt(path, delimiter=",", dtype=np.uint8)
        return data[:, :-1].reshape(-1, 8, 8), data[:, -1]

    train, targets = read("tra")
    model = fit(train, targets)
    ASSETS.mkdir(parents=True, exist_ok=True)
    path = ASSETS / "weights.npz"
    np.savez(path, weights=model.weights, bias=model.bias)
    hashes[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    model = DigitModel.load(path)
    test, labels = read("tes")
    pred = model.scores(nibbles(test >= 8)).argmax(axis=1)
    report = {
        "dataset": "UCI Optical Recognition of Handwritten Digits (Alpaydin & Kaynak, 1998, DOI 10.24432/C50P49, CC BY 4.0)",
        "train_total": len(targets),
        "threshold": 8,
        "test_correct": int(np.sum(pred == labels)),
        "test_total": len(labels),
        "sha256": hashes,
    }
    manifest = json.dumps(report, indent=2) + "\n"
    (ASSETS / "manifest.json").write_text(manifest)
    print(manifest)


if __name__ == "__main__":
    main()
