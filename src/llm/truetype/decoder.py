"""Compile the binary Transformer decoder to a bounded TrueType program."""

from itertools import batched

import numpy as np

from ...font.truetype.assembler import FontProgram, Function
from .. import tokenizer
from ..compact import (
    BOS_INDEX,
    CONTEXT_SIZE,
    DEC_HEADS,
    DEC_SOURCES,
    KEY_DIM,
    MAX_OUTPUT,
    READOUT_ROWS,
    CompactDecoder,
    history_weights,
)

BLOCK = 128


def _store_block(program):
    # Stack on entry: v127 ... v1 v0 address. Keep the address under each WS.
    with program.function("store_block", inputs=BLOCK + 1) as f:
        for _ in range(BLOCK - 1):
            f.op("DUP", "ROLL", "WS").push(1).op("ADD")
        f.op("SWAP", "WS")


def write_table(f: Function, base: int, table: np.ndarray):
    """Load one immutable table inside the glyph call, independent of earlier glyphs."""
    f.program.check_slot(base)
    f.program.check_slot(base + table.size - 1)
    for chunk in batched(table.ravel().tolist(), BLOCK):
        if len(chunk) == BLOCK:
            f.push(*reversed(chunk)).push(base).call("store_block")
        else:
            for i, value in enumerate(chunk):
                f.push(base + i, value).op("WS")
        base += len(chunk)


def _attention_tables(model, base):
    # Sixteen possible binary queries per head. Fuse K, exponent and V, leaving
    # source selection, relative weights, summing and quantization to runtime.
    bits = 1 << np.arange(KEY_DIM)
    queries = 2 * ((np.arange(1 << KEY_DIM)[:, None] & bits) > 0) - 1
    dots = np.einsum("qd,khd->hqk", queries, model.keys)
    terms = (1 << (2 + dots // 2)) * model.values.T[:, None, :]
    codes = (model.queries > 0) @ bits
    offsets = base + (np.arange(DEC_HEADS) * len(queries) + codes) * DEC_SOURCES
    return terms, offsets


def emit_decoder(p: FontProgram, model: CompactDecoder) -> None:
    """Emit a generate function accepting six trit IDs and writing 16 padded cells."""
    history = p.reserve("history", CONTEXT_SIZE + 1 + MAX_OUTPUT)
    query = p.reserve("query")
    cursor = p.reserve("cursor")
    row = p.reserve("row")
    terms = p.reserve("attention", DEC_HEADS * (1 << KEY_DIM) * DEC_SOURCES)
    scores, offsets = _attention_tables(model, terms)
    queries = p.reserve("queries", offsets.size)
    readout = p.reserve("readout", model.readout.size)
    _store_block(p)
    with p.function("weights") as f:
        write_table(f, terms, scores)
        write_table(f, queries, offsets)
        write_table(f, readout, model.readout - tokenizer.EOS)

    # Each prefix length specializes the same multiply-accumulate loop. No
    # runtime backwards jumps, and no attention to the blank suffix.
    for step in range(MAX_OUTPUT):
        with p.function(f"head_{step}", outputs=1) as f:
            f.push(0)
            for i, weight in enumerate(history_weights(step)):
                f.load(cursor).load(history + i).op("ADD", "RS")
                if weight != 1:
                    f.push(weight * 64).op("MUL")
                f.op("ADD")

    with p.function("generate", inputs=CONTEXT_SIZE) as f:
        for i in reversed(range(CONTEXT_SIZE)):
            f.store(history + i)
        bos = history + CONTEXT_SIZE
        f.push(bos, BOS_INDEX).op("WS")
        for i in range(MAX_OUTPUT):
            f.push(bos + 1 + i, BOS_INDEX + 1).op("WS")  # ASCII space
        f.call("weights")
        for step in range(MAX_OUTPUT):
            f.load(bos + step).push(BOS_INDEX).op("SUB").store(row)
            f.load(row).push(DEC_HEADS * 64).op("MUL")
            f.push(queries + step * READOUT_ROWS * DEC_HEADS).op("ADD").store(query)
            # Start with the residual token's FFN row, then add eight head bits.
            f.load(row).push((1 << DEC_HEADS) * 64).op("MUL").push(readout).op("ADD")
            for head in range(DEC_HEADS):
                f.load(query).push(head).op("ADD", "RS").store(cursor)
                f.call(f"head_{step}").push(0).op("GTEQ").push(64 << head).op("MUL", "ADD")
            f.op("RS").store(row)
            f.load(row).push(0).op("EQ").jump_if("done")
            f.load(row).push(BOS_INDEX).op("ADD").store(bos + step + 1)
        f.label("done")
