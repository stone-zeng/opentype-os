# 字体构建与 OpenType 表

[`build.py`](../src/build.py) 用 Geist Mono 常规体显示终端文本，用粗体标记命令。两套源字体都采用每 em 1,000 单位、字符前进宽度 600 单位的度量。

单色版和彩色版共用同一套虚拟机、排版表（`GDEF`、带 `FeatureVariations` 的 `GSUB` v1.1、`GPOS`）和变体表（`fvar`、`STAT`、`gvar`，覆盖 `HIST`、`STEP`、`CURX`、`CURY` 与 `TIME`）。彩色版另有 `COLR` 和 `CPAL` 表。各特性和变体轴怎样配合，见[系统架构](architecture.zh.md)。

## GSUB 汇编器

[汇编器](../src/font/ot.py)用一个字符形集合表示一个字段。`single()` 更新值，`multi()` 展开或删除字符形，`chain()` 按上下文调用替换规则，`add()` 还接受 `LigatureSubst`、`ReverseChainSingleSubst` 等原始子表（[语言模型](llm.zh.md)用了不少这类子表）。

GDEF 把内部状态字符形归为标记（`GlyphClassDef = 3`），并用 `MarkGlyphSetsDef` 过滤集限定每个查找表能看到哪些状态字段。`rlig` 中的查找表定义主[执行流程](machine.zh.md)，`rvrn` 和 `rclt` 通过 `FeatureVariations` 承担重放与视频帧选择，`ss01`–`ss05` 实现调试视图，`calt` 构建 32 × 24 终端网格，`ss11`–`ss13` 提供正交的响应式布局覆写（`ss11` 跨 GSUB/GPOS 实现图形置顶、GSUB `ss12` 16 行精简、GSUB `ss13` 48 列加宽）。重复执行的轮次（`replay()`、`repeat()`）即使共用物理查找表记录，也各有独立的查找表索引。

### 优化阶段与偏移限制

写入表数据前，`Assembler.install()` 依次执行四个优化阶段，以满足 OpenType 16 位偏移和 HarfBuzz 校验约束：

1. **`prune_lookups()`**：删除不可达的查找表，并把内容相同的嵌套 `SingleSubst`、`MultipleSubst` 和格式 3 `ChainContextSubst` 查找表合并成一条记录（压缩前后各执行一次）。
2. **`compact()`** 在 16 位子表载荷上限内合并兼容的嵌套 `SingleSubst` 和 `MultipleSubst` 操作。它记录每个调用方需要保持未映射的输入字符形，遇到输入不确定的操作则保留独立记录。
3. **`pack_classes()`**：按覆盖集重叠边界切分格式 3 上下文查找表，将互不相交的规则段合并为格式 2 类子表 `ChainContextSubst`。
4. **`_share_replays()`**：为重复出现三次以上的多子表查找表套一层单子表分派器，把总子表引用数控制在 HarfBuzz 的 16,384 上限以内。

序列化时，[`PackedLookupList`](../src/font/packing.py) 去掉重复记录，按记录大小升序排列，最后一条记录只需起点落在前 64 KiB 内。独用的 8 字节 `ExtensionSubst` 头填入记录间的空余空间，共用的头按首次引用顺序排在所有记录之后。扩展头用 32 位偏移指向子表体。`ExtensionBodies` 按 64 KiB 分批编码，让 fontTools 在同一批内复用覆盖表、类定义表和序列表。

运行 `uv run python -m src.font.packing`，可以查看字符形、`post` v2 名称、ROM、GSUB 体积、查找表头部、扩展偏移和子表引用数的当前余量。

## 轮廓与颜色

[`outlines.py`](../src/font/outlines.py) 用可复用的字符形组件拼出文本，并把位图中水平相邻的像素合并成横条。缺字时，它给 `.notdef` 轮廓分配一个非零字符形 ID，避免触发字体回退。

[`color.py`](../src/font/color.py) 生成 COLR v0 图层，以及浅色和深色两套 CPAL 调色板。naiwa 视频用 COLR v1 渐变，同时保留 v0 平涂和单色轮廓作为回退。

在 macOS 上，如果 COLR 图层本身也是彩色基础字符形，Firefox 可能会回退到第一套调色板。对浏览器与对应的终端文本，[`setup_palette_layers()`](../src/display/framebuffer.py) 让主题色图层引用 Geist Mono 的普通轮廓或单组件复合字符形。后者复用 GSUB 在绘制前已消耗的 `transfer` 编号，组件随原轮廓的 `gvar` 一同变化，因此 404 动画只需一套增量。
