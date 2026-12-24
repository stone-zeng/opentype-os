# 参考资料与相关项目

## OpenType 与 shaping

- [OpenType Layout 通用表格式](https://learn.microsoft.com/en-us/typography/opentype/spec/chapter2)：脚本、语言、特性、查找表（lookup）、查找标志与 FeatureVariations。这是理解 shaping 引擎如何选择并应用排版规则的起点。
- [GSUB — 字符形替换](https://learn.microsoft.com/en-us/typography/opentype/spec/gsub)：单字符形（glyph）替换、一对多替换与上下文替换。OpenType OS 利用这些机制表示并更新机器状态。
- [GDEF — 字符形定义](https://learn.microsoft.com/en-us/typography/opentype/spec/gdef)：字符形类别与标记字符形集。虚拟机通过标记过滤（mark filtering）使查找表仅查看选中的状态字段。
- [GPOS — 字符形定位](https://learn.microsoft.com/en-us/typography/opentype/spec/gpos)：字符形定位与标记附着。终端和帧缓冲（framebuffer）用其将输出排布到二维区域。
- [fvar — 字体变体](https://learn.microsoft.com/en-us/typography/opentype/spec/fvar)：变体轴（variation axis）范围与默认值。调试器结合变体轴与 GSUB FeatureVariations 控制重放行为。
- [COLR — 彩色](https://learn.microsoft.com/en-us/typography/opentype/spec/colr)与 [CPAL — 调色板](https://learn.microsoft.com/en-us/typography/opentype/spec/cpal)：彩色版本使用的字符形图层与调色板。
- [HarfBuzz shaping 与 shape plan](https://harfbuzz.github.io/shaping-and-shape-plans.html)：介绍文本如何经由 shaping 转换为带定位的字符形。本项目测试套件使用 HarfBuzz 驱动并验证生成的字体。

关于这些部件在本项目中的协作方式，见 [OpenType OS 工作原理](principles.zh.md)；生成的表结构与体积约束见[字体实现](font.zh.md)。

## 相关项目

以下项目均将字体作为计算或交互媒介，但执行机制各有差异。OpenType OS 通过固定排期（schedule）的常规 GSUB 查找表更新状态字符形，不依赖 Wasm shaper，也不以 TrueType 微调（hinting）充当 CPU。

| 项目 | 实现机制 | 对比要点 |
| --- | --- | --- |
| [Shellvetica](https://eieio.games/shellvetica) | 使用 shaping 替换与不可见字符形维持状态的类 Unix 环境，命令以空格加 `\` 充当回车。 | 两者均在单段文本中呈现 shell。可对比 Shellvetica 的 Unix 风格工具与输入方式，以及 OpenType OS 的字节码虚拟机与图形能力。 |
| [Fontemon](https://www.coderelay.io/fontemon.html) | 使用 GSUB 连字与上下文替换选择预计算画面与分支。其[技术说明](https://github.com/mmulet/code-relay/blob/main/markdown/HowIDidIt.md)介绍了有限状态机设计。 | 两者均通过字体规则重放输入文本；Fontemon 预先编码场景与选择，OpenType OS 则动态更新寄存器、内存与设备状态。 |
| [Geist Markdown](https://geist-markdown.vercel.app) | 基于 Geist 的 Markdown 排版字体实验。 | 可与 OpenType OS 的终端显示对照，观察字体如何格式化纯文本输入。此处未对其详细表结构作独立核验。 |
| [Geist Mono Highlight](https://geist-mono-highlight.vercel.app) | 将紧凑语法分类模型编码进 GSUB 替换规则，以彩色字符形展示结果。 | 可对比编码在字符形替换中的计算：前者用于语法分类，OpenType OS 则实现带调度的字节码虚拟机。 |
| [Font with Built-In Syntax Highlighting](https://blog.glyphdrawing.club/font-with-built-in-syntax-highlighting) | 上下文替换针对代码模式选择彩色字符形变体，COLR 提供颜色。 | GSUB 与 COLR 协作的精简示例。其模式匹配能力有限，无法替代完整解析器。 |
| [Slop Sans](https://github.com/context-dot-dev/slopsans) | 上下文替换识别短语并切换为彩色字符形。其[设计说明](https://github.com/context-dot-dev/slopsans/blob/main/DESIGN.md)还描述了基于 GPOS 的计分特性，编辑器通过文本宽度读取分数。 | 可对比文本匹配、着色及将定位用作数值输出通道的做法。该项目编辑器在字体之外另含扩展功能。 |
| [HarfBuzz Wasm examples](https://github.com/harfbuzz/harfbuzz-wasm-examples) | 示例字体内置自定义 WebAssembly shaping 代码，含计算器与实验性排版引擎。 | 可将可执行 shaping 代码与预生成的 OpenType 查找表排期对照。这些示例需要支持 Wasm shaper 的 HarfBuzz 构建版本。 |
| [llama.ttf](https://fuglede.github.io/llama.ttf) | 将语言模型与推理引擎打包进字体，交由 HarfBuzz Wasm shaper 执行。 | 规模更大的字体内计算，通过 Wasm 执行，未使用 GSUB；需兼容并启用 Wasm 的 HarfBuzz 环境。 |
| [TTF-DOOM](https://github.com/4RH1T3CT0R7/ttf-doom) | 编译器生成 TrueType 微调字节码实现光线投射器（raycaster）并移动字符形轮廓；JavaScript 负责移动与其余游戏逻辑，canvas 绘制叠加层。 | 可对比基于栈的微调虚拟机与轮廓操作，以及基于 GSUB 状态与定位字符形的方案。 |

[HarfBuzz Wasm shaper 文档](https://github.com/harfbuzz/harfbuzz/blob/main/docs/wasm-shaper.md)说明了该接口及其适用范围。支持常规 OpenType 并不代表默认支持这一可选 shaper。
