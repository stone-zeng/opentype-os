# Asset sources

This directory contains source fonts, videos, datasets and model files used by OpenType OS. The generated font embeds derived outlines, video frames and model parameters.

## Geist Mono

| File | Source and use |
| --- | --- |
| [fonts/GeistMono-Regular.ttf](fonts/GeistMono-Regular.ttf) | Regular style from the [Geist font repository](https://github.com/vercel/geist-font/tree/main/fonts/GeistMono/ttf), used for terminal text outlines. |
| [fonts/GeistMono-Bold.ttf](fonts/GeistMono-Bold.ttf) | Bold style from the same repository, used for command highlighting. |

Both files identify themselves as Geist Mono version 1.700 and credit the Geist Project Authors. Geist Mono is distributed under the SIL Open Font License 1.1. See [OFL.txt](../OFL.txt) for the license text. The repository's current `main` branch may contain a different version from these checked-in files.

## Video

| File | Source and use |
| --- | --- |
| [videos/bad-apple.mp4](videos/bad-apple.mp4) | [Bad Apple!!](https://www.bilibili.com/video/BV1xx411c79H) on Bilibili, used for the pixel player. |
| [videos/naiwa.mp4](videos/naiwa.mp4) | [奶蛙大笑](https://naiwahub.com/zh/memes/ghn-naiwa-wallpaper-1c05a2a8af20) on NaiwaHub, used for the vector player. |

The video links were supplied as the sources of these copies. Their licensing terms are not recorded here. The builder samples video frames and does not read audio. When a video file is absent, its player displays a calibration card. See [display.md](../docs/display.md).

## Language model

| File | Source and use |
| --- | --- |
| [dataset_spec.json](llm/dataset_spec.json) | Project dataset specification containing prompt templates, answers and generation parameters. |
| [train.jsonl](llm/train.jsonl), [validation.jsonl](llm/validation.jsonl), [test.jsonl](llm/test.jsonl) | Dataset splits generated deterministically from the specification by [build_dataset.py](../scripts/build_dataset.py). |
| [encoder.npz](llm/encoder.npz), [decoder.npz](llm/decoder.npz) | Frozen, quantized model parameters trained on the project dataset. The font build reads these files. |
| [manifest.json](llm/manifest.json) | Training configuration, evaluation metrics and hashes for the released artifacts. |

The recorded training script was subsequently consolidated into [train.py](../src/llm/train.py). Its current defaults do not guarantee bit-for-bit reproduction of the released weights. See [llm.md](../docs/llm.md) for generation and training details.

## Digit recognition

| File | Source and use |
| --- | --- |
| [optdigits.tra](ocr/optdigits.tra), [optdigits.tes](ocr/optdigits.tes) | Official training and test splits from [UCI Optical Recognition of Handwritten Digits](https://doi.org/10.24432/C50P49), E. Alpaydin and C. Kaynak, 1998. UCI distributes the dataset under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0). |
| [weights.npz](ocr/weights.npz) | Frozen integer classifier trained by [train.py](../src/ocr/train.py) on the UCI training split and the bitmap numeral augmentations defined in that script. The font build reads these weights. |
| [manifest.json](ocr/manifest.json) | Dataset attribution, split sizes, evaluation results and SHA-256 hashes for the two source splits and weights. |

To regenerate the OCR weights and manifest, run `uv run python -m src.ocr.train` from the repository root. The script writes both files in `assets/ocr/`. It uses `optdigits.tes` for evaluation.
