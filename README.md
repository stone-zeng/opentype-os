# OpenType OS

[![CI](https://github.com/stone-zeng/opentype-os/actions/workflows/ci.yml/badge.svg)](https://github.com/stone-zeng/opentype-os/actions/workflows/ci.yml)

An OpenType font with an operating system inside.

## Build

```sh
mkdir -p assets
curl --fail --location --output assets/GeistMono-Regular.ttf https://github.com/vercel/geist-font/raw/refs/heads/main/fonts/GeistMono/ttf/GeistMono-Regular.ttf
curl --fail --location --output assets/GeistMono-Bold.ttf https://github.com/vercel/geist-font/raw/refs/heads/main/fonts/GeistMono/ttf/GeistMono-Bold.ttf
uv run python -m src.build
```

This builds `build/opentype-os.ttf` (monochrome) and `build/opentype-os-colr.ttf` (color). The color font highlights Shell input, arithmetic results, and status messages. It includes light and dark palettes, selected by the application.

Apply either font to a text field and type `~echo hello;`. Commands start with `~` and end with `;`. Other printable ASCII text appears as written. Each edit replays the input from the initial state.

## Examples

| Input | Output |
|---|---|
| `~echo hello;` | `hello` |
| `~add 3 2;` | `5` |
| `~add 12 34;sub 3 8;mul 7 9;` | `46 \| -5 \| 63` |
| `~write f hi;cat f;` | `OK \| hi` |
| `~mkdir d;cd d;pwd;` | `OK \| OK \| /d` |
| `~write p -OH;run p;` | `OK \| FFFFFFFF` |
| `~write e [^YG"u$H;run e;mul 13 12;` | `OK \| 25` |

<details>
<summary>How the last example modifies the Shell</summary>

`write e [^YG"u$H` stores an eight-byte program in a virtual file named `e` and prints `OK`. `run e` starts it in the second process and produces no output itself. The program changes the Shell before the following `mul 13 12` command is executed:

| Instruction | Effect |
|---|---|
| `[` | Select disk slot 0, which contains the Shell. |
| `^YG` | Set the disk offset to 1,104: `Y` is 34 and `G` is 16 in the address encoding, so `34 × 32 + 16 = 1,104`. |
| `"u` | Load the character `u`, the CPU's addition opcode. |
| `$` | Write it at the selected disk offset. |
| `H` | Halt the program. |

Slot 0 has a 16-byte file header, so disk offset 1,104 is Shell program offset 1,088. That byte originally contains `*`, the multiplication opcode. The write records a patch for that byte in the virtual disk. When the Shell reaches the patched address, the CPU fetches and decodes `u` instead of the original instruction. The command is still named `mul`, but it computes `13 + 12` and displays `OK | 25`. Without `run e;`, it returns `156`.

The change exists only during this shaping run. It does not modify the font file; editing the input replays the commands from the initial state.

</details>

## Development

```sh
uv run ruff format .
uv run ruff check .
```

## License

The font uses outlines from [Geist Mono](https://github.com/vercel/geist-font) and is licensed under the [SIL Open Font License 1.1](OFL.txt). The remaining code is licensed under the [MIT License](LICENSE).
