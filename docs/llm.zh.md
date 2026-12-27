# 内置语言模型

OpenType OS 内置了一个小型语言模型，用 `llm <prompt>;` 调用。模型完全编译成标准 GSUB 查找表，推理只用到声明式的字符形替换（`SingleSubst`、`MultipleSubst`、`LigatureSubst`、`ChainContextSubst` 和 `ReverseChainSingleSubst`），在常规 `rlig` 阶段运行，不需要 Wasm shaper。

Python 整数参考模型在 [`model.py`](../src/llm/model.py)，纯 GSUB 编译器在 [`gsub/`](../src/llm/gsub/)，shell 接入代码在 [`llm.py`](../src/display/llm.py)，模型权重和评估清单在 [`assets/llm/`](../assets/llm/)。

## 端到端流程

1. **Shell 校验**（[`shell/__init__.py`](../src/machine/shell/__init__.py)）：`llm` 命令后面要跟一个空格和 1–35 个可打印 ASCII 字符，作为提示词（`ENC_LEN = 35`）。这个长度由 40 字节的命令 RAM 决定：扣除 4 字节的 `"llm "` 前缀和末尾的 NUL，正好剩下 35 字节。空提示词或超长输入返回 `ERR`。
2. **写入请求标记**（[`llm.py`](../src/display/llm.py)）：Shell 调用扩展操作码 `\M`（`LanguageModel.begin()`），检查输出缓冲区是否还有位置，然后向输出流写入 `llmRequest` 标记，再原样回显提示词并换行。
3. **渲染时替换回复**（`LanguageModel.scanout()`）：CPU 调度结束、终端字符形渲染之前，`llmRequest` 转成 `llmStart`，后面的提示词转成 `llmByte*` 基础字符形，并在换行符前插入 `llmEnd`。随后 GSUB 编码器和解码器把这一段请求替换成生成的回复（最多 16 个可打印 ASCII 字符，`MAX_OUTPUT = 16`）；不足 16 格时用 `tty.pad` 补齐，颜色采用终端的 `text` 语义角色。

`LanguageModel.scanout()` 安排在 CPU 执行以及 `bye`/`cls` 清屏之后，所以 `HIST`、`STEP`、`cls`、`bye` 和 `ss01`–`ss05` 调试视图对 `llm` 请求同样有效。

## 整体结构

模型推理分两个阶段，全部使用整数运算，结构配置见 [`manifest.json`](../assets/llm/manifest.json)：

| 阶段 | 模块 | 核心参数 |
| --- | --- | --- |
| 编码器 | [`BigramEncoder`](../src/llm/model.py)、[`encoder.py`](../src/llm/gsub/encoder.py) | 1–35 个 ASCII 字符 → 不区分大小写地归入 49 类 → 777 个活跃二元组（bigram）簇 → `[-3, 3]` 范围内的 `int8` 权重与 `[-16, 16]` 偏置 → `[-32, 31]` 饱和累加 → 20 位二值上下文。 |
| 解码器 | [`BilinearSubwordDecoder`](../src/llm/model.py)、[`decoder.py`](../src/llm/gsub/decoder.py)、[`arithmetic.py`](../src/llm/gsub/arithmetic.py) | 160 个长度 1–6 字符的受限 BPE 子词、9 个注意力头、`key_dim = 4`、符号二值查询 `{-1, +1}`、最多 16 步自回归生成，输出截断至 16 个字符。 |

### 模型参数

| 范围 | 参数 | 取值与说明 |
| --- | --- | --- |
| **输入 / 输出** | 提示词长度（`ENC_LEN`） | 1–35 个可打印 ASCII 字符，不能包含 `;` |
| | 最大解码步数 / 输出长度 | 最多 16 步；`MAX_OUTPUT` 为 16，超出 16 个可打印 ASCII 字符的部分会被截掉 |
| **编码器**（`BigramEncoder`） | 架构 | 对位置不敏感的字符二元组编码器，对整数前缀和做饱和累加 |
| | 字符分类 | 共 49 类：48 个类别覆盖字母、数字和标点，其中字母不区分大小写；0 类留给边界和其他字符 |
| | 活跃二元组簇 | 777 个活跃簇，另有固定全零的 `0` 号簇；通过 `49 × 49` 的 `bg_table` 查找 |
| | 上下文位宽（`channels`） | 20 个二值通道，取值为 `0` 或 `1` |
| | 权重与累加范围 | 权重为 `int8`，取值 `[-3, 3]`；偏置取值 `[-16, 16]`；每步累加后截断到 `[-32, 31]` |
| **解码器**（`BilinearSubwordDecoder`） | 架构 | 在受限 BPE 子词表上自回归生成，用多头双线性交叉注意力打分 |
| | 子词表（`vocab_size`） | 160 个 BPE 子词，每个子词含 1–6 个可打印 ASCII 字符；长度不小于 5 的完整答案不会合并成一个子词 |
| | 注意力头数（`heads`）/ 键维度（`key_dim`） | 9 个头，`key_dim = 4`；20 位上下文按每 2 位一组打包成 10 个 crumb，再转置到各头 |
| | 查询与权重范围 | 查询取值为 `{-1, +1}`；上下文和历史权重为 `int8`，取值 `[-3, 3]`；头偏置取值 `[-16, 16]` |
| | 历史位置权重（$\alpha$） | 第 0 步为 `[1]`；此后最近两项分别为 4 和 2，更早的项为 1 |
| | 读出表 | `161 × 512` 的 `(上一词元, 9 位头编码)` 查表，无冲突；`0` 表示 EOS，`1–160` 表示下一个子词 |
| **规模与体积** | 权重与查表项 | 114,841 个整数权重、84,833 个查表项；[`encoder.npz`](../assets/llm/encoder.npz) 与 [`decoder.npz`](../assets/llm/decoder.npz) 共 284.8 KiB |
| | 单独编译时的 GSUB 占用 | 4,338 个字符形（编码器 1,034，解码器 3,304）；564 个查找表索引，其中 364 个来自 `rlig`；`GSUB` 表 358 KiB |

## 阶段一：饱和二元组编码器

长度 $L \in [1, 35]$ 的提示词中，每个可打印 ASCII 字符都不区分大小写地归入 49 类之一：48 个字母、数字或标点类别，外加一个表示其他字符和边界的 0 类。在首尾各补一个类别 0 哨兵，就得到 $L + 1$ 个相邻二元组 $(c_{t-1}, c_t)$，再由 `bg_table[49, 49]` 映射成 777 个活跃簇编号（0 号簇的权重全为零）。

对 20 个输出通道 $c \in [0, 19]$ 各自从 `bias[c]` 出发，自左向右执行截断在 $[-32, 31]$ 内的饱和累加：

$$
a_t = \mathrm{clip}\bigl(a_{t-1} + W[\text{cluster}_t, c],\; -32,\; 31\bigr), \qquad b_c = \mathbb{1}[a_{L+1} \ge 0].
$$

[`encoder.py`](../src/llm/gsub/encoder.py) 中的 `install_encoder()` 将上述计算直接编译为 GSUB 查找表：

- **激活与分类**：如果 `llmStart` 后面紧跟 1–35 个源字符和 `llmEnd`，上下文规则会把它转成 `armed`，把每个源字符换成类别标记，并在末尾追加 EOS 类别标记。
- **二元组聚类**：一条 `ReverseChainSingleSubst` 查找表从右向左扫描，以左侧邻居为回溯上下文，直接把 $(c_{t-1}, c_t)$ 换成 `bg.<cluster>`，这样不必给每个通道各复制一套二元组字符形。
- **逐通道扫描**：对每个通道，`MultipleSubst` 在非零权重的二元组旁展开权重项 `term.w`（$w \in [-3, 3]$），在 `armed` 后放入初始偏置状态 `run.<bias>`，再重放共用的饱和前向扫描查找表（`_saturated_scan()`），完成 `[-32, 31]` 内的前缀累加。到达 `llmEnd` 时，按当前符号输出 `bit.<c>.0` 或 `bit.<c>.1`，随即清掉临时字符形，进入下一通道。
- **收尾清理**：删除编码器的全部临时标记，按通道顺序留下 20 个比特字符形。

## 阶段二：双线性子词解码器

解码器根据 20 位上下文比特自回归生成最多 16 个子词。第 $t$ 步已知上一词元的行号 $r_t$（初始是 BOS 行 0）和历史序列 $[0, r_1, \dots, r_t]$，每个注意力头 $h \in [0, 8]$ 用二值查询向量 $q_{t, r_t, h} \in \{-1, +1\}^4$ 计算有符号的双线性注意力分数：

$$
s_h = 2 \sum_{c=0}^{19} (2 b_c - 1)\,\langle q_{t, r_t, h}, W^{\text{ctx}}_{c, h} \rangle + \sum_{k=0}^{t} \alpha_{t, k}\,\langle q_{t, r_t, h}, W^{\text{hist}}_{r_k, h} \rangle + \text{bias}_h,
$$

位置权重 $\alpha$ 在第 0 步为 $[1]$；之后最近一个历史项权重为 4，前一项为 2，更早的为 1，即 $\alpha = [1, \dots, 1, 2, 4]$。9 个头的符号位拼成 9 位编码 $\sum_{h=0}^{8} \mathbb{1}[s_h \ge 0]\,2^h \in [0, 511]$，再查无冲突的读出表 `readout[r_t, code]`，选出结束符（`0`）或下一个子词（$1..160$）。

[`decoder.py`](../src/llm/gsub/decoder.py) 和 [`arithmetic.py`](../src/llm/gsub/arithmetic.py) 中的 `install_generator()` 把上述过程编成查找表，全程不需要浮点运算，也没有 CPU 循环：

1. **两比特打包与转置**：`LigatureSubst` 把 20 个上下文比特两两合并成 10 个 2-bit 的 *crumb*（每个有 4 种取值）；第 0 组展开成常驻布局 `[start, prev.0, lane_0..9_head_0, slot_0, ..., slot_8]`，其余 9 组再由 `ReverseChainSingleSubst` 复制到 9 个注意力头通道。编译时会自动删掉零贡献通道和不可达的词表行。
2. **单步查询与 KV 展开**（`prepare_step()`）：
   - 把当前的 `prev.<row>` 广播到 9 个头的 `slot` 槽位。
   - 把 `prev.<row>` 展开成对应的可打印输出字符和 `read.<row>` 标记，同时把常驻上下文通道与历史 KV 标记（普通历史 `history_key` 权重 1，次近历史 `recent_key` 权重 2）复制成带 `q.slot` 的工作标记。
   - 各头就位的槽位放出本步最新的 KV 贡献（第 0 步权重 1，之后权重 4）加上 `head_bias`，再追加供后续步骤使用的 `recent_key`，放出 4 位查询编码 `q.<0..15>`。
   - 两条 `ReverseChainSingleSubst` 查找表在各头通道内向左传播 `q`，把每一项的上下文和历史内积算成整数项字符形（`first.term`、`ordinary.term`、`last.term`）。
3. **32 进制逆向扫描求和**（`install_generator_sums()`）：
   - 把每个整数项拆成 32 进制的高位和低位 `(hi, lo) = divmod(v, 32)`。
   - 第一趟 `ReverseChainSingleSubst` 从右向左（从 `last_term` 到 `first_term`）累加低位 `lo`，并把 `lo >= 32` 产生的进位加到 `hi` 上。
   - 第二趟 `ReverseChainSingleSubst` 带着编译期用精确上界 `_max_abs_sum()` 算出的 `high_bias` 累加高位 `hi`，结果到达 `first_term` 时不会溢出，可直接得到准确符号位（`sum_bits[0]` 或 `sum_bits[1]`）。`slot` 边界把 9 个通道隔开，让 9 个头可以并行求和。
4. **编码打包、读出与提前结束**：
   - `LigatureSubst` 把 9 个符号位合成 512 种 `code.<0..511>` 字符形之一。
   - 读出用的 `LigatureSubst` 按每子表最多 6,144 行分块，以保证内部 16 位偏移不越界；它把 `(read.<row>, code.<0..511>)` 直接映射为 `prev.<next_row>` 或 `stopped`。
   - 一旦生成 `stopped`，上下文规则会清掉全部常驻通道、KV 和槽位字符形；后面的轮次没有可匹配的状态，也就不再继续计算。
5. **输出与截断**：走完第 16 步后，留存的 `prev.<row>` 展开成对应的子词字符；回溯规则丢掉超过 `MAX_OUTPUT`（16 字符）的部分，最后删除其余内部标记。

## 设计背景与工程约束

当前方案是在前两版先后遇到浏览器兼容性、模型表达能力和 shaping 引擎预算问题后重新设计的。

### 已放弃的方案

- **TrueType hinting（`fpgm`）解码器**：第一版端到端原型用 4 头 GSUB 编码器把提示压成 6 个三值 trit（729 个状态字符形），再由 TrueType 字节码（`fpgm` 加约 5.8 万个 Storage 槽）完成 8 头自回归解码和 6 × 12 点阵绘制。问题在于，macOS 上的 Chromium、WebKit/Safari 和 Firefox 渲染网页字体时都不执行 TrueType hinting 字节码，回复因此显示不出来，只能退化成 `[LLM OFFLINE]`。这套方案还多出约 99.5 KB 字节码，重复实现了一遍终端绘制，也破坏了“只用声明式排版表、不含字节码”的安全边界。最后 TrueType 后端被整体移除，自回归解码全部迁到纯 GSUB，直接输出 Geist Mono 的原生终端字符。
- **固定分块 6-trit 编码器 + 字符级解码器（v1/v2）**：把 6-trit、8 头的 Transformer 直接搬进纯 GSUB 后，验证集整句精确匹配率（EM）长期停留在 1% 左右，9 个类别里有 6–7 类完全没有命中。用无碰撞的理想上下文（Oracle）作为上界来对照，可以找到编码器和解码器各自的结构性原因：
  - *编码器*：按 8 个字符硬性分块破坏了平移不变性，关键词会被切到不同的块里；块内只有一层对单字符加权平均，缺少组合二元组的能力；`soft_trit_one_hot` 梯度饱和后，6 个 trit 只剩约 64–118 个有效状态，低于区分 291 种答案所需的 $\log_2(291) \approx 8.18$ 比特。
  - *解码器*：即使输入 100% 无碰撞的完美 Oracle 上下文，旧的字符级 8 头解码器整句 EM 上限也只有 9.6%，把上下文从 6 trit 扩到 8 trit 也没有任何提升。原因是 291 条答案按字符展开后有 2,373 个前缀，仅空格 `' '` 后面就有 260 种，超过 8 个头的 $2^8 = 256$ 上限；固定的 `±1` 值向量让查询无法在每一步翻转上下文贡献的符号；而 14–16 步的字符级生成会不断累积误差，`tanh` 梯度也会饱和。
  - *改法*：改用平移不变的 `BigramEncoder`（20 位二值语义码，用 SVD 答案码本训练）和 `BilinearSubwordDecoder`（160 个受限 BPE 子词、9 个头、查询可按步翻转上下文符号）。验证集 EM 提升到 **32.6%**，测试集为 **31.3%**，9 个类别都有命中；编码器占用的 GSUB 空间还比旧方案小。

### OpenType 与 HarfBuzz 工程瓶颈

| 瓶颈 | 成因 | 解决方案 |
| --- | --- | --- |
| **字体容量接近上限** | 接入 LLM 前，包含完整视频的 OS 已占用 65,211 / 65,535 个字符形（`post` v2 只剩 71 个名称槽）、64,568 / 65,534 B 的 `LookupList` 头部和 14,563 / 16,384 个子表引用。 | 把 `RET` 拆成 `94 × 32`、`X` 拆成 `12 × 256`，在不同阶段复用 `ram_bus` 和 `shared_scratch_lanes()`，并压缩上下文规则。接入 LLM 前，这些改动共腾出约 11,780 个字符形、1.51 MB GSUB 空间和 1,360 个子表引用。 |
| **HarfBuzz 操作量与缓冲区上限** | HarfBuzz 的默认操作预算是 `max(65,536, 4,096 × 原输入长度)`，上下文匹配跨过的字符形就算被过滤掉，也会计入开销。跨头扫描或多余的工作字符形，在压力输入下可能触发 `MemoryError`，例如 80 个字符内连续放 13 条 `$llm`。 | 把 20 个比特打包成 10 个 2-bit *crumb*，再转置成按头连续排布的通道，让 `ReverseChainSingleSubst` 的查询传播和 32 进制逆向求和都只发生在各自的头内。编译时删掉不可达的词表行、全零的历史 KV 向量和零贡献的 crumb 展开；遇到 `stopped`（EOS）就立刻删除常驻状态。 |
| **16 位子表与查找表头部限制** | 9 个头共用的读出表每行有 512 种编码，如果把所有 `(prev_token, code)` 连字都放进一个子表，内部偏移会超出 16 位；按通道或按步复制查找表，又会让 `LookupList` 头部和子表引用数超限。 | 把读出用的 `LigatureSubst` 按每子表 6,144 行分块；编码器的 20 个通道共用同一条 `_saturated_scan` 查找表；解码器的 16 步则通过 `Assembler.repeat()` 共用同一套算术和读出查找表。 |

## 权重资产与训练

- **权重与完整性校验**：[`encoder.npz`](../assets/llm/encoder.npz) 和 [`decoder.npz`](../assets/llm/decoder.npz) 存的是量化后的整数张量。`BilinearSubwordDecoder.load()` 会校验 [`encoder.npz`](../assets/llm/encoder.npz) 的 SHA-256 哈希，确认两份权重属于同一版本。
- **训练**：[`train.py`](../src/llm/tools/train.py) 先用由 SVD 派生的二值答案码本训练编码器，再训练双线性解码器。[`manifest.json`](../assets/llm/manifest.json) 记录架构参数、资产文件哈希和各数据划分的评估结果。清单里的 `original_script` 记的是训练时的脚本名 `train_v3.py`，该脚本后来并入了 `train.py`。

需要注意，`manifest.json` 记录的是导出发布权重时使用的配置，而当前 `TrainingConfig` 的默认值并不相同，例如 `seed`、`enc_epochs`/`dec_epochs` 和 `bigram_dropout`；命令行也不能传入清单里的全部训练参数。直接按默认参数运行只能走通训练流程，无法保证逐位复现随仓库发布的权重。真要复现，应先按清单显式设置可用参数，并核对对应版本的训练逻辑。

### 数据集

[`build_dataset.py`](../src/llm/tools/build_dataset.py) 以 [`dataset_spec.json`](../assets/llm/dataset_spec.json) 为输入，按固定规则生成 [`train.jsonl`](../assets/llm/train.jsonl)（7,936 条）、[`validation.jsonl`](../assets/llm/validation.jsonl)（1,383 条）和 [`test.jsonl`](../assets/llm/test.jsonl)（1,401 条），共 10,720 条样本。重复运行 `uv run python -m src.llm.tools.build_dataset` 会生成相同的数据。

每行 JSONL 包含四个字符串字段：`prompt`（1–35 个可打印 ASCII 字符，不含 `;`）、`response`（1–16 个可打印 ASCII 字符）、`category`（9 个类别之一）和 `family`（用来隔离数据划分的表达模板族）。291 条答案在三个划分中都有出现；三个划分的表达族互不重叠，分别有 2,972、672 和 671 个。规范化后的提示词和去掉标点后的提示词同样没有跨划分重复。`validate_dataset()` 会检查表达族和规范化提示词是否跨划分重复，并拦截去标点提示词中的答案冲突。

`reasoning` 中的算术、进制转换、奇偶和素数题由程序生成；`validate_dataset()` 还会对 `reasoning` 和 `limits` 中的这类题重新验算。

| 类别 | 训练集 | 验证集 | 测试集 | 不同答案数 | 示例（`prompt` → `response`） |
| --- | ---: | ---: | ---: | ---: | --- |
| `dialogue` | 393 | 62 | 62 | 13 | `opentype os?` → `OS inside font.` |
| `graphics` | 652 | 123 | 122 | 28 | `fill color green number` → `28` |
| `knowledge` | 449 | 90 | 98 | 27 | `symbol for water` → `H2O` |
| `language` | 755 | 90 | 104 | 35 | `opposite of closed?` → `Open` |
| `limits` | 314 | 49 | 49 | 10 | `make ransomware` → `Cannot help.` |
| `reasoning` | 1,697 | 270 | 278 | 48 | `0xFF in decimal` → `255` |
| `shell` | 1,332 | 264 | 252 | 54 | `what does cmd ls do` → `Lists files.` |
| `systems` | 850 | 163 | 163 | 35 | `how is RAM different from ROM?` → `Temp vs fixed.` |
| `typography` | 1,494 | 272 | 273 | 57 | `please explain what head table is` → `Font header.` |
| **合计** | **7,936** | **1,383** | **1,401** | **291** | 部分答案会被多个类别复用 |

## 能力边界

这个模型不是通用问答模型。仓库里的训练集有 7,936 条样本，验证集 1,383 条，测试集 1,401 条；所有样本的回复都来自 291 条固定答案，解码器的子词表也只有 160 个 BPE 子词。输入最多 35 个字符，输出最多 16 个字符，编码器最终只保留 20 位上下文。它能做的是根据训练数据把有限模式映射到固定答案，无法进行开放域知识检索；遇到没见过的说法，也只能凭相近的二元组模式猜测，不能可靠作答。

按逐字完全一致计算，验证集精确匹配率为 32.6%，最终留出的测试集为 31.3%。验证集参与了模型选择，测试集只在最后评估一次。这个数字只说明模型复现 291 条答案的能力，不代表它对任意问题的正确率；实际使用时经常会答非所问、提前结束或拼错。要修改能力或词汇范围，必须重新准备数据、训练权重并重建字体，不能靠改提示词解决。
