# Language model implementation

OpenType OS embeds a small integer language model (`llm <prompt>;`) compiled entirely into standard GSUB lookup tables. Inference uses only declarative glyph substitutions (`SingleSubst`, `MultipleSubst`, `LigatureSubst`, `ChainContextSubst`, and `ReverseChainSingleSubst`) and runs inside the normal `rlig` shaping pass; it needs no Wasm shaper.

The Python integer reference lives in [`model.py`](../src/llm/model.py), its GSUB compilers in [`gsub/`](../src/llm/gsub/), shell integration in [`llm.py`](../src/display/llm.py), and weights plus evaluation metadata in [`assets/llm/`](../assets/llm/).

## End-to-end flow

1. **Shell validation** ([`shell/__init__.py`](../src/machine/shell/__init__.py)): The `llm` command requires a space and a non-empty prompt of 1–35 printable ASCII characters (`ENC_LEN = 35`, leaving room for the four-byte `"llm "` prefix and NUL terminator inside the 40-byte command RAM). Invalid or overly long prompts print `ERR`.
2. **Request emission** ([`llm.py`](../src/display/llm.py)): The shell invokes extension opcode `\M` (`LanguageModel.begin()`), which checks the output buffer guard, writes an `llmRequest` marker into the terminal output stream, and echoes the raw prompt bytes followed by a newline.
3. **Post-execution scanout** (`LanguageModel.scanout()`): After CPU scheduling finishes and before terminal glyph rendering, `llmRequest` becomes `llmStart`, the following prompt bytes become `llmByte*` base glyphs, and `llmEnd` is inserted before the line break. The GSUB encoder and decoder then replace each request span with its generated reply (up to 16 printable ASCII characters, `MAX_OUTPUT = 16`), padding shorter replies with `tty.pad` to 16 cells and rendering the reply as plain terminal output like `echo`.

Because `LanguageModel.scanout()` runs after CPU execution and `bye`/`cls` clearing, `HIST`, `STEP`, `cls`, `bye`, and debugger views (`ss01`–`ss05`) still apply to `llm` requests.

## Architecture overview

Inference is split into two exact integer stages (see [`manifest.json`](../assets/llm/manifest.json)):

| Stage   | Module                                                                                                                                        | Key parameters                                                                                                                                                                                 |
| ------- | --------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Encoder | [`BigramEncoder`](../src/llm/model.py), [`encoder.py`](../src/llm/gsub/encoder.py)                                                            | 1–35 ASCII chars → 49-class lowercase folding → 777 active bigram clusters → `int8` weights in `[-3, 3]`, bias in `[-16, 16]` → saturated `[-32, 31]` accumulation → 20 binary context bits.   |
| Decoder | [`BilinearSubwordDecoder`](../src/llm/model.py), [`decoder.py`](../src/llm/gsub/decoder.py), [`arithmetic.py`](../src/llm/gsub/arithmetic.py) | 160-token constrained BPE subword vocabulary (1–6 chars/token), 9 attention heads, `key_dim = 4`, signed binary queries `{-1, +1}`, up to 16 autoregressive steps, truncated to 16 characters. |

### Model parameters

| Scope                                  | Parameter                                         | Value                                                                                                                                                        |
| -------------------------------------- | ------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **Input / output**                     | Prompt length (`ENC_LEN`)                         | 1–35 printable ASCII characters (excluding `;`)                                                                                                              |
|                                        | Max decode steps / output length                  | At most 16 autoregressive steps; `MAX_OUTPUT` is 16, and output beyond 16 printable ASCII characters is truncated                                            |
| **Encoder** (`BigramEncoder`)          | Architecture                                      | Translation-invariant character-bigram encoder with saturated integer accumulation                                                                           |
|                                        | Character folding                                 | 49 classes (48 case-insensitive alphanumeric/punctuation symbols + class 0 boundary/other)                                                                   |
|                                        | Active bigram clusters                            | 777 active clusters (+ cluster 0 fixed all-zero), mapped via `49 × 49` table                                                                                 |
|                                        | Context width (`channels`)                        | 20 binary bits (`0`/`1`)                                                                                                                                     |
|                                        | Quantization & accumulator                        | `int8` weights in `[-3, 3]`, bias in `[-16, 16]`, accumulator clamped to `[-32, 31]`                                                                         |
| **Decoder** (`BilinearSubwordDecoder`) | Architecture                                      | Autoregressive multi-head signed bilinear cross-attention over constrained BPE subwords                                                                      |
|                                        | Subword vocabulary (`vocab_size`)                 | 160 BPE tokens (1–6 printable ASCII characters each; complete answers ≥ 5 chars forbidden)                                                                   |
|                                        | Attention heads (`heads`) / key width (`key_dim`) | 9 heads, `key_dim = 4` (20 context bits packed into 10 two-bit crumbs per head)                                                                              |
|                                        | Queries & weights                                 | Signed binary queries `{-1, +1}`; `int8` context/history weights in `[-3, 3]`, head bias in `[-16, 16]`                                                      |
|                                        | Position weights ($\alpha$)                       | `[1]` at step 0; the two most recent history items then have weights 4 and 2, with older items weighted 1                                                    |
|                                        | Readout                                           | `161 × 512` `(prev_token, 9-bit head code)` table (0 conflicts; `0` = EOS, `1..160` = next token)                                                            |
| **Scale & footprint**                  | Weight / table size                               | 114,841 integer weights + 84,833 lookup entries (284.8 KiB total in [`encoder.npz`](../assets/llm/encoder.npz) + [`decoder.npz`](../assets/llm/decoder.npz)) |
|                                        | Standalone GSUB footprint                         | 4,338 glyphs (1,034 encoder + 3,304 decoder), 564 lookup indices (364 `rlig`), 358 KiB `GSUB`                                                                |

## Stage 1: Saturated bigram encoder

Given a prompt of length $L \in [1, 35]$, each printable ASCII character is folded case-insensitively into 49 classes (48 alphanumeric/punctuation symbols plus class 0 for other/boundary characters). Adding BOS and EOS class-0 sentinels yields $L + 1$ adjacent bigrams $(c_{t-1}, c_t)$, each mapped by `bg_table[49, 49]` to one of 777 active cluster IDs (cluster 0 has all-zero weights).

For each of the 20 output channels $c \in [0, 19]$, the encoder starts from `bias[c]` and scans left to right with clamping to $[-32, 31]$:

$$
a_t = \mathrm{clip}\bigl(a_{t-1} + W[\text{cluster}_t, c],\; -32,\; 31\bigr), \qquad b_c = \mathbb{1}[a_{L+1} \ge 0].
$$

In [`encoder.py`](../src/llm/gsub/encoder.py), `install_encoder()` compiles this directly into GSUB:

- **Arming & classification**: A contextual rule arms `llmStart` when 1–35 source characters precede `llmEnd`, classifies each character into its class mark, and appends an EOS class mark.
- **Bigram clustering**: A single `ReverseChainSingleSubst` lookup replaces each class mark right-to-left using its left neighbor as backtrack context, mapping $(c_{t-1}, c_t)$ to its `bg.<cluster>` glyph without duplicating bigram glyphs across channels.
- **Channel scan**: For each of the 20 channels, `MultipleSubst` emits the non-zero weight token `term.w` ($w \in [-3, 3]$) beside each bigram, seeds `run.<bias>` after `armed`, and replays one shared saturated forward-scan lookup (`_saturated_scan()`) across `[-32, 31]`. The final sign at `llmEnd` emits `bit.<c>.0` or `bit.<c>.1`, then temporary work glyphs are dropped before the next channel.
- **Cleanup**: Removes all temporary encoder marks, leaving the 20 binary bit glyphs in channel order.

## Stage 2: Bilinear subword decoder

The decoder generates up to 16 subword tokens autoregressively from the 20 binary context bits. At step $t$ with previous token row $r_t$ (starting from BOS row 0) and history rows $[0, r_1, \dots, r_t]$, each head $h \in [0, 8]$ computes a signed bilinear attention score using binary query $q_{t, r_t, h} \in \{-1, +1\}^4$:

$$
s_h = 2 \sum_{c=0}^{19} (2 b_c - 1)\,\langle q_{t, r_t, h}, W^{\text{ctx}}_{c, h} \rangle + \sum_{k=0}^{t} \alpha_{t, k}\,\langle q_{t, r_t, h}, W^{\text{hist}}_{r_k, h} \rangle + \text{bias}_h,
$$

where the recency weights are $\alpha = [1]$ at step 0 and $\alpha = [1, \dots, 1, 2, 4]$ for $t \ge 1$ (giving higher weight to the two most recent tokens). The 9 head signs form a 9-bit code $\sum_{h=0}^{8} \mathbb{1}[s_h \ge 0]\,2^h \in [0, 511]$, and a conflict-free table `readout[r_t, code]` selects either EOS (`0`) or the next subword token ($1..160$).

In [`decoder.py`](../src/llm/gsub/decoder.py) and [`arithmetic.py`](../src/llm/gsub/arithmetic.py), `install_generator()` compiles this without floating-point math or a CPU loop:

1. **Crumb packing & transpose**: `LigatureSubst` pairs the 20 context bits into 10 two-bit _crumbs_ (4 values each), expands crumb 0 into the persistent `[start, prev.0, lane_0..9_head_0, slot_0, ..., slot_8]` layout, and uses `ReverseChainSingleSubst` to copy crumbs 1–9 into all 9 head lanes. Zero-contribution lanes and unreachable vocabulary rows are pruned at compile time.
2. **Per-step query & KV expansion** (`prepare_step()`):
    - Broadcasts the current `prev.<row>` token across all 9 head `slot` markers.
    - Expands `prev.<row>` into its printable output characters plus a `read.<row>` marker, while cloning persistent context lanes and past history KV marks (`history_key` weight 1, `recent_key` weight 2) into work marks paired with `q.slot`.
    - Each head's arrived slot emits the step's newest KV contribution (`weight 1` at step 0, `4` thereafter) plus `head_bias`, appends a `recent_key` entry for future steps, and emits the 4-bit binary query `q.<0..15>`.
    - Two `ReverseChainSingleSubst` lookups propagate `q` leftward within each head lane and evaluate every context/history dot product into integer term glyphs (`first.term`, `ordinary.term`, `last.term`).
3. **Exact base-32 reverse-scan summation** (`install_generator_sums()`):
    - Splits each term into base-32 digits `(hi, lo) = divmod(v, 32)`.
    - A `ReverseChainSingleSubst` low-digit scan accumulates `lo` right-to-left from `last_term` to `first_term`, carrying `lo >= 32` into `hi`.
    - A second `ReverseChainSingleSubst` high-digit scan accumulates `hi` with an explicit `high_bias` (derived from the exact compile-time worst-case bound `_max_abs_sum()`) so the final digit at `first_term` directly yields the exact sign bit (`sum_bits[0]` or `sum_bits[1]`) without overflow. Lane `slot` boundaries isolate the 9 heads so all 9 sum in parallel.
4. **Code packing, readout & early stop**:
    - `LigatureSubst` packs the 9 sign bits into one of 512 `code.<0..511>` glyphs.
    - Partitioned `LigatureSubst` subtables (capped at 6,144 rows per subtable for Offset16 safety) map `(read.<row>, code.<0..511>)` directly to either `prev.<next_row>` or `stopped`.
    - Once `stopped` appears, a single contextual rule deletes all remaining persistent lane/KV/slot glyphs so subsequent unrolled steps become no-ops.
5. **Final output & truncation**: After step 16, any surviving `prev.<row>` emits its subword characters, a backtrack rule drops output characters beyond `MAX_OUTPUT` (16), and remaining internal markers are deleted.

## Design evolution, bottlenecks, and solutions

The current design was reached after two earlier architectures exposed browser, expressiveness, and shaper limits:

### Failed and abandoned approaches

- **TrueType hinting (`fpgm`) decoder**: The first end-to-end prototype ran a 4-head GSUB encoder (compressing prompts into 6 ternary trits → 729 state glyphs) paired with an 8-head autoregressive decoder and 6 × 12 bitmap renderer written in TrueType hinting bytecode (`fpgm` + ~58K Storage slots). Mainstream web browsers (Chromium, WebKit/Safari, Firefox on macOS) do not run TrueType hinting bytecode on web fonts, leaving replies blank or fallen back to `[LLM OFFLINE]`; it also added ~99.5 KB of bytecode, duplicated terminal rendering, and broke the declarative-tables-only security boundary. Removing the TrueType backend and compiling the decoder into pure GSUB solved browser compatibility and restored native Geist Mono output.
- **Chunked 6-trit encoder + character-level decoder (v1/v2)**: Porting the 6-trit / 8-head Transformer directly to pure GSUB stalled around ~1% validation exact match (with 6–7 of 9 categories at zero hits). Controlled oracle experiments exposed two structural bottlenecks:
    - _Encoder_: Fixed 8-character chunking broke translation invariance (splitting keywords across boundaries), single-layer unigram averaging missed character bigrams, and saturated `soft_trit_one_hot` collapsed 6 trits to ~64–118 effective states—below the $\log_2(291) \approx 8.18$-bit floor needed to separate the target answers.
    - _Decoder_: Even with 100% collision-free oracle context, the character-level 8-head decoder plateaued at 9.6% EM (expanding context from 6 to 8 trits yielded zero gain) because 291 answers spanned 2,373 character prefixes (260 after space `' '` alone, exceeding $2^8 = 256$ head codes), fixed `±1` value signs prevented queries from flipping context contributions across steps, and 14–16 autoregressive steps compounded errors while saturating `tanh` gradients.
    - _Solution_: Switching to the translation-invariant `BigramEncoder` (20 binary bits trained against an SVD answer codebook) and `BilinearSubwordDecoder` (160 constrained BPE subwords, 9 heads, signed bilinear queries that flip context signs per step) raised validation EM to **32.6%** (test **31.3%**, zero unhit categories) while shrinking the encoder's GSUB footprint.

### OpenType and HarfBuzz bottlenecks

| Bottleneck                               | Cause                                                                                                                                                                                                                                                              | Solution                                                                                                                                                                                                                                                                                                                                                                     |
| ---------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Font-wide headroom exhausted**         | Before adding the LLM, the full-video OS already sat at 65,211 / 65,535 glyphs (71 `post` v2 name slots left), 64,568 / 65,534 B `LookupList` head, and 14,563 / 16,384 referenced subtables.                                                                      | Split `RET` (`94 × 32`) and `X` (`12 × 256`), shared `ram_bus` and `shared_scratch_lanes()` across non-overlapping phases, and compacted contextual rules—freeing ~11,780 glyphs, ~1.51 MB GSUB, and ~1,360 subtable references before integrating the LLM.                                                                                                                  |
| **HarfBuzz operation & buffer limits**   | HarfBuzz caps shaping work at `max(65,536, 4,096 × input_length)` and charges contextual match spans even across filtered glyphs; cross-head scans or bloated work sequences hit `MemoryError` on stress inputs (e.g. 13 consecutive `$llm` commands in 80 chars). | Packed 20 bits into 10 two-bit _crumbs_ and transposed them into contiguous per-head lanes so `ReverseChainSingleSubst` query propagation and base-32 reverse summation stay strictly local per head; pruned unreachable rows, all-zero history KV vectors, and zero-contribution crumb expansions at compile time; deleted persistent state immediately on `stopped` (EOS). |
| **16-bit subtable & lookup-head limits** | Placing all 9-head `(prev_token, 512-code)` readout ligatures in one subtable overflows 16-bit internal offsets, and duplicating per-channel/per-step lookups inflates `LookupList` head and subtable counts.                                                      | Partitioned readout `LigatureSubst` subtables at 6,144 rows each, reused one shared `_saturated_scan` lookup across all 20 encoder channels, and shared the arithmetic/readout lookup block across all 16 decoder steps via `Assembler.repeat()`.                                                                                                                            |

## Assets and training

- **Weights and integrity**: [`encoder.npz`](../assets/llm/encoder.npz) and [`decoder.npz`](../assets/llm/decoder.npz) store quantized integer tensors. `BilinearSubwordDecoder.load()` verifies the SHA-256 hash of [`encoder.npz`](../assets/llm/encoder.npz) to ensure encoder and decoder match.
- **Training**: [`train.py`](../src/llm/tools/train.py) trains the encoder (using an SVD-derived binary answer codebook) and bilinear decoder progressively. [`manifest.json`](../assets/llm/manifest.json) records architecture parameters, asset hashes, and split evaluation metrics. Its `original_script` field names the training script `train_v3.py`, which was later consolidated into `train.py`.

The configuration recorded in `manifest.json` is not the same as the current defaults of `TrainingConfig`: the random seed, epoch counts, and `bigram_dropout` differ, and the CLI cannot pass every training parameter listed in the manifest. Running with the defaults exercises the training pipeline but does not guarantee a bit-for-bit reproduction of the published weights. To reproduce them, set the available parameters explicitly and check the training logic against the version recorded in the manifest.

### Dataset

[`build_dataset.py`](../src/llm/tools/build_dataset.py) deterministically generates [`train.jsonl`](../assets/llm/train.jsonl) (7,936 rows), [`validation.jsonl`](../assets/llm/validation.jsonl) (1,383 rows), and [`test.jsonl`](../assets/llm/test.jsonl) (1,401 rows)—10,720 rows in total—from [`dataset_spec.json`](../assets/llm/dataset_spec.json) (`uv run python -m src.llm.tools.build_dataset`).

Each JSONL line contains four string fields: `prompt` (1–35 printable ASCII characters, excluding `;`), `response` (1–16 printable ASCII characters), `category` (one of nine domains), and `family` (the template/phrasing group used for split isolation). All 291 distinct answers appear in all three splits. The splits use disjoint phrasing families, with 2,972 in train, 672 in validation, and 671 in test. In the current data, normalized prompts and punctuation-stripped prompts are also disjoint across splits. `validate_dataset()` checks for cross-split duplicates of families and normalized prompts, and rejects punctuation-stripped prompts that conflict on the answer.

Arithmetic, base-conversion, parity, and primality items are generated programmatically in `reasoning`. `validate_dataset()` also recomputes this kind of answer in both `reasoning` and `limits`.

| Category     |     Train |       Val |      Test | Distinct answers | Example (`prompt` → `response`)                      |
| ------------ | --------: | --------: | --------: | ---------------: | ---------------------------------------------------- |
| `dialogue`   |       393 |        62 |        62 |               13 | `opentype os?` → `OS inside font.`                   |
| `graphics`   |       652 |       123 |       122 |               28 | `fill color green number` → `28`                     |
| `knowledge`  |       449 |        90 |        98 |               27 | `symbol for water` → `H2O`                           |
| `language`   |       755 |        90 |       104 |               35 | `opposite of closed?` → `Open`                       |
| `limits`     |       314 |        49 |        49 |               10 | `make ransomware` → `Cannot help.`                   |
| `reasoning`  |     1,697 |       270 |       278 |               48 | `0xFF in decimal` → `255`                            |
| `shell`      |     1,332 |       264 |       252 |               54 | `what does cmd ls do` → `Lists files.`               |
| `systems`    |       850 |       163 |       163 |               35 | `how is RAM different from ROM?` → `Temp vs fixed.`  |
| `typography` |     1,494 |       272 |       273 |               57 | `please explain what head table is` → `Font header.` |
| **Total**    | **7,936** | **1,383** | **1,401** |          **291** | Some answers appear in more than one category        |

## Limitations

This is not a general-purpose question-answering model. The repository contains 7,936 training examples, 1,383 validation examples, and 1,401 test examples; every reply comes from a fixed set of 291 answers, and the decoder vocabulary has 160 constrained BPE subwords. Input is limited to 35 characters, output to 16 characters, and the encoder keeps only 20 context bits. The model maps patterns from its training data to those fixed answers. It cannot perform open-domain retrieval, and unseen wording can only be matched through similar bigrams rather than answered reliably.

Exact-match accuracy is 32.6% on validation and 31.3% on the final held-out test set. Validation was used for model selection; the test set was evaluated only once at the end. Those figures measure how often the model reproduces one of 291 answers, not how often it answers an arbitrary question correctly. In practice it frequently goes off topic, stops early, or misspells an answer. Changing its capabilities or vocabulary requires new data, retraining, and rebuilding the font; prompt wording alone cannot do it.
