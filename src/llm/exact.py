"""Integer-exact Q5 transformer forward with straight-through gradients on CPU."""

import math
from typing import Literal, overload

import torch
from torch import nn
from torch.nn import functional as F

from src.llm import quant
from src.llm.torch_model import Attention, Decoder, Encoder, QuantLinear, RMSNorm, TransformerModel

_SCALE = 32


def _round_div(n: torch.Tensor, d: torch.Tensor | int) -> torch.Tensor:
    q = torch.div(n, d, rounding_mode="floor")
    r = n - q * d
    return q + torch.where(n < 0, r > d // 2, r >= d - d // 2).to(torch.int64)


def _quantize(x: torch.Tensor) -> torch.Tensor:
    x = x.detach().to(torch.float64)
    if not bool(torch.isfinite(x).all()):
        raise ValueError("weights must be finite")
    return torch.clamp(torch.sign(x) * torch.floor(torch.abs(x) * _SCALE + 0.5), -127, 127).to(
        torch.int64
    )


def _ste(hard: torch.Tensor, soft: torch.Tensor) -> torch.Tensor:
    return hard.to(dtype=soft.dtype).detach() + (soft - soft.detach())


class ExactTransformer(nn.Module):
    """Wrap a CPU TransformerModel with reference-exact forward and surrogate gradients.

    Outputs use floating point Q5 units. The decoder masks PAD/BOS with a
    large finite negative number. The original model supplies STE gradients.
    """

    exp_lut: torch.Tensor
    isqrt_lut: torch.Tensor

    def __init__(self, model: TransformerModel) -> None:
        super().__init__()
        self.model = model
        self.config = model.config
        if self.config.vocab != 98:
            raise ValueError("exact mode requires vocab=98")
        # Int64 accumulators remain safe for all bounded Q5 activations.
        if (
            max(
                self.config.enc_dim,
                self.config.dec_dim,
                self.config.enc_ff,
                self.config.dec_ff,
                self.config.enc_key,
                self.config.dec_key,
                self.config.context_size,
                self.config.chunk_size,
                self.config.max_output,
                self.config.enc_heads * self.config.enc_key,
                self.config.enc_heads * self.config.enc_value,
                self.config.dec_heads * self.config.dec_key,
                self.config.dec_heads * self.config.dec_value,
                self.config.context_size + self.config.chunk_size,
                self.config.context_size + self.config.max_output + 1,
            )
            > 1_000_000
        ):
            raise ValueError("model dimension exceeds exact mode limit")
        self.register_buffer("exp_lut", torch.from_numpy(quant._EXP_LUT.copy()), persistent=False)
        self.register_buffer(
            "isqrt_lut",
            torch.tensor([math.isqrt(i) for i in range(64518)], dtype=torch.int64),
            persistent=False,
        )

    def _check_cpu(self, *tensors: torch.Tensor) -> None:
        if self.exp_lut.device.type != "cpu" or any(t.device.type != "cpu" for t in tensors):
            raise ValueError("exact mode requires CPU")
        if any(p.device.type != "cpu" for p in self.model.parameters()):
            raise ValueError("exact mode requires CPU")

    @staticmethod
    def _linear(x: torch.Tensor, layer: QuantLinear) -> torch.Tensor:
        # Q5 inputs and weights are within [-127, 127], and dimensions are
        # capped at 1,000,000. Every dot-product partial sum is therefore at
        # most 16,129,000,000 in magnitude, well below float64's exact integer
        # limit of 2**53. Converting the result back preserves the integer dot.
        weight = _quantize(layer.weight)
        product = (x.to(torch.float64) @ weight.T.to(torch.float64)).to(torch.int64)
        out = _round_div(product, _SCALE)
        if layer.bias is not None:
            out = out + _quantize(layer.bias)
        return out.clamp(-32768, 32767).clamp(-127, 127)

    def _norm(self, x: torch.Tensor, layer: RMSNorm) -> torch.Tensor:
        mean_square = torch.div(
            (x * x).sum(dim=-1, keepdim=True), x.shape[-1], rounding_mode="floor"
        )
        denominator = self.isqrt_lut[mean_square + 1]
        normalized = _round_div(x * _SCALE, denominator).clamp(-32768, 32767)
        return _round_div(normalized * _quantize(layer.weight), _SCALE).clamp(-127, 127)

    def _softmax(self, scores: torch.Tensor, valid: torch.Tensor) -> torch.Tensor:
        valid = valid.expand_as(scores)
        if not bool(valid.any(dim=-1).all()):
            raise ValueError("each row must have a valid score")
        maximum = (
            scores.masked_fill(~valid, torch.iinfo(torch.int64).min)
            .max(dim=-1, keepdim=True)
            .values
        )
        differences = (maximum - scores).clamp(0, 16 * _SCALE)
        indices = torch.div(differences * 256 + _SCALE // 2, _SCALE, rounding_mode="floor")
        weights = self.exp_lut[indices].masked_fill(~valid, 0)
        total = weights.sum(dim=-1, keepdim=True)
        numerator = weights * _SCALE
        shares = torch.div(numerator, total, rounding_mode="floor")
        remainders = (numerator % total).masked_fill(~valid, -1)
        extra = _SCALE - shares.sum(dim=-1, keepdim=True)
        order = torch.argsort(remainders, dim=-1, descending=True, stable=True)
        rank = torch.argsort(order, dim=-1, stable=True)
        return shares + ((rank < extra) & valid).to(torch.int64)

    def _attention(
        self, x: torch.Tensor, valid: torch.Tensor, layer: Attention, causal: bool
    ) -> torch.Tensor:
        batch, length, _ = x.shape

        def project(part: QuantLinear, width: int) -> torch.Tensor:
            return self._linear(x, part).reshape(batch, length, layer.heads, width).transpose(1, 2)

        q, k, v = (
            project(layer.q, layer.key),
            project(layer.k, layer.key),
            project(layer.v, layer.value),
        )
        allowed = valid[:, None, None, :]
        if causal:
            allowed = (
                allowed & torch.ones((length, length), dtype=torch.bool, device=x.device).tril()
            )
        divisor = round(math.sqrt(layer.key) * _SCALE)
        scores = _round_div(q @ k.transpose(-2, -1), divisor).clamp(-127, 127)
        probabilities = self._softmax(scores, allowed)
        values = _round_div(probabilities @ v, _SCALE)
        values = values.transpose(1, 2).reshape(batch, length, layer.heads * layer.value)
        return self._linear(values, layer.out)

    def _layer(
        self, x: torch.Tensor, valid: torch.Tensor, layer: Encoder | Decoder, causal: bool = False
    ) -> torch.Tensor:
        x = self._norm(x + self._attention(x, valid, layer.attention, causal), layer.norm1)
        hidden = self._linear(x, layer.ff1).clamp(min=0)
        return self._norm(x + self._linear(hidden, layer.ff2), layer.norm2)

    def _context(self, trits: torch.Tensor, embedding: nn.Embedding) -> torch.Tensor:
        table = _quantize(embedding.weight).reshape(self.config.context_size, 3, -1)
        return table[torch.arange(self.config.context_size)[None, :], trits + 1]

    def _encode(self, prompt: torch.Tensor) -> torch.Tensor:
        if prompt.ndim != 2 or prompt.shape[1] != self.config.enc_len:
            raise ValueError("prompt has wrong shape")
        if prompt.dtype not in (torch.int8, torch.int16, torch.int32, torch.int64, torch.uint8):
            raise ValueError("prompt must contain integers")
        if bool(((prompt != 0) & ((prompt < 3) | (prompt >= 98))).any()):
            raise ValueError("invalid prompt token")
        prompt = prompt.to(torch.int64)
        trits = torch.zeros((len(prompt), self.config.context_size), dtype=torch.int64)
        for start in range(0, self.config.enc_len, self.config.chunk_size):
            tokens = prompt[:, start : start + self.config.chunk_size]
            tokens = F.pad(tokens, (0, self.config.chunk_size - tokens.shape[1]))
            active = (tokens != 0).any(dim=1, keepdim=True)
            embeds = _quantize(self.model.encoder.token_embedding.weight)[tokens]
            x = torch.cat((self._context(trits, self.model.encoder.trit_embedding), embeds), dim=1)
            x = (x + _quantize(self.model.encoder.position_embedding.weight)[None]).clamp(-127, 127)
            valid = torch.cat((torch.ones_like(trits, dtype=torch.bool), tokens != 0), dim=1)
            x = self._layer(x, valid, self.model.encoder)
            pooled = _round_div(
                x[:, : self.config.context_size].sum(dim=1), self.config.context_size
            )
            output = self._linear(pooled, self.model.encoder.trit_projection)
            updated = torch.where(output >= 16, 1, torch.where(output <= -16, -1, 0))
            trits = torch.where(active, updated, trits)
        return trits

    def _decode(self, trits: torch.Tensor, tokens: torch.Tensor) -> torch.Tensor:
        if tokens.ndim != 2 or not 1 <= tokens.shape[1] <= self.config.max_output + 1:
            raise ValueError("decoder input has wrong shape")
        if tokens.dtype not in (torch.int8, torch.int16, torch.int32, torch.int64, torch.uint8):
            raise ValueError("tokens must contain integers")
        if trits.shape != (tokens.shape[0], self.config.context_size) or bool(
            ~torch.isin(trits, torch.tensor([-1, 0, 1], dtype=trits.dtype)).all()
        ):
            raise ValueError("invalid trits")
        if bool(((tokens < 0) | (tokens >= 98)).any()):
            raise ValueError("invalid decoder token")
        trits, tokens = trits.to(torch.int64), tokens.to(torch.int64)
        x = torch.cat(
            (
                self._context(trits, self.model.decoder.trit_embedding),
                _quantize(self.model.decoder.token_embedding.weight)[tokens],
            ),
            dim=1,
        )
        pos = _quantize(self.model.decoder.position_embedding.weight)[: x.shape[1]]
        x = (x + pos[None]).clamp(-127, 127)
        valid = torch.cat((torch.ones_like(trits, dtype=torch.bool), tokens != 0), dim=1)
        x = self._layer(x, valid, self.model.decoder, causal=True)
        logits = self._linear(x[:, self.config.context_size :], self.model.decoder.output)
        logits[..., :2] = -1000000
        return logits

    def encode(self, prompt: torch.Tensor) -> torch.Tensor:
        self._check_cpu(prompt)
        with torch.no_grad():
            hard = self._encode(prompt)
        if not torch.is_grad_enabled():
            return hard.to(dtype=self.model.encoder.token_embedding.weight.dtype)
        soft = self.model.encode(prompt.to(torch.int64))
        return _ste(hard, soft)

    def decode(self, trits: torch.Tensor, tokens: torch.Tensor) -> torch.Tensor:
        self._check_cpu(trits, tokens)
        with torch.no_grad():
            hard = self._decode(trits, tokens)
        if not torch.is_grad_enabled():
            return hard.to(dtype=self.model.decoder.output.weight.dtype) / _SCALE
        surrogate_trits = trits.to(dtype=self.model.decoder.trit_embedding.weight.dtype)
        soft = self.model.decode(surrogate_trits, tokens.to(torch.int64))
        return _ste(hard.to(soft.dtype) / _SCALE, soft)

    @overload
    def forward(
        self,
        prompt: torch.Tensor,
        decoder_input: torch.Tensor,
        return_trits: Literal[False] = False,
    ) -> torch.Tensor: ...

    @overload
    def forward(
        self, prompt: torch.Tensor, decoder_input: torch.Tensor, return_trits: Literal[True]
    ) -> tuple[torch.Tensor, torch.Tensor]: ...

    @overload
    def forward(
        self, prompt: torch.Tensor, decoder_input: torch.Tensor, return_trits: bool
    ) -> torch.Tensor | tuple[torch.Tensor, torch.Tensor]: ...

    def forward(
        self, prompt: torch.Tensor, decoder_input: torch.Tensor, return_trits: bool = False
    ) -> torch.Tensor | tuple[torch.Tensor, torch.Tensor]:
        self._check_cpu(prompt, decoder_input)
        with torch.no_grad():
            hard_trits = self._encode(prompt)
            hard_logits = self._decode(hard_trits, decoder_input)
        if not torch.is_grad_enabled():
            logits = hard_logits.to(dtype=self.model.decoder.output.weight.dtype) / _SCALE
            trits = hard_trits.to(dtype=self.model.encoder.token_embedding.weight.dtype)
            return (logits, trits) if return_trits else logits
        soft_logits, soft_trits = self.model(
            prompt.to(torch.int64), decoder_input.to(torch.int64), return_trits=True
        )
        logits = _ste(hard_logits.to(soft_logits.dtype) / _SCALE, soft_logits)
        trits = _ste(hard_trits, soft_trits)
        return (logits, trits) if return_trits else logits

    @torch.no_grad()
    def generate(self, prompt: torch.Tensor, max_new_tokens: int | None = None) -> torch.Tensor:
        limit = self.config.max_output if max_new_tokens is None else max_new_tokens
        if not isinstance(limit, int) or not 1 <= limit <= self.config.max_output:
            raise ValueError("max_new_tokens must be between 1 and max_output")
        trits = self.encode(prompt)
        tokens = torch.full((prompt.shape[0], 1), 1, dtype=torch.long, device=prompt.device)
        finished = torch.zeros(prompt.shape[0], dtype=torch.bool, device=prompt.device)
        generated = []
        for _ in range(limit + 1):
            next_token = self.decode(trits, tokens)[:, -1].argmax(dim=-1)
            next_token = torch.where(finished, torch.zeros_like(next_token), next_token)
            generated.append(next_token)
            finished = finished | (next_token == 2)
            if bool(finished.all()):
                break
            tokens = torch.cat((tokens, next_token[:, None]), dim=1)
        return torch.stack(generated, dim=1)
