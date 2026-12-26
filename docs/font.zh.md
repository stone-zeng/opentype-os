# 字体构建与 OpenType 表

[`src/build.py`](../src/build.py) 使用 Geist Mono 常规体显示终端文本，粗体标记命令。两份源字体均需采用每 em 1,000 单位、字符步进宽 600 单位的度量。

单色版和彩色版共用同一套虚拟机、排版表和变体轴。彩色版另含 COLR 和 CPAL 表。

## GSUB 汇编器

[汇编器](../src/font/ot.py)用一组字符形表示一个字段。`single()` 更新值，`multi()` 展开或删除字符形，`chain()` 根据上下文调用替换规则。

GDEF 标记过滤集限定查找表可见的状态字符形。`rlig` 中的查找表顺序决定[执行排期](machine.zh.md)。重复执行的轮次即使共用数据，也各有独立的查找表索引。

### 体积与偏移限制

汇编器删除未使用的查找表，合并可共用的替换规则。[打包器](../src/font/packing.py)复用相同记录，确保局部偏移不超出 16 位。为通过 HarfBuzz 校验，构建时要求 GSUB 子表引用数少于 16,384。

运行 `uv run python -m src.font.packing` 查看字符形和 GSUB 的剩余容量。

## 轮廓与颜色

[`outlines.py`](../src/font/outlines.py) 用可复用组件拼合文本，将位图中水平相邻的像素合并为横条。缺字时使用非零字符形 ID 复用 `.notdef` 轮廓，避免触发字体回退。

[`color.py`](../src/font/color.py) 生成 COLR v0 图层和浅色、深色两套 CPAL 调色板。奶蛙使用 COLR v1 渐变，并保留 v0 平涂和单色轮廓供回退使用。

## 验证

测试从 `build/` 加载字体。修改生成器后需重新构建。只测试 TTF 时，可在构建命令后加 `--ttf-only`。

```sh
uv run ruff format --check .
uv run ruff check .
uv run python -m src.build
uv run python -m pytest --ignore=tests/llm
```

如需运行完整测试，先将完整模型导出文件（`encoder.npz`、`decoder.npz`、`model.npz`、`config.json` 和 `manifest.json`）及数据集分片（`train.jsonl`、`validation.jsonl` 和 `test.jsonl`）放在 `assets/llm/` 下，再构建含模型的字体并运行测试：

```sh
uv run python -m src.build --with-llm
uv run python -m pytest
```
