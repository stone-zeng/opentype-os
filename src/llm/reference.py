"""NumPy transformer inference using exported weights, without PyTorch.

The float path mirrors fake-quantized training. The integer path is a
deterministic prototype for the font backend, with an integer RMS denominator
and a bounded exponential table. These paths have distinct numerical
semantics and must be evaluated separately before backend integration.
"""

import math
from typing import cast

import numpy as np
from numpy.typing import NDArray

from src.llm import quant, tokenizer

SCALE = 32


def _ids(x, name):
    value = np.asarray(x)
    if value.dtype.kind not in "iu":
        raise ValueError(f"{name} must contain integers")
    if value.dtype.kind == "u" and value.size and np.max(value) > np.iinfo(np.int64).max:
        raise ValueError(f"{name} out of range")
    return value.astype(np.int64, copy=False)


def _fake(x):
    return np.clip(np.copysign(np.floor(np.abs(x) * SCALE + 0.5), x), -127, 127) / SCALE


def _integer(x: np.ndarray) -> NDArray[np.int16] | np.int16:
    return np.clip(quant.quantize(x, scale=SCALE, bits=16), -127, 127).astype(np.int16)


def _sat(x):
    return np.clip(x, -127, 127).astype(np.int16)


class Reference:
    """Evaluate exported transformer tensors by name.

    Linear weights follow PyTorch's [out, in] convention. Integer operations
    use a scale of 32, saturate to [-127, 127], and round ties away from zero.
    """

    def __init__(self, config, weights, *, integer=False, exp_lut=None):
        self.config = dict(config)
        self.integer = integer
        self.weights = {k: np.asarray(v) for k, v in weights.items()}
        self.exp_lut = quant._EXP_LUT if exp_lut is None else np.asarray(exp_lut)
        if self.exp_lut.shape != (4097,) or self.exp_lut.dtype != np.int64:
            raise ValueError("invalid exponential table")
        if self.config.get("vocab") != tokenizer.VOCAB:
            raise ValueError("unsupported vocabulary")

    def _q(self, x):
        if self.integer:
            return _sat(x)
        return _fake(x) if self.config["fake_quant"] else x

    def _weight(self, name):
        value = self.weights[name]
        if self.integer:
            return cast(NDArray[np.int16], _integer(value))
        return self._q(value)

    def _linear(self, x, name):
        w = self._weight(name + ".weight")
        b = self.weights.get(name + ".bias")
        if self.integer:
            out = quant.linear(x, w.T, _integer(b) if b is not None else None, scale=SCALE)
            return _sat(out)
        y = self._q(x) @ w.T
        if b is not None:
            y += b
        return self._q(y)

    def _norm(self, x, name):
        weight = self._weight(name + ".weight")
        if self.integer:
            normalized = quant.rmsnorm(x, scale=SCALE)
            return _sat(quant.div_round(normalized.astype(np.int64) * weight, SCALE))
        y = x / np.sqrt(np.mean(x * x, axis=-1, keepdims=True) + 1e-6)
        return self._q(y * weight)

    def _attention(self, x, valid, name, heads, key, value, causal):
        batch, length, _ = x.shape

        def project(part, width):
            return (
                self._linear(x, name + "." + part)
                .reshape(batch, length, heads, width)
                .transpose(0, 2, 1, 3)
            )

        q, k, v = project("q", key), project("k", key), project("v", value)
        allowed = np.broadcast_to(valid[:, None, None, :], (batch, heads, length, length)).copy()
        if causal:
            allowed &= np.tri(length, dtype=bool)[None, None]
        if self.integer:
            # Round sqrt(key) to a Q5 integer, then preserve Q5 score units.
            divisor = round(math.sqrt(key) * SCALE)
            scores = _sat(
                quant.div_round(
                    q.astype(np.int64) @ k.astype(np.int64).transpose(0, 1, 3, 2), divisor
                )
            )
            probabilities = quant.softmax(scores, allowed, scale=SCALE, table=self.exp_lut)
            values = cast(
                NDArray[np.int64], quant.div_round(probabilities @ v.astype(np.int64), SCALE)
            )
        else:
            scores = self._q(q @ k.transpose(0, 1, 3, 2) / math.sqrt(key))
            scores = np.where(allowed, scores, -1e30)
            exp = np.exp(scores - np.max(scores, axis=-1, keepdims=True))
            probabilities = self._q(exp / exp.sum(axis=-1, keepdims=True))
            values = probabilities @ v
        values = values.transpose(0, 2, 1, 3).reshape(batch, length, heads * value)
        return self._linear(values, name + ".out")

    def _layer(self, x, valid, prefix, heads, key, value, causal=False):
        attn = self._attention(x, valid, prefix + ".attention", heads, key, value, causal)
        x = self._norm(x + attn, prefix + ".norm1")
        hidden = np.maximum(0, self._linear(x, prefix + ".ff1"))
        x = self._norm(x + self._linear(hidden, prefix + ".ff2"), prefix + ".norm2")
        return x

    def _context(self, trits, prefix):
        table = self._weight(prefix + ".trit_embedding.weight").reshape(
            self.config["context_size"], 3, -1
        )
        return table[np.arange(self.config["context_size"])[None, :], trits + 1]

    def encode(self, prompt):
        prompt = _ids(prompt, "prompt")
        if prompt.ndim != 2 or prompt.shape[1] != self.config["enc_len"]:
            raise ValueError("prompt has wrong shape")
        if np.any(
            (prompt != tokenizer.PAD) & ((prompt < tokenizer.FIRST) | (prompt >= tokenizer.VOCAB))
        ):
            raise ValueError("invalid prompt token")
        trits = np.zeros((len(prompt), self.config["context_size"]), dtype=np.int8)
        for start in range(0, self.config["enc_len"], self.config["chunk_size"]):
            tokens = prompt[:, start : start + self.config["chunk_size"]]
            tokens = np.pad(tokens, ((0, 0), (0, self.config["chunk_size"] - tokens.shape[1])))
            active = np.any(tokens != tokenizer.PAD, axis=1)
            embeds = self._weight("encoder.token_embedding.weight")[tokens]
            x = np.concatenate((self._context(trits, "encoder"), embeds), axis=1)
            x = self._q(x + self._weight("encoder.position_embedding.weight")[None])
            valid = np.concatenate(
                (np.ones_like(trits, dtype=bool), tokens != tokenizer.PAD), axis=1
            )
            x = self._layer(
                x,
                valid,
                "encoder",
                self.config["enc_heads"],
                self.config["enc_key"],
                self.config["enc_value"],
            )
            if self.integer:
                pooled = quant.div_round(
                    x[:, : self.config["context_size"]].astype(np.int64).sum(axis=1),
                    self.config["context_size"],
                )
            else:
                pooled = x[:, : self.config["context_size"]].mean(axis=1)
            output = self._linear(pooled, "encoder.trit_projection")
            threshold = SCALE // 2 if self.integer else 0.5
            updated = np.where(output >= threshold, 1, np.where(output <= -threshold, -1, 0))
            trits = np.where(active[:, None], updated, trits).astype(np.int8)
        return trits

    def decode(self, trits, tokens):
        trits = np.asarray(trits)
        if trits.dtype.kind not in "iuf" or np.any(~np.isin(trits, (-1, 0, 1))):
            raise ValueError("invalid trits")
        trits, tokens = trits.astype(np.int64), _ids(tokens, "tokens")
        if tokens.ndim != 2 or not 1 <= tokens.shape[1] <= self.config["max_output"] + 1:
            raise ValueError("decoder input has wrong shape")
        if trits.shape != (tokens.shape[0], self.config["context_size"]) or np.any(
            (trits < -1) | (trits > 1)
        ):
            raise ValueError("invalid trits")
        if np.any((tokens < 0) | (tokens >= tokenizer.VOCAB)):
            raise ValueError("invalid decoder token")
        x = np.concatenate(
            (
                self._context(trits, "decoder"),
                self._weight("decoder.token_embedding.weight")[tokens],
            ),
            axis=1,
        )
        pos = self._weight("decoder.position_embedding.weight")[: x.shape[1]]
        x = self._q(x + pos[None])
        valid = np.concatenate((np.ones_like(trits, dtype=bool), tokens != tokenizer.PAD), axis=1)
        x = self._layer(
            x,
            valid,
            "decoder",
            self.config["dec_heads"],
            self.config["dec_key"],
            self.config["dec_value"],
            True,
        )
        out = self._linear(x[:, self.config["context_size"] :], "decoder.output").astype(
            np.float64 if not self.integer else np.int64
        )
        out[..., :2] = -1000000
        return out

    def generate(self, text):
        """Greedily generate at most max_output ASCII characters or EOS."""
        ids = tokenizer.encode(text, self.config["enc_len"])
        prompt = np.zeros((1, self.config["enc_len"]), dtype=np.int64)
        prompt[0, : len(ids)] = ids
        trits = self.encode(prompt)
        tokens = [tokenizer.BOS]
        generated = []
        for step in range(self.config["max_output"] + 1):
            nxt = int(np.argmax(self.decode(trits, np.asarray([tokens]))[0, -1]))
            if nxt == tokenizer.EOS:
                return tokenizer.decode(generated), True, trits[0].tolist()
            if step == self.config["max_output"]:
                break
            generated.append(nxt)
            tokens.append(nxt)
        return tokenizer.decode(generated), False, trits[0].tolist()
