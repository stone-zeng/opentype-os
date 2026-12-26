"""Trainable transformer with six ordered ternary context symbols.

Fake quantization uses a fixed 1/32 scale, symmetric [-127, 127] saturation
and round-to-nearest, ties away from zero. It models quantization during training; it
does not claim bit-exact equivalence with the integer reference or font code.
"""

import math
from dataclasses import dataclass
from typing import Literal, overload

import torch
from torch import nn
from torch.nn import functional as F

PAD, BOS, EOS = 0, 1, 2


@dataclass(frozen=True)
class TorchConfig:
    enc_len: int = 35
    chunk_size: int = 8
    enc_dim: int = 64
    enc_heads: int = 4
    enc_key: int = 16
    enc_value: int = 4
    enc_ff: int = 64
    context_size: int = 6
    dec_dim: int = 384
    dec_heads: int = 8
    dec_key: int = 4
    dec_value: int = 1
    dec_ff: int = 1536
    max_output: int = 16
    vocab: int = 98
    fake_quant: bool = True

    def __post_init__(self) -> None:
        for name, value in vars(self).items():
            if name != "fake_quant" and (not isinstance(value, int) or value <= 0):
                raise ValueError(f"{name} must be a positive integer")
        if self.vocab < 98:
            raise ValueError("vocab must include the 98 fixed token IDs")


def fake_quantize(x: torch.Tensor, enabled: bool = True) -> torch.Tensor:
    """Symmetric 8-bit fake quantization with a straight-through gradient."""
    if not enabled:
        return x
    quantized = torch.clamp(torch.sign(x) * torch.floor(torch.abs(x) * 32 + 0.5), -127, 127) / 32
    return x + (quantized - x).detach()


def ternary(x: torch.Tensor) -> torch.Tensor:
    """Threshold at +/-0.5, with a straight-through gradient."""
    discrete = torch.where(x >= 0.5, 1.0, torch.where(x <= -0.5, -1.0, 0.0))
    return x + (discrete - x).detach()


class QuantLinear(nn.Linear):
    def __init__(self, input_size: int, output_size: int, quant: bool, bias: bool = True) -> None:
        super().__init__(input_size, output_size, bias=bias)
        self.quant = quant

    def forward(self, input: torch.Tensor) -> torch.Tensor:
        return fake_quantize(
            F.linear(
                fake_quantize(input, self.quant),
                fake_quantize(self.weight, self.quant),
                self.bias,
            ),
            self.quant,
        )


class RMSNorm(nn.Module):
    def __init__(self, width: int, quant: bool) -> None:
        super().__init__()
        self.weight = nn.Parameter(torch.ones(width))
        self.quant = quant

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        y = x * torch.rsqrt(x.square().mean(dim=-1, keepdim=True) + 1e-6)
        return fake_quantize(y * fake_quantize(self.weight, self.quant), self.quant)


class Attention(nn.Module):
    def __init__(self, dim: int, heads: int, key: int, value: int, quant: bool) -> None:
        super().__init__()
        self.heads, self.key, self.value, self.quant = heads, key, value, quant
        self.q = QuantLinear(dim, heads * key, quant, bias=False)
        self.k = QuantLinear(dim, heads * key, quant, bias=False)
        self.v = QuantLinear(dim, heads * value, quant, bias=False)
        self.out = QuantLinear(heads * value, dim, quant, bias=False)

    def forward(self, x: torch.Tensor, valid: torch.Tensor, causal: bool = False) -> torch.Tensor:
        batch, length, _ = x.shape
        q = self.q(x).view(batch, length, self.heads, self.key).transpose(1, 2)
        k = self.k(x).view(batch, length, self.heads, self.key).transpose(1, 2)
        v = self.v(x).view(batch, length, self.heads, self.value).transpose(1, 2)
        scores = fake_quantize(q @ k.transpose(-2, -1) / math.sqrt(self.key), self.quant)
        allowed = valid[:, None, None, :]
        if causal:
            allowed = allowed & torch.ones(length, length, device=x.device, dtype=torch.bool).tril()
        scores = scores.masked_fill(~allowed, torch.finfo(scores.dtype).min)
        attention = fake_quantize(torch.softmax(scores, dim=-1), self.quant)
        values = (attention @ v).transpose(1, 2).reshape(batch, length, -1)
        return self.out(values)


def context_embeddings(embedding: nn.Embedding, trits: torch.Tensor, quant: bool) -> torch.Tensor:
    """Position-dependent trit embeddings with a gradient through the trits."""
    _, count = trits.shape
    values = torch.tensor([-1.0, 0.0, 1.0], device=trits.device, dtype=trits.dtype)
    soft = torch.softmax(-(trits.unsqueeze(-1) - values).square(), dim=-1)
    hard = F.one_hot((trits.detach().round().long() + 1).clamp(0, 2), 3).to(trits.dtype)
    selection = soft + (hard - soft).detach()
    table = fake_quantize(embedding.weight, quant).view(count, 3, -1)
    return torch.einsum("bpc,pcd->bpd", selection, table)


class Encoder(nn.Module):
    def __init__(self, c: TorchConfig) -> None:
        super().__init__()
        self.config = c
        self.token_embedding = nn.Embedding(c.vocab, c.enc_dim)
        self.trit_embedding = nn.Embedding(c.context_size * 3, c.enc_dim)
        self.position_embedding = nn.Embedding(c.context_size + c.chunk_size, c.enc_dim)
        self.attention = Attention(c.enc_dim, c.enc_heads, c.enc_key, c.enc_value, c.fake_quant)
        self.norm1, self.norm2 = RMSNorm(c.enc_dim, c.fake_quant), RMSNorm(c.enc_dim, c.fake_quant)
        self.ff1 = QuantLinear(c.enc_dim, c.enc_ff, c.fake_quant)
        self.ff2 = QuantLinear(c.enc_ff, c.enc_dim, c.fake_quant)
        self.trit_projection = QuantLinear(c.enc_dim, c.context_size, c.fake_quant)

    def forward(self, prompt: torch.Tensor) -> torch.Tensor:
        if prompt.ndim != 2 or prompt.shape[1] != self.config.enc_len:
            raise ValueError(f"prompt must have shape [batch, {self.config.enc_len}]")
        trits = self.token_embedding.weight.new_zeros(prompt.shape[0], self.config.context_size)
        for start in range(0, self.config.enc_len, self.config.chunk_size):
            tokens = prompt[:, start : start + self.config.chunk_size]
            if tokens.shape[1] < self.config.chunk_size:
                tokens = F.pad(tokens, (0, self.config.chunk_size - tokens.shape[1]), value=PAD)
            active = (tokens != PAD).any(dim=1, keepdim=True)
            embeds = F.embedding(
                tokens, fake_quantize(self.token_embedding.weight, self.config.fake_quant)
            )
            x = torch.cat(
                [context_embeddings(self.trit_embedding, trits, self.config.fake_quant), embeds],
                dim=1,
            )
            positions = fake_quantize(self.position_embedding.weight, self.config.fake_quant)
            x = fake_quantize(x + positions.unsqueeze(0), self.config.fake_quant)
            valid = torch.cat([torch.ones_like(trits, dtype=torch.bool), tokens != PAD], dim=1)
            x = self.norm1(x + self.attention(x, valid))
            x = self.norm2(x + self.ff2(F.relu(self.ff1(x))))
            # Context position pooling remains sensitive to the order of input positions.
            pooled = x[:, : self.config.context_size].mean(dim=1)
            updated = ternary(self.trit_projection(pooled))
            trits = torch.where(active, updated, trits)
        return trits


class Decoder(nn.Module):
    def __init__(self, c: TorchConfig) -> None:
        super().__init__()
        self.config = c
        self.token_embedding = nn.Embedding(c.vocab, c.dec_dim)
        self.trit_embedding = nn.Embedding(c.context_size * 3, c.dec_dim)
        self.position_embedding = nn.Embedding(c.context_size + c.max_output + 1, c.dec_dim)
        self.attention = Attention(c.dec_dim, c.dec_heads, c.dec_key, c.dec_value, c.fake_quant)
        self.norm1, self.norm2 = RMSNorm(c.dec_dim, c.fake_quant), RMSNorm(c.dec_dim, c.fake_quant)
        self.ff1 = QuantLinear(c.dec_dim, c.dec_ff, c.fake_quant)
        self.ff2 = QuantLinear(c.dec_ff, c.dec_dim, c.fake_quant)
        self.output = QuantLinear(c.dec_dim, c.vocab, c.fake_quant)

    def forward(self, trits: torch.Tensor, tokens: torch.Tensor) -> torch.Tensor:
        if tokens.ndim != 2 or not 1 <= tokens.shape[1] <= self.config.max_output + 1:
            raise ValueError("decoder input must be [batch, 1..max_output+1]")
        if trits.shape != (tokens.shape[0], self.config.context_size):
            raise ValueError("trits must be [batch, context_size]")
        embeds = F.embedding(
            tokens, fake_quantize(self.token_embedding.weight, self.config.fake_quant)
        )
        x = torch.cat(
            [context_embeddings(self.trit_embedding, trits, self.config.fake_quant), embeds], dim=1
        )
        x = fake_quantize(
            x
            + fake_quantize(
                self.position_embedding.weight[: x.shape[1]], self.config.fake_quant
            ).unsqueeze(0),
            self.config.fake_quant,
        )
        valid = torch.cat([torch.ones_like(trits, dtype=torch.bool), tokens != PAD], dim=1)
        x = self.norm1(x + self.attention(x, valid, causal=True))
        x = self.norm2(x + self.ff2(F.relu(self.ff1(x))))
        logits = self.output(x[:, self.config.context_size :])
        # PAD and BOS are input-only. Additional vocabulary slots are also invalid output.
        invalid = torch.zeros(self.config.vocab, dtype=torch.bool, device=logits.device)
        invalid[:2] = True
        invalid[98:] = True
        return logits.masked_fill(invalid, torch.finfo(logits.dtype).min)


class TransformerModel(nn.Module):
    def __init__(self, config: TorchConfig = TorchConfig()) -> None:
        super().__init__()
        self.config = config
        self.encoder, self.decoder = Encoder(config), Decoder(config)

    def encode(self, prompt: torch.Tensor) -> torch.Tensor:
        return self.encoder(prompt)

    def decode(self, trits: torch.Tensor, decoder_input: torch.Tensor) -> torch.Tensor:
        return self.decoder(trits, decoder_input)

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
        trits = self.encode(prompt)
        logits = self.decode(trits, decoder_input)
        return (logits, trits) if return_trits else logits

    @torch.no_grad()
    def generate(self, prompt: torch.Tensor, max_new_tokens: int | None = None) -> torch.Tensor:
        limit = self.config.max_output if max_new_tokens is None else max_new_tokens
        if not isinstance(limit, int) or not 1 <= limit <= self.config.max_output:
            raise ValueError("max_new_tokens must be between 1 and max_output")
        trits = self.encode(prompt)
        tokens = torch.full((prompt.shape[0], 1), BOS, dtype=torch.long, device=prompt.device)
        finished = torch.zeros(prompt.shape[0], dtype=torch.bool, device=prompt.device)
        generated = []
        for _ in range(limit + 1):
            next_token = self.decode(trits, tokens)[:, -1].argmax(dim=-1)
            next_token = torch.where(finished, torch.full_like(next_token, PAD), next_token)
            generated.append(next_token)
            finished = finished | (next_token == EOS)
            if finished.all():
                break
            tokens = torch.cat([tokens, next_token[:, None]], dim=1)
        return torch.stack(generated, dim=1)
