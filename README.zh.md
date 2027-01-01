# OpenType OS

[![CI](https://github.com/stone-zeng/opentype-os/actions/workflows/ci.yml/badge.svg)](https://github.com/stone-zeng/opentype-os/actions/workflows/ci.yml)

[English](README.md) | 中文

一款内嵌操作系统的 OpenType 字体。

受 [Slop Sans](https://github.com/context-dot-dev/slopsans) 与 [Geist Mono Highlight](https://geist-mono-highlight.vercel.app) 启发，使用 GPT-6.3 Astra、Gemini Neon 等模型实现。

## 构建

安装 [uv](https://docs.astral.sh/uv) 和 Python 3.14 及以上版本，使用仓库中的素材执行构建：

```sh
uv run python -m src.build
```

构建生成 `build/opentype-os.ttf`（单色版）和 `build/opentype-os-colr.ttf`（彩色版），以及用于网页的对应 WOFF2 文件 `build/opentype-os.woff2` 和 `build/opentype-os-colr.woff2`。

构建时会把语言模型（`assets/llm/encoder.npz`、`assets/llm/decoder.npz`）和数字分类器（`assets/ocr/weights.npz`）一并打包进字体。
素材来源和许可信息见 [assets/README.md](assets/README.md)。

## 快速体验

在禁用自动换行的文本框中选用任意一版字体。输入 `$` 启动，每条命令以 `;` 结尾，整段输入保持在同一行：

```text
$write greeting hello;cat greeting;
```

该命令创建名为 `greeting` 的文件，并输出其内容 `hello`。

可在单独的行中尝试以下示例：

- `$glyph A 183C66667E666600;type A\A;show A;`——创建像素 `A`，把它和原始字符形（glyph）并排显示，再展示放大预览。反斜杠用于强制输出原始字符形。
- `$glyph A 3C42423C42423C00;ocr A;`——把已保存的字符形识别为 `8`；省略 `A` 时识别当前草稿。
- `$write p ++++++++[>++++++++<-]>+.;bf p;`——写入并运行输出 `A` 的 Brainfuck 程序。
- `$dma 100 120 0066FFFF7E3C1800;blit 100 120 148 120 8 8;`——绘制爱心并将其复制到屏幕另一位置。
- `$play pixel;` 和 `$play vector;` 显示默认像素和矢量画面；`$play bad-apple;` 和 `$play naiwa;` 分别选择两段视频。
- `$qr https://github.com/stone-zeng/opentype-os;`——显示本仓库的二维码。
- `$chrome about:help;chrome <h1>Hello</h1>;`——打开[离线浏览器](docs/usage.zh.md#离线浏览器)并显示标题。把 `HIST` 调到 `1` 可回看帮助页。
- `$qc h0 c01 c12;`——显示三量子比特 GHZ 线路，并给出精确的概率和相对相位。
- `$game radar 42;`——用 `CURX` 和 `CURY` 移动光标寻找宝藏。
- `$game bow 42;`——调节射程和弧高，让箭穿过金环、射中靶心。
- `$llm what is opentype os;`——向内置的纯 GSUB 语言模型提问（输出 `OS inside font.`）。

[视频播放器](docs/display.zh.md#视频播放器)在构建时读取 `assets/videos/` 下的 `bad-apple.mp4` 和 `naiwa.mp4`。

每次编辑都会从初始状态重放整行输入；光标和复制得到的文本仍对应原始输入。显示区域需要留出 24 行（每行 1.3 em）的高度；终端宽 19.2 em，显示图形时为 33.2 em。三个可选排版特性用于响应式布局：`ss11` 把活跃图形移至终端上方居中（留出 2 行间距，关闭图形时自动折叠），`ss12` 把终端行数精简为 16 行，`ss13` 把终端拓宽到 48 列（28.8 em，显示图形时为 42.8 em）。关闭 `calt` 特性后会切到紧凑的单行视图。

## 文档

- [使用指南](docs/usage.zh.md)：命令、示例、容量限制与调试视图。
- [工作原理](docs/principles.zh.md)：shaping、执行与显示的基本原理。
- [系统架构](docs/architecture.zh.md)：从构建到 shaping 的完整流程、特性执行顺序、缓冲区布局与工程约束。
- [虚拟机](docs/machine.zh.md)：执行机制、指令分派、进程与存储。
- [指令集参考](docs/isa.zh.md)：寄存器、指令编码、操作数、条件分支与 ROM 专用指令。
- [字体](docs/font.zh.md)：生成的 OpenType 表、优化阶段、轮廓与颜色。
- [显示](docs/display.zh.md)介绍终端、图形、字符形编辑、数字识别、游戏、视频、离线浏览器、二维码与量子线路。
- [语言模型](docs/llm.zh.md)：纯 GSUB 二元组编码器与双线性子词解码器。
- [调试器](docs/debugger.zh.md)：重放控制与诊断视图。
- [安全性](docs/security.zh.md)：执行边界、视觉欺骗、拒绝服务与解析器风险。
- [参考资料与相关项目](docs/references.zh.md)：OpenType 规范与同类字体实验。

## 许可证

本字体的轮廓取自 [Geist Mono](https://github.com/vercel/geist-font)，遵循 [SIL Open Font License 1.1](OFL.txt) 许可。其余代码采用 [MIT License](LICENSE) 许可。数据集和视频的来源见 [assets/README.md](assets/README.md)。
