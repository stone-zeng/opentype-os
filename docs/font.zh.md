# 字体构建与 OpenType 表

[`build.py`](../src/build.py) 用 Geist Mono 常规体显示终端文本，用粗体标记命令。两套源字体都采用每 em 1,000 单位、字符前进宽度 600 单位的度量。

单色版和彩色版共用同一套虚拟机、排版表（`GDEF`、带 `FeatureVariations` 的 `GSUB` v1.1、`GPOS`）和变体表（`fvar`、`STAT`、`gvar`，覆盖 `HIST`、`STEP`、`CURX`、`CURY` 与 `TIME`）。彩色版另有 `COLR` 和 `CPAL` 表。各特性和变体轴怎样配合，见[系统架构](architecture.zh.md)。

## GSUB 汇编器

[汇编器](../src/font/ot.py)用一个字符形集合表示一个字段。`single()` 更新值，`multi()` 展开或删除字符形，`chain()` 按上下文调用替换规则，`add()` 还接受 `LigatureSubst`、`ReverseChainSingleSubst` 等原始子表（[语言模型](llm.zh.md)用了不少这类子表）。

GDEF 把内部状态字符形归为标记（`GlyphClassDef = 3`），并用 `MarkGlyphSetsDef` 过滤集限定每个查找表能看到哪些状态字段。`rlig` 中的查找表定义主[执行流程](machine.zh.md)，`rvrn` 和 `rclt` 通过 `FeatureVariations` 承担重放与视频帧选择，`ss01`–`ss05` 实现调试视图，`calt` 构建 48 × 16 终端网格。重复执行的轮次（`replay()`、`repeat()`）即使共用物理查找表记录，也各有独立的查找表索引。

### 优化阶段与偏移限制

写入表数据前，`Assembler.install()` 依次执行四个优化阶段，以满足 OpenType 16 位偏移和 HarfBuzz 校验约束：

1. **`prune_lookups()`**：删除不可达的查找表，并把内容相同的嵌套 `SingleSubst`、`MultipleSubst` 和格式 3 `ChainContextSubst` 查找表合并成一条记录（压缩前后各执行一次）。
2. **`compact()`**：当静态分析证明所有调用方传入的字符形都落在目标查找表的定义域内时，把兼容的嵌套 `SingleSubst` 与 `MultipleSubst` 装箱合并，同时保持在 16 位子表载荷上限内。
3. **`pack_classes()`**：按覆盖集重叠边界切分格式 3 上下文查找表，将互不相交的规则段合并为格式 2 类子表 `ChainContextSubst`。
4. **`_share_replays()`**：为重复出现三次以上的多子表查找表套一层单子表分派器，把总子表引用数控制在 HarfBuzz 的 16,384 上限以内。

序列化时，[`PackedLookupList`](../src/font/packing.py) 会去掉重复的查找表记录，并按子表数量从多到少排列，以压缩头部占用。它把 8 字节的 `ExtensionSubst` 头尽量交错放进前 64 KiB 的 `Offset16` 窗口，子表体则通过 `ExtensionBodies` 用 32 位偏移引用；子表体按 64 KiB 分批，好让 fontTools 在同一批内复用 `Coverage`、`ClassDef` 和序列子表。

运行 `uv run python -m src.font.packing`，可以查看字符形、`post` v2 名称、ROM、GSUB 体积、查找表头部、扩展偏移和子表引用数的当前余量。

## 轮廓与颜色

[`outlines.py`](../src/font/outlines.py) 用可复用的字符形组件拼出文本，并把位图中水平相邻的像素合并成横条。缺字时，它给 `.notdef` 轮廓分配一个非零字符形 ID，避免触发字体回退。

[`color.py`](../src/font/color.py) 生成 COLR v0 图层，以及浅色和深色两套 CPAL 调色板。naiwa 视频用 COLR v1 渐变，同时保留 v0 平涂和单色轮廓作为回退。
