# 系统架构

OpenType OS 分两个阶段运行：构建时，Python 编译器生成字体；使用时，宿主排版引擎（如 HarfBuzz）在每次处理一行文本时执行字体里的排版表。运行时没有 Python 进程、Wasm 模块或 TrueType hinting 虚拟机；计算、调度、模型推理和显示布局都由标准 OpenType 排版表与变体表完成。

## 构建阶段与 shaping 阶段

```text
构建时（Python）
  Geist Mono 常规/粗体 + 常驻 ROM（sh、bf）+ 语言模型与数字分类器权重 + 视频/游戏素材
    └─► src/build.py
          ├─► NativeMachine  （指令集、ALU、内存、调度器、ROM、语法高亮）
          ├─► Framebuffer    （显存、位块传输、终端、位图与会话轴、二维码、量子线路、浏览器、游戏、视频、语言模型与数字识别接入）
          ├─► Debugger       （HIST/STEP FeatureVariations、ss01–ss05 视图）
          ├─► Assembler      （裁剪 → 压缩 → 按类打包 → 复用重放）
          └─► PackedLookupList + GDEF + GPOS + fvar/STAT/gvar（+ COLR/CPAL）
                └─► build/opentype-os{,-colr}.{ttf,woff2}

Shaping 阶段（宿主排版引擎，每次处理一行）
  输入字符串（"$..."）+ 变体轴（HIST、STEP、CURX、CURY、TIME）+ 字体特性
    └─► GSUB FeatureVariations（rvrn：HIST/STEP；rclt：TIME）
    └─► GSUB rlig（逻辑流程：启动 → CPU/设备调度 → 调试捕获 → 语言模型 → 数字识别 → 渲染 → 扫描输出）
    └─► GSUB ss01–ss05（可选调试快照视图）
    └─► GSUB calt（生成 48×16 终端网格）
    └─► GSUB rclt（选择视频帧）
    └─► GPOS mark 与 calt（终端、显存、二维码、浏览器与行内位图的二维定位）
    └─► gvar + glyf（+ COLR/CPAL）（最终轮廓与颜色，以及游戏、进度条和 404 页动画）
```

单色版与彩色版共用同一套虚拟机、排版表和变体轴。[`build.py`](../src/build.py) 只组装一次共享部分：先保存单色版 `build/opentype-os.ttf`，再附加 `COLR`/`CPAL` 表保存彩色版 `build/opentype-os-colr.ttf`，最后并行压缩成 WOFF2。

## 模块划分

| 模块                                | 职责                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | 详细文档                 |
| ----------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------ |
| [`src/build.py`](../src/build.py)   | 装配虚拟机、载入轮廓，写入 `fvar`/`STAT`/`gvar`/`GPOS`/`COLR`/`CPAL`，并压缩为 WOFF2。                                                                                                                                                                                                                                                                                                                                                                                                                                | [字体](font.zh.md)       |
| [`src/font/`](../src/font/)         | GSUB [`Assembler`](../src/font/ot.py)、16 位偏移打包器 [`PackedLookupList`](../src/font/packing.py) 与容量检查、Geist Mono 和位图轮廓生成（[`outlines.py`](../src/font/outlines.py)），以及 `COLR` v0/v1 与 `CPAL` 颜色表（[`color.py`](../src/font/color.py)）。                                                                                                                                                                                                                                                     | [字体](font.zh.md)       |
| [`src/machine/`](../src/machine/)   | 共享指令集 [`isa.py`](../src/machine/isa.py)；基于 GSUB 的双进程 CPU（[`native/`](../src/machine/native/)）；常驻 [`shell/`](../src/machine/shell/) 与 [`brainfuck.py`](../src/machine/brainfuck.py) ROM；输入语法高亮（[`highlight.py`](../src/machine/highlight.py)）。                                                                                                                                                                                                                                             | [虚拟机](machine.zh.md)  |
| [`src/display/`](../src/display/)   | [`Framebuffer`](../src/display/framebuffer.py) 设备控制器、[`blitter.py`](../src/display/blitter.py)、48×16 [`terminal.py`](../src/display/terminal.py)、[`gpos.py`](../src/display/gpos.py)、[`bitmap/`](../src/display/bitmap/) 字符形编辑器与会话轴、[`qr/`](../src/display/qr/)、[`browser/`](../src/display/browser/)、[`quantum.py`](../src/display/quantum.py)、[`games/`](../src/display/games/)、[`video/`](../src/display/video/)、[`llm.py`](../src/display/llm.py) 与 [`ocr.py`](../src/display/ocr.py)。 | [显示](display.zh.md)    |
| [`src/llm/`](../src/llm/)           | 整数参考模型 [`model.py`](../src/llm/model.py)（`BigramEncoder` + `BilinearSubwordDecoder`）、纯 GSUB 编译器 [`gsub/`](../src/llm/gsub/) 以及数据集和训练工具 [`tools/`](../src/llm/tools/)。                                                                                                                                                                                                                                                                                                                         | [语言模型](llm.zh.md)    |
| [`src/ocr/`](../src/ocr/)           | [`train.py`](../src/ocr/train.py) 离线训练 [`model.py`](../src/ocr/model.py) 定义的整数分类器；[`gsub.py`](../src/ocr/gsub.py) 再把冻结权重编译成十个数字共用的累加规则和两两比较规则。                                                                                                                                                                                                                                                                                                                               | [显示](display.zh.md)    |
| [`src/debugger/`](../src/debugger/) | `HIST`/`STEP` 重放控制（[`history.py`](../src/debugger/history.py)）与 `ss01`–`ss05` 状态快照视图（[`views.py`](../src/debugger/views.py)、[`disk.py`](../src/debugger/disk.py)、[`disasm.py`](../src/debugger/disasm.py)）。                                                                                                                                                                                                                                                                                         | [调试器](debugger.zh.md) |

## Shaping 流程与特性顺序

OpenType 先执行 GSUB，再执行 GPOS。shaping 开始时，排版引擎根据变体轴坐标计算 `FeatureVariations`，为相应特性选用不同的查找表。下表按职责归类，不代表实际执行顺序：

| 排版表 | 特性          | 作用                                                                                                                                                                                                       |
| ------ | ------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| GSUB   | `rvrn`        | 默认为空；`HIST` 和 `STEP` 通过 `FeatureVariations` 选用单替换规则，在 `$` 和 `;` 上留下标记。                                                                                                             |
| GSUB   | `rlig`        | 核心机器程序：截断输入前缀、分配启动状态、调度两个进程和设备、捕获调试快照、执行 `llm` 推理与 `ocr` 数字识别、渲染输出、高亮输入并生成显示数据。                                                           |
| GSUB   | `ss01`–`ss05` | 可选调试快照视图（寄存器、RAM、磁盘、反汇编、进程/IPC）。首个启用的视图接管屏幕并隐藏普通终端。                                                                                                            |
| GSUB   | `calt`        | 把保留的命令和输出映射到 32 × 24 的单元格（`bye;` 原文也按 32 列折行），生成由零宽墨迹字符形组成的网格；关闭时只显示紧凑的单行。                                                                           |
| GSUB   | `ss11`–`ss13` | 可选响应式布局覆写：`ss11` 在 `tty.width` 后存在活跃图形时把单元格基字符形切为下移后的 `tty.vcell.*`（无图形时自动折叠）；`ss12` 裁剪为最后 16 行；`ss13` 按 48 列折行并拓宽 `tty.width`/`video.tail.32`。 |
| GSUB   | `rclt`        | 选择视频帧；`TIME` 轴通过 `FeatureVariations` 为每种视频模式选出两级帧组和组内字符形。                                                                                                                     |
| GPOS   | `calt`        | 多行模式下把图形整体下移，与首行提示符对齐。                                                                                                                                                               |
| GPOS   | `ss11`        | 让活跃图形在当前终端宽度内水平居中（带 `IgnoreMarks` 的 `PairPos`），并用 `video.tail.32`/`video.tail.48` 补齐总前进宽度。                                                                                 |
| GPOS   | `mark`        | 定位帧缓冲中的像素和竖条、二维码模块、浏览器文字和控件、终端单元格（`tty.cell.*` / `tty.vcell.*`）上的墨迹，以及行内的彩色位图块。                                                                         |

需要把职责划分和实际执行顺序分开看：OpenType 按查找表索引应用规则，不按特性标签排序。当前构建中，`rlig` 的查找表分布在 `ss01`–`ss05`、`calt` 和 `rclt` 前后，最后一条 `rlig` 查找表在 `rclt` 之后负责收尾。想知道某条规则何时运行，最终要以字体里的查找表索引为准。

从构建器的角度看，`NativeMachine.run()` 按六个环节组织规则：

1. **截断历史并启动**（`boot()`）：识别行首 `$`，按 `HIST`/`STEP` 的当前值启用相应规则（输入含完整 `bye;` 时两条重放轴停用），把 `$` 展开为初始机器帧，在输入后追加磁盘、IPC 和设备存储，并把 ASCII 输入转成 FIFO 令牌，其中命令结束符转为 NUL，受支持的 HTML 实体中的分号保留为可打印字符。
2. **安排执行**（`schedule()`）：共 32 个服务轮次，每轮把 CPU 调度（`wakeable`）与 `Framebuffer.service()` 交错执行；各个 CPU 轮次之间处理图形、二维码、浏览器、量子线路、字符形编辑、游戏和视频请求。全部轮次合计 512 个时间片，每个时间片 32 条指令，共 16,384 步。
3. **安装调试钩子**（`debugger.install()`）：移除步数预算标记，并在终端读取状态前插入 `ss01`–`ss05` 的捕获门控。
4. **渲染并生成显示数据**（`render()`）：处理 `bye` 关机清屏，从末尾向前查找最近的输入与输出记录；调用 `LanguageModel.scanout()`，把 `llmRequest` 区间交给纯 GSUB 编解码器替换为回复，再调用 `DigitReader.scanout()`，把每个 `ocr` 请求替换为一位数字。随后展开浏览器状态标记，把状态和输出变成可绘制的字符形，解码行内的 8×8 单色位图，调用 `highlight_input` 高亮输入，再用 `ColorGlyphs.scanout()` 展开行内彩色和可变位图。
5. **展开显示设备**（`video.scanout()`）：完成二维码编码与模块定位，模拟选中的量子线路并绘制概率和相对相位，再处理字符形放大预览、游戏画面、视频帧标记、浏览器页面和 HTML 排版，并把帧缓冲的列、竖条和像素展开成可绘制字符形。
6. **输出特性与定位**：`ss01`–`ss05`、终端 `calt`/`ss11`–`ss13`、视频选帧 `rclt`，以及 GPOS 的 `mark`/`calt`/`ss11`，各自处理前几步留下的字符形和状态，生成最终画面。

## Shaping 缓冲区布局

所有可变状态都放在同一个 shaping 缓冲区里，按线性顺序排成一串字符形。内部状态字符形都归为 GDEF 标记（`GlyphClassDef = 3`），几乎每个查找表都带有 `MarkGlyphSetsDef` 过滤集，因此只匹配自己关心的字段，跳过无关状态。

`boot()` 完成后，shaping 缓冲区从左到右的逻辑分区如下：

```text
[ overrun ]
[ PC_A | sleep | regs_A（f, a, b, xhi, xlo, y, z, j, k, r, t, q, s, h, i, l,
         ret, code, length, edited, free, fuel, blocked, ir, im, high, aux0..3） ]
[ RAM_A（40 字节） | draft_A（pen, n0..15, h0..15, p0..5, colored） ]
[ otherPC（PC_B） | allocChild → 暂存 regs_B（派生时惰性展开） | axisLevel ]
[ stepBudget | ROM 补丁覆盖层（2 槽） | lit（"$"） ]
[ 输入 FIFO（key_*, used_*） ]
[ outmark | 终端输出缓冲（32 空白 + 6×32 惰性页 + limit = 224 格） ]
[ 磁盘存储体 1..31（首字节 + 惰性 15 字节文件头） | 256 字节共享池（8×32 惰性页） | disk_end×3 ]
[ 共享字（m,n,o,p） | 信箱（u,v,w,g,full） | RAM_B（40 字节） ]
[ dma.scratch | 屏幕槽位（voff / vmargin+VRAM / QR / QC / 浏览器 / 预览 / 游戏 / 视频） ]
```

这套布局主要出于三点考虑：

- **按需展开**：进程 B 的暂存寄存器、32 格之后的终端输出页、磁盘文件头中剩余的字节、共享磁盘池页，以及显存列与竖条，起初都是紧凑的占位字符形，只在首次访问时通过 `MultipleSubst` 展开。这样短会话不会过早触及 shaper 的缓冲区限制。
- **复用右侧屏幕位置**：帧缓冲、二维码、量子线路、离线浏览器、字符形放大预览、寻宝雷达、射箭游戏和视频播放器共用终端右侧的同一个槽位；切换显示模式时，在 `video.service()` 的边界先清掉旧模式的数据，再写入新画面。
- **逻辑数组不必连续存放**：31 个可写磁盘存储体各有独立的字符形名前缀（`disk1_*` .. `disk31_*`）。配合标记过滤集，任意存储体的 16 字节文件头和分散在 256 字节共享池里的正文单元，都能按逻辑顺序呈现。

## 变体轴设计

两份字体都暴露 5 条 `fvar`/`STAT` 变体轴，靠两类 OpenType 机制生效：

| 轴标签 | 范围（默认值） | 生效机制                                   | 用途                                                                    |
| ------ | -------------- | ------------------------------------------ | ----------------------------------------------------------------------- |
| `HIST` | 0–33（33）     | GSUB `FeatureVariations`（`rvrn`）         | 在启动前将输入截断至第 _n_ 个命令结束符（`33` 表示完整输入）。          |
| `STEP` | 0–65（65）     | GSUB `FeatureVariations`（`rvrn`）         | 在执行 _n_ 次用户字节码取指后暂停（`65` 表示不暂停）。                  |
| `TIME` | 0–1000（0）    | GSUB `FeatureVariations`（`rclt`）+ `gvar` | 选择视频帧字符形（`rclt`）并驱动进度条与 404 页的景物平移（`gvar`）。   |
| `CURX` | 0–255（128）   | `gvar`                                     | 控制 `radar` 与 `bow` 游戏的水平光标或射程。                            |
| `CURY` | 0–255（128）   | `gvar`                                     | 控制 `radar` 与 `bow` 游戏的垂直光标或弧高，以及 404 页恐龙的跳跃高度。 |

## 工程约束与跨子系统资源复用

编译器通过复用字符形和查找表记录，将虚拟机和各个设备的资源用量控制在 OpenType 和 HarfBuzz 的限制内。

- **65,535 个字符形与 `post` v2 名称上限**：当前构建包含 59,711 个字符形。执行阶段不重叠的子系统会共用临时字段。`NativeMachine.shared_scratch_lanes()` 提供 16 × 256 字节的通道，分别用于 CPU 算术、编译器、位块传输快照、数字识别、二维码编码、量子线路模拟、浏览器路由与排版。`ram_bus` 也用于帧缓冲的行寻址。调试器则复用扩展到 48 × 16 的终端单元格网格。
- **16 位 GSUB 偏移限制**：OpenType 的 `LookupList` 与 `Lookup` 表都使用 16 位偏移。[`Assembler`](../src/font/ot.py) 会合并兼容的嵌套替换，并将格式 3 上下文规则打包为格式 2 类子表。[`PackedLookupList`](../src/font/packing.py) 复用相同的查找表记录和 8 字节扩展头。每个扩展头与引用它的记录相距最多 65,535 字节，再用 32 位偏移指向共享子表体。
- **HarfBuzz 16,384 子表引用上限**：即使共享字节，重复调用查找表仍会计入子表引用总数。`_share_replays()` 为重复出现的多子表查找表套上单子表分派器，将总引用数控制在 16,384 以下。
- **ROM 容量**：常驻 `sh` 与 `bf` 可用 2,991 字节 ROM 空间（[`isa.py`](../src/machine/isa.py) 通过单字节向量与双字节索引跳转压缩常用 shell 分支）。

运行 `uv run python -m src.font.packing` 可查看当前构建字体在字符形、ROM、查找表、子表引用和 16 位偏移上的余量。

## 技术指标

下表是当前完整构建的实测数据，包含内置语言模型和两段视频素材。如果构建时省略视频文件，字体体积和字符形数量都会减小。

| 子系统           | 指标                                       | 当前数值                                | 上限 / 说明                                                                                                                   |
| ---------------- | ------------------------------------------ | --------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| **字体产物与表** | 单色版 TTF / WOFF2                         | 31.9 MiB / 4.08 MiB                     | `build/opentype-os.{ttf,woff2}`（Brotli 级别 6）                                                                              |
|                  | 彩色版 TTF / WOFF2                         | 32.1 MiB / 4.14 MiB                     | `build/opentype-os-colr.{ttf,woff2}`（附加 `COLR`/`CPAL`）                                                                    |
|                  | 字符形数量                                 | 59,711                                  | 上限 65,535（余 5,824；`post` v2 名称槽余 5,571）                                                                             |
|                  | `GSUB` 表体积                              | 8.16 MiB                                | 9,710 个查找表索引复用 3,842 条物理记录                                                                                       |
|                  | `GSUB` 子表引用数                          | 15,469                                  | < 16,384（HarfBuzz 校验上限）                                                                                                 |
|                  | `GSUB` `LookupList` 头部 / 最大 `Offset16` | 62,516 B / 60,922 B                     | 上限 65,534 B / 65,535 B                                                                                                      |
|                  | `GSUB` `FeatureVariations`                 | 4,511 条记录                            | 驱动 `rvrn`（`HIST`、`STEP`）与 `rclt`（`TIME`）                                                                              |
|                  | `GDEF` / `GPOS`                            | 1,362 组 `MarkGlyphSets` / 262 个查找表 | `GPOS` 38.9 KiB（6 个 `mark` + 1 个 `calt` 顶层查找表）                                                                       |
|                  | `glyf` / `gvar` / `COLR`                   | 5.81 MiB / 16.5 MiB / 185 KiB           | 彩色版含 `COLR` v0/v1 与深/浅两套 `CPAL` 调色板                                                                               |
|                  | 变体轴（`fvar` / `STAT`）                  | 5 条                                    | `HIST`（0–33）、`STEP`（0–65）、`CURX`/`CURY`（0–255）、`TIME`（0–1000）                                                      |
| **虚拟机与存储** | 字长与寄存器                               | 32 位回绕（`azjk`）                     | 32 位私有字（`rhil`）、辅助字（`aux0`–`aux3`）、16 × 256 共享暂存通道                                                         |
|                  | 进程与内存                                 | 2 个上下文 × 40 B RAM                   | 每进程独立寄存器与 8 × 8 字符形草稿                                                                                           |
|                  | 进程间通信                                 | 32 位共享字 + 32 位信箱                 | 阻塞式单消息信箱（`!` 发送 / `?` 接收）                                                                                       |
|                  | 执行排期                                   | 16,384 调度步 / 行                      | 32 轮（16 × 3 + 16 × 29 = 512 时间片 × 32 指令）                                                                              |
|                  | 可写字节码预算                             | 64 次取指尝试 / 进程                    | 计入阻塞重试；ROM 取指不扣减                                                                                                  |
|                  | 常驻 ROM                                   | 已用 2,905 B / 可用 2,991 B             | `sh` 2,641 B + `bf` 263 B + 1 B 分隔符（余 86 B）；2 槽运行时补丁覆盖层                                                       |
|                  | 虚拟磁盘                                   | 31 个可写存储体 + 256 B 池              | 单文件 16 B 文件头 + ≤ 31 B 正文；支持单层子目录                                                                              |
| **显示与多媒体** | 终端（`calt`）                             | 32 列 × 24 行                           | 行距 1,300 单位、224 格输出缓冲、命令 ≤ 39 字符（`qr` 为 81，`qc` 为 72，`chrome` 为 103）、最多 4 行输入折行、最近 24 条命令 |
|                  | 帧缓冲与位块传输                           | 256 × 256，8 位 RGB332                  | 256 色（单色版按亮度阈值映射）、16 × 16 重叠位块复制、8 × 8 位图 DMA                                                          |
|                  | 字符形编辑器                               | 8 × 8 草稿、1 条会话轴                  | 单色 16 B / 三色或双母版 29 B；24 位有符号轴；支持 `liga`、`salt`、`map`/`chr`                                                |
|                  | 数字识别（`ocr`）                          | 16 × 16 × 10 个 `int8` 权重和 10 个偏置 | UCI Optdigits 测试集以 8 为阈值二值化后，正确识别 1,648 / 1,797（91.71%）                                                     |
|                  | 二维码                                     | 版本 4-L、掩码 0                        | 1–78 可打印 ASCII 字符；纯 GSUB 计算 80 数据字节 + 20 RS 校验字节                                                             |
|                  | [离线浏览器](display.zh.md#离线浏览器)     | 9 个站点、3 个系统页面、7 种状态码      | 参数 96 字节，虚拟文件 31 字节，地址栏 30 个字符，HTML 网格 32 列 × 10 行                                                     |
|                  | 量子线路                                   | 3 个量子比特，1–10 个门                 | 1,080 个稳定子态（忽略全局相位）；8 类 Clifford 门按作用位置共有 27 种；显示精确概率与相对相位                                |
|                  | 视频与游戏                                 | 128 × 96 @ 10 fps / 2 款 `gvar` 游戏    | 像素与矢量视频（`TIME` + `rclt`）；`radar`（64 种子）与 `bow`（65,536 种子）                                                  |
| **语言模型**     | 编码器（`BigramEncoder`）                  | 49 字符类、777 二元组、20 比特          | 1–35 ASCII 提示词、`[-3, 3]` `int8` 权重、`[-32, 31]` 饱和扫描                                                                |
|                  | 解码器（`BilinearSubwordDecoder`）         | 160 个 BPE 子词、9 头、`key_dim = 4`    | ≤ 16 步、≤ 16 字符回复、0 读出冲突、占 4,338 个 `llm*` 字符形                                                                 |
| **调试器**       | 重放与视图                                 | 2 条重放轴 + 5 套样式集                 | `HIST`（0–32）、`STEP`（0–64），`ss01`–`ss05` 快照视图                                                                        |

## 测试与验证

[`tests/`](../tests/) 按源码模块组织。除了 Python 侧的辅助逻辑，测试还会通过 HarfBuzz（`uharfbuzz`，公共辅助模块见 [`tests/support/`](../tests/support/)）加载 `build/` 中编译出的字体，做端到端 shaping 验证：

| 测试目录                                | 覆盖范围                                                                                                                               |
| --------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| [`tests/font/`](../tests/font/)         | GSUB 装配、容量与偏移回归门槛、单色/彩色一致性、`COLR`/`CPAL` 与 WOFF2 压缩。                                                          |
| [`tests/machine/`](../tests/machine/)   | ISA/ROM 链接、原生指令执行、寄存器、双进程调度与 IPC、虚拟文件系统、Brainfuck 与输入语法高亮。                                         |
| [`tests/display/`](../tests/display/)   | 32 × 24 终端布局、帧缓冲/位块传输/DMA、位图/彩色/双母版字符形编辑与会话轴、浏览器路由、HTML 与重放、二维码、量子线路、游戏与视频播放。 |
| [`tests/llm/`](../tests/llm/)           | [`model.py`](../src/llm/model.py) 与 HarfBuzz 中 GSUB 推理的逐位一致性、32 进制算术边界、数据集/训练器不变量以及 `$llm` 终端集成。     |
| [`tests/ocr/`](../tests/ocr/)           | 用 NumPy 参考实现作对照，覆盖 HarfBuzz 在全部 17 个轴档位、同分和边界情况下的输出，并验证编辑命令、回放与输出颜色。                    |
| [`tests/debugger/`](../tests/debugger/) | `HIST`/`STEP` 重放控制、反汇编、磁盘快照与 `ss01`–`ss05` 诊断视图。                                                                    |

修改生成器代码后，需要重新构建字体再运行测试；只测试 TTF 时可以加 `--ttf-only`：

```sh
uv run ruff format --check .
uv run ruff check .
uv run python -m src.build
uv run python -m pytest
```
