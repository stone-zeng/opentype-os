"""Train the font encoder on chunk states from a frozen integer Transformer."""

import argparse
import math
from dataclasses import fields
from pathlib import Path

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from src import ROOT
from src.llm.artifacts import sha256
from src.llm.compact import (
    ASCII_COUNT,
    CHUNK_SIZE,
    CONTEXT_SIZE,
    ENC_LEN,
    HEADS,
    POSITION_WEIGHTS,
    VALUE_DIM,
    CompactEncoder,
)
from src.llm.exact import ExactTransformer
from src.llm.tokenizer import FIRST
from src.llm.tools.export import write_npz
from src.llm.tools.train import batch_tensors, load_data, restore_artifact


def ste(raw, discrete):
    return discrete.detach() + (raw - raw.detach())


class Student(nn.Module):
    """Four 16-wide heads. All post-attention nonlinearities stay within a head."""

    positions: torch.Tensor

    def __init__(self, teacher):
        super().__init__()
        if (
            teacher.config.enc_heads,
            teacher.config.enc_dim,
            teacher.config.enc_key,
            teacher.config.enc_value,
            teacher.config.context_size,
            teacher.config.chunk_size,
            teacher.config.enc_len,
        ) != (4, 64, 16, 4, 6, 8, 35):
            raise ValueError("unsupported teacher encoder layout")
        self.embedding = nn.Parameter(
            torch.cat(
                (
                    teacher.encoder.token_embedding.weight[FIRST:],
                    teacher.encoder.trit_embedding.weight,
                )
            ).detach()
        )
        self.q = nn.Linear(64, 64, bias=False)
        self.k = nn.Linear(64, 64, bias=False)
        self.v = nn.Linear(64, 16, bias=False)
        self.out = nn.Parameter(torch.randn(HEADS, VALUE_DIM, 16) / 2)
        self.up = nn.Parameter(torch.randn(HEADS, 16, 64) / 4)
        self.down = nn.Parameter(torch.randn(HEADS, 64, 16) / 8)
        self.read = nn.Parameter(torch.randn(HEADS, 16, CONTEXT_SIZE) / 8)
        self.skip = nn.Linear(64, CONTEXT_SIZE)
        self.register_buffer("positions", torch.tensor(POSITION_WEIGHTS).float())

    def qkv(self):
        x = F.rms_norm(self.embedding, (64,))
        q = self.q(x[:ASCII_COUNT]).reshape(ASCII_COUNT, HEADS, 16)
        k = self.k(x).reshape(-1, HEADS, 16)
        v = self.v(x).reshape(-1, HEADS, VALUE_DIM)
        return q, k, ste(v.clamp(-1, 1), torch.where(v >= 0, 1.0, -1.0))

    def score(self, q, k):
        scores = (q * k).sum(-1) / (4 * math.log(2))
        return ste(scores.clamp(-1.5, 1.5), scores.round().clamp(-1, 1))

    def project(self, heads):
        x = torch.einsum("bha,har->bhr", heads, self.out)
        hidden = torch.einsum("bhr,hrf->bhf", F.rms_norm(x, (16,), eps=1e-6), self.up).relu()
        y = x + torch.einsum("bhf,hfr->bhr", hidden, self.down)
        return self.quantize(torch.einsum("bhr,hrc->bhc", y, self.read))

    @staticmethod
    def quantize(x):
        return ste(x.clamp(-2.5, 2.5), x.round().clamp(-2, 2))

    def forward(self, tokens, context):
        # PAD is -1. The final column is always the active query.
        q, k, v = self.qkv()
        keys = torch.cat((ASCII_COUNT + 3 * torch.arange(CONTEXT_SIZE) + 1 + context, tokens), 1)
        query = tokens[:, -1]
        scores = self.score(q[query, None], k[keys])
        weights = torch.exp2(scores + 1) * (keys >= 0).unsqueeze(-1)
        weights = torch.cat(
            (weights[:, :CONTEXT_SIZE], weights[:, CONTEXT_SIZE:] * self.positions), dim=1
        )
        mean = (weights.unsqueeze(-1) * v[keys]).sum(1) / weights.sum(1).unsqueeze(-1)
        heads = ste(mean * 2, (mean * 2 + 0.5).floor().clamp(-1, 1))
        return self.quantize(self.skip(self.embedding[query])) + self.project(heads).sum(dim=1)

    @torch.no_grad()
    def freeze(self):
        q, k, v = self.qkv()
        digits = (torch.arange(3**VALUE_DIM)[:, None] // (3 ** torch.arange(VALUE_DIM))) % 3 - 1
        tables = [
            self.score(q[:, None], k[None]),
            v,
            self.project(digits.float()[:, None].expand(-1, HEADS, -1)).transpose(0, 1),
            self.quantize(self.skip(self.embedding[:ASCII_COUNT])),
        ]
        return CompactEncoder(*(t.to(torch.int8).numpy() for t in tables))


@torch.no_grad()
def examples(teacher, rows):
    """The teacher sees each prefix, never the suffix or target response."""
    p = batch_tensors(rows, teacher.config, "cpu")[0]
    previous = torch.zeros(len(rows), CONTEXT_SIZE, dtype=torch.long)
    samples = []
    for start in range(0, ENC_LEN, CHUNK_SIZE):
        active = p[:, start] != 0
        if not active.any():
            break
        prefix = p[active].clone()
        prefix[:, start + CHUNK_SIZE :] = 0
        target = torch.cat([teacher.encode(batch).long() for batch in prefix.split(128)])
        chunk = F.pad(
            prefix[:, start : start + CHUNK_SIZE], (0, max(0, start + CHUNK_SIZE - ENC_LEN))
        )
        length = (chunk != 0).sum(1, keepdim=True)
        tokens = chunk.gather(1, (torch.arange(CHUNK_SIZE) + length) % CHUNK_SIZE)
        samples.append(((tokens - FIRST).clamp_min(-1), previous[active], target))
        previous[active] = target
    return tuple(torch.cat(parts) for parts in zip(*samples, strict=True)), previous


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=ROOT / "assets/llm")
    parser.add_argument("--output", type=Path, default=ROOT / "build/llm/encoder.npz")
    parser.add_argument("--checkpoint", type=Path, help="optionally save the best student weights")
    parser.add_argument("--epochs", type=int, default=100)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    if args.epochs < 1:
        parser.error("--epochs must be positive")
    # Small differences in reduction order can flip a quantized sign, then a whole chunk.
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    torch.manual_seed(args.seed)
    model, _ = restore_artifact(args.directory)
    teacher = ExactTransformer(model).eval()
    student = Student(model)
    data = load_data(args.directory, splits=("train", "validation"))
    train, _ = examples(teacher, data["train"])
    valid = data["validation"]
    _, targets = examples(teacher, valid)
    print("training chunk count", len(train[0]), flush=True)
    opt = torch.optim.AdamW(student.parameters(), lr=0.001)
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(opt, args.epochs)
    best = -1
    for epoch in range(1, args.epochs + 1):
        student.train()
        for indices in torch.randperm(len(train[0])).split(256):
            tokens, states, target = (x[indices] for x in train)
            out = student(tokens, states)
            loss = F.smooth_l1_loss(out, target.float() * 1.5)
            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(student.parameters(), 1.0)
            opt.step()
        schedule.step()
        if epoch % 5 == 0 or epoch in (1, args.epochs):
            student.eval()
            tables = student.freeze()
            actual = np.stack([tables.encode(r["prompt"]) for r in valid])
            matches = actual == targets.numpy()
            accuracy = matches.all(axis=1).mean()
            print("epoch", epoch, "trits", matches.mean(), "exact", accuracy, flush=True)
            if accuracy > best:
                best = accuracy
                args.output.parent.mkdir(parents=True, exist_ok=True)
                arrays = {field.name: getattr(tables, field.name) for field in fields(tables)}
                arrays.update(
                    version=np.array([1]),
                    teacher=np.array([sha256(args.directory / "model.npz")]),
                    epoch=np.array([epoch]),
                    seed=np.array([args.seed]),
                )
                write_npz(args.output, arrays)
                if args.checkpoint is not None:
                    args.checkpoint.parent.mkdir(parents=True, exist_ok=True)
                    torch.save(student.state_dict(), args.checkpoint)


if __name__ == "__main__":
    main()
