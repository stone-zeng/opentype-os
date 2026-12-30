# 参考资料与相关项目

## OpenType 与 shaping

- [OpenType Layout 通用表格式](https://learn.microsoft.com/en-us/typography/opentype/spec/chapter2)：脚本、语言、特性、查找表（lookup）、查找标志与 FeatureVariations。这是理解 shaping 引擎如何选择并应用排版规则的起点。
- [GSUB — 字符形替换](https://learn.microsoft.com/en-us/typography/opentype/spec/gsub)：单个字符形（glyph）替换、一对多替换和上下文替换。OpenType OS 用这些机制表示并更新机器状态。
- [GDEF — 字符形定义](https://learn.microsoft.com/en-us/typography/opentype/spec/gdef)：字符形类别和标记字符形集。虚拟机通过标记过滤（mark filtering）让查找表只查看选中的状态字段。
- [GPOS — 字符形定位](https://learn.microsoft.com/en-us/typography/opentype/spec/gpos)：字符形定位和标记附着。终端和帧缓冲（framebuffer）用它把输出排成二维布局。
- [fvar — 字体变体](https://learn.microsoft.com/en-us/typography/opentype/spec/fvar)：变体轴（variation axis）范围与默认值。调试器结合变体轴与 GSUB FeatureVariations 控制重放行为。
- [COLR — 彩色](https://learn.microsoft.com/en-us/typography/opentype/spec/colr)与 [CPAL — 调色板](https://learn.microsoft.com/en-us/typography/opentype/spec/cpal)：彩色版使用的字符形图层和调色板。
- [HarfBuzz shaping 与 shape plan](https://harfbuzz.github.io/shaping-and-shape-plans.html)：介绍文本怎样经过 shaping 变成带位置的字符形。本项目的测试套件用 HarfBuzz 驱动并验证生成的字体。

关于这些部件在本项目中的协作方式，见 [OpenType OS 工作原理](principles.zh.md)；生成的表结构与体积约束见[字体实现](font.zh.md)。

## 相关项目

下面这些项目都把字体用作计算或交互媒介，但实现方式不同。OpenType OS 用预先排好顺序的常规 GSUB 查找表更新状态字符形，不需要 Wasm shaper，也不拿 TrueType 微调（hinting）当 CPU。

| 项目                                                                                                            | 实现机制                                                                                                                                                                          | 对比要点                                                                                                                           |
| --------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| [Shellvetica](https://eieio.games/shellvetica)                                                                  | 用 shaping 替换和不可见字符形保存状态的类 Unix 环境，命令里的空格加 `\` 相当于回车。                                                                                              | 两者都在一段文本里做 shell。区别在于，Shellvetica 走的是 Unix 风格的小工具和输入方式，OpenType OS 则提供字节码虚拟机、终端和图形。 |
| [Arc Font](https://taylor.fyi/smartfonts/arcfont/)                                                              | 与 Shellvetica 同一作者的交互式 OpenType 字体，在文本行里模拟浏览器：输入地址、导航命令（如用 `\` 切换页面、`v` 滚动）或搜索词，shaping 规则会画出对应页面。                      | 它面向浏览器这一种交互场景；OpenType OS 是通用字节码虚拟机，带终端和图形设备。                                                     |
| [Fontemon](https://www.coderelay.io/fontemon.html)                                                              | 用 GSUB 连字和上下文替换选择预先做好的画面与分支。其[技术说明](https://github.com/mmulet/code-relay/blob/main/markdown/HowIDidIt.md)介绍了有限状态机设计。                        | 两者都靠字体规则重放输入。Fontemon 提前把场景和选项编进字体，OpenType OS 则在运行时更新寄存器、内存和设备状态。                    |
| [Geist Markdown](https://geist-markdown.vercel.app)                                                             | 基于 Geist 的 Markdown 排版字体实验。                                                                                                                                             | 可以看看它怎样用字体排版纯文本，再与 OpenType OS 的终端显示对照。这里没有独立核验它的表结构。                                      |
| [Geist Mono Highlight](https://geist-mono-highlight.vercel.app)                                                 | 把一个小型语法分类模型编进 GSUB 替换规则，再用彩色字符形显示结果。                                                                                                                | 两者都把计算放进字符形替换：它做语法分类，OpenType OS 做的是带调度的字节码虚拟机。                                                 |
| [Font with Built-In Syntax Highlighting](https://blog.glyphdrawing.club/font-with-built-in-syntax-highlighting) | 上下文替换按代码模式选择彩色字符形变体，颜色由 COLR 提供。                                                                                                                        | 这是 GSUB 与 COLR 配合的一个简单示例。它的模式匹配能力有限，也做不了解析器的工作。                                                 |
| [Slop Sans](https://github.com/context-dot-dev/slopsans)                                                        | 用上下文替换识别短语并换成彩色字符形。其[设计说明](https://github.com/context-dot-dev/slopsans/blob/main/DESIGN.md)还介绍了基于 GPOS 的计分办法，编辑器读取文本宽度就能拿到分数。 | 可以对比文本匹配、着色，以及把定位当作数值输出通道的做法；不过该项目的编辑器还需要字体之外的扩展功能。                             |
| [HarfBuzz Wasm examples](https://github.com/harfbuzz/harfbuzz-wasm-examples)                                    | 示例字体内置自定义 WebAssembly shaping 代码，包括计算器和实验性排版引擎。                                                                                                         | 可以把可执行的 shaping 代码与提前生成的 OpenType 查找表流程对照。这些示例需要支持 Wasm shaper 的 HarfBuzz 构建。                   |
| [llama.ttf](https://fuglede.github.io/llama.ttf)                                                                | 把语言模型和推理引擎一起打包进字体，由 HarfBuzz Wasm shaper 运行。                                                                                                                | 同样是在字体里做推理，但它的模型规模更大，使用 Wasm 而非 GSUB，也需要支持并启用 Wasm 的 HarfBuzz。                                 |
| [TTF-DOOM](https://github.com/4RH1T3CT0R7/ttf-doom)                                                             | 编译器生成 TrueType hinting 字节码，用来做光线投射（raycaster）并移动字符形轮廓；移动和其余游戏逻辑交给 JavaScript，canvas 负责画叠加层。                                         | 可以对比基于栈的 hinting 虚拟机和轮廓操作，与基于 GSUB 状态及定位字符形的方式。                                                    |

[HarfBuzz Wasm shaper 文档](https://github.com/harfbuzz/harfbuzz/blob/main/docs/wasm-shaper.md)说明了该接口及其适用范围。支持常规 OpenType 并不代表默认支持这一可选 shaper。

## 其他项目合集

下面两份社区清单收录了更多计算型、交互式和实验性字体项目：

- [Smart Fonts（taylor.fyi/smartfonts）](https://taylor.fyi/smartfonts/)：智能字体（smart font）实验项目整理站。
- [X 平台相关字体项目整理（@SouthChizi）](https://x.com/SouthChizi/status/2137089949442916681)：社区整理的相关实验字体项目清单。
