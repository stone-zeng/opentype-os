"""Generate and validate the deterministic OpenType OS LLM dataset.

Run `uv run python -m scripts.build_dataset`.
Use --spec and --output to select a different specification or output directory.
See assets/README.md for the dataset files and their provenance.
"""

import argparse
import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SPLITS = ("train", "validation", "test")
MAX_PROMPT = 35
MAX_RESPONSE = 16
DEFAULT_DIR = ROOT / "assets" / "llm"
DEFAULT_SPEC = DEFAULT_DIR / "dataset_spec.json"


def norm(text: str) -> str:
    """Exact normalization matching src/llm/train.py."""
    return re.sub(r"\s+", " ", text.casefold()).strip()


def loose_norm(text: str) -> str:
    """Stricter stem normalization to prevent punctuation-only cross-split leaks."""
    s = text.casefold().strip()
    s = re.sub(r"[^a-z0-9+\-*/=<>^&|! ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def extract_words(text: str) -> list[str]:
    return re.findall(r"[a-z]{2,}", text.casefold())


def is_valid_ascii(text: str, forbid_semicolon: bool = False) -> bool:
    if not text:
        return False
    for ch in text:
        code = ord(ch)
        if code < 32 or code > 126:
            return False
        if forbid_semicolon and ch == ";":
            return False
    return True


def is_prime(n: int) -> bool:
    return n >= 2 and all(n % d != 0 for d in range(2, math.isqrt(n) + 1))


def stable_rank(namespace: str, row: dict) -> bytes:
    """Pure SHA-256 sort key: 100% deterministic across runs and Python versions."""
    payload = f"{namespace}\0{row['category']}\0{row['response']}\0{row['prompt']}"
    return hashlib.sha256(payload.encode("utf-8")).digest()


# Programmatically verified reasoning generator


def build_reasoning_records(spec: dict) -> dict[str, list[dict]]:
    """Build mathematically verified reasoning examples with contrastive pairs."""
    out: dict[str, list[dict]] = {s: [] for s in SPLITS}
    frames = spec["frames"]["reasoning"]
    data = spec["reasoning_data"]
    allowed = set(data["allowed_numbers"])

    def add(split: str, prompt: str, response: str, family: str, category: str = "reasoning"):
        if len(prompt) <= MAX_PROMPT and len(response) <= MAX_RESPONSE:
            out[split].append(
                {
                    "prompt": prompt,
                    "response": response,
                    "category": category,
                    "family": family,
                }
            )

    # A. Binary arithmetic (+, -, *, /)
    op_specs = (
        ("add", data["add_pairs"], lambda a, b: a + b, frames["add"]),
        ("sub", data["sub_pairs"], lambda a, b: a - b, frames["sub"]),
        ("mul", data["mul_pairs"], lambda a, b: a * b, frames["mul"]),
        ("div", data["div_pairs"], lambda a, b: a // b, frames["div"]),
    )
    for _op, pairs, fn, op_frames in op_specs:
        t_frames = op_frames["train"]
        v_frames = op_frames["validation"]
        te_frames = op_frames["test"]
        for idx, (a, b) in enumerate(pairs):
            val = fn(a, b)
            if val not in allowed:
                continue
            ans = str(val)
            chosen_t = [t_frames[(idx + k * 4) % len(t_frames)] for k in range(4)]
            for tmpl in dict.fromkeys(chosen_t):
                add("train", tmpl.format(a=a, b=b), ans, tmpl)
            if idx % 2 == 0:
                vt = v_frames[idx % len(v_frames)]
                add("validation", vt.format(a=a, b=b), ans, vt)
            else:
                tt = te_frames[idx % len(te_frames)]
                add("test", tt.format(a=a, b=b), ans, tt)

    # B. Powers of 2 & Squares
    for n in range(9):
        ans = str(2**n)
        for tmpl in frames["pow2"]["train"]:
            add("train", tmpl.format(n=n), ans, tmpl)
        vt = frames["pow2"]["validation"][n % len(frames["pow2"]["validation"])]
        tt = frames["pow2"]["test"][n % len(frames["pow2"]["test"])]
        add("validation", vt.format(n=n), ans, vt)
        add("test", tt.format(n=n), ans, tt)

    for n in (2, 3, 4, 5, 6, 8, 9, 10, 16):
        ans = str(n * n)
        for tmpl in frames["sq"]["train"]:
            add("train", tmpl.format(n=n), ans, tmpl)
        vt = frames["sq"]["validation"][n % len(frames["sq"]["validation"])]
        tt = frames["sq"]["test"][n % len(frames["sq"]["test"])]
        add("validation", vt.format(n=n), ans, vt)
        add("test", tt.format(n=n), ans, tt)

    # C. Unary number relations (double, half, next, before)
    # fmt: off
    unary_specs = (
        (
            [(n, 2 * n) for n in (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 13, 14, 16, 18, 21, 24, 25, 30, 32, 36, 50, 64, 128)],
            ("double {n}", "double of {n}?", "twice {n}"),
            "what is double {n}?",
            "find twice {n}",
        ),
        (
            [(n, n // 2) for n in (2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 24, 28, 32, 36, 48, 50, 52, 64, 72, 84, 100, 120, 128, 130, 144, 162, 194, 256)],
            ("half of {n}", "half of {n}?", "halve {n}"),
            "what is half of {n}?",
            "find half of {n}",
        ),
        (
            [(n, n + 1) for n in range(20)] + [(25, 26), (64, 65), (80, 81), (96, 97), (255, 256)],
            ("next after {n}", "number after {n}?", "{n} plus one", "integer after {n}"),
            "next int {n}?",
            "number past {n}?",
        ),
        (
            [(n, n - 1) for n in range(1, 21)] + [(27, 26), (66, 65), (82, 81), (98, 97), (256, 255)],
            ("before {n}", "number before {n}?", "{n} minus one", "integer before {n}"),
            "prev int {n}?",
            "one less than {n}?",
        ),
    )
    # fmt: on
    for pairs, t_f, v_f, te_f in unary_specs:
        for idx, (n, res) in enumerate(pairs):
            if res not in allowed:
                continue
            ans = str(res)
            for tmpl in t_f:
                add("train", tmpl.format(n=n), ans, tmpl)
            if idx % 2 == 0:
                add("validation", v_f.format(n=n), ans, v_f)
            else:
                add("test", te_f.format(n=n), ans, te_f)

    # D. Min / Max contrastive pairs
    for idx, (a, b) in enumerate(data["minmax_pairs"]):
        for fn, fkey in ((max, "max"), (min, "min")):
            ans = str(fn(a, b))
            for tmpl in frames[fkey]["train"]:
                add("train", tmpl.format(a=a, b=b), ans, tmpl)
            if idx % 2 == 0:
                vt = frames[fkey]["validation"][0]
                add("validation", vt.format(a=a, b=b), ans, vt)
            else:
                tt = frames[fkey]["test"][0]
                add("test", tt.format(a=a, b=b), ans, tt)

    # E. Comparisons, Even/Odd, Prime
    for idx, (a, b) in enumerate(data["cmp_pairs"]):
        gt_ans = "Yes" if a > b else "No"
        lt_ans = "Yes" if a < b else "No"
        add("train", f"is {a} > {b}?", gt_ans, "is {a} > {b}?")
        add("train", f"is {a} < {b}?", lt_ans, "is {a} < {b}?")
        if idx % 4 == 0:
            add("train", f"is {a} greater than {b}?", gt_ans, "is {a} greater than {b}?")
            add("train", f"is {a} less than {b}?", lt_ans, "is {a} less than {b}?")
        if idx % 3 == 0:
            add("validation", f"{a} > {b}?", gt_ans, "{a} > {b}?")
            add("validation", f"{a} < {b}?", lt_ans, "{a} < {b}?")
        elif idx % 3 == 1:
            add("test", f"is {a} bigger than {b}?", gt_ans, "is {a} bigger than {b}?")
            add("test", f"is {a} smaller than {b}?", lt_ans, "is {a} smaller than {b}?")

    for n in range(16):
        even_ans = "Yes" if n % 2 == 0 else "No"
        odd_ans = "Yes" if n % 2 == 1 else "No"
        add("train", f"is {n} even?", even_ans, "is {n} even?")
        add("train", f"is {n} odd?", odd_ans, "is {n} odd?")
        if n % 4 == 0:
            add("validation", f"{n} even?", even_ans, "{n} even?")
            add("validation", f"{n} odd?", odd_ans, "{n} odd?")
        elif n % 4 == 1:
            add("test", f"check if {n} is even", even_ans, "check if {n} is even")
            add("test", f"check if {n} is odd", odd_ans, "check if {n} is odd")

    for n in (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 15, 17, 19):
        p_ans = "Yes" if is_prime(n) else "No"
        add("train", f"is {n} prime?", p_ans, "is {n} prime?")
        if n in (2, 4, 7, 9, 13, 15):
            add("validation", f"{n} prime?", p_ans, "{n} prime?")
        elif n in (1, 3, 6, 11, 12, 17):
            add("test", f"{n} prime or not?", p_ans, "{n} prime or not?")

    # F. Boolean & Bitwise Logic
    bool_ops = (
        ("and", lambda x, y: x and y),
        ("or", lambda x, y: x or y),
        ("xor", lambda x, y: x != y),
    )
    for op, fn in bool_ops:
        for a_name, a_val in (("true", True), ("false", False)):
            for b_name, b_val in (("true", True), ("false", False)):
                ans = "True" if fn(a_val, b_val) else "False"
                add("train", f"{a_name} {op} {b_name}", ans, f"{{a}} {op} {{b}}")
                add("train", f"what is {a_name} {op} {b_name}?", ans, f"what is {{a}} {op} {{b}}?")
                add("train", f"logic {a_name} {op} {b_name}", ans, f"logic {{a}} {op} {{b}}")
                add("validation", f"eval {a_name} {op} {b_name}", ans, f"eval {{a}} {op} {{b}}")
                add("test", f"calc {a_name} {op} {b_name}?", ans, f"calc {{a}} {op} {{b}}?")

    for val, res in (("true", False), ("false", True)):
        ans = "True" if res else "False"
        add("train", f"not {val}", ans, "not {x}")
        add("train", f"!{val}", ans, "!{x}")
        add("train", f"what is not {val}?", ans, "what is not {x}?")
        add("train", f"bool not {val}", ans, "bool not {x}")
        add("validation", f"not {val}?", ans, "not {x}?")
        add("test", f"invert bool {val}", ans, "invert bool {x}")

    for op, fn in (("&", lambda x, y: x & y), ("|", lambda x, y: x | y), ("^", lambda x, y: x ^ y)):
        for a in (1, 0):
            for b in (1, 0):
                ans = str(fn(a, b))
                add("train", f"{a} {op} {b}", ans, f"bit {{a}} {op} {{b}}")
                add("train", f"bit {a} {op} {b}?", ans, f"bit {{a}} {op} {{b}}?")
                add("train", f"bitwise {a} {op} {b}?", ans, f"bitwise {{a}} {op} {{b}}?")
                if a != b or a == 1:
                    add("validation", f"eval {a} {op} {b}", ans, f"eval bit {{a}} {op} {{b}}")
                    add("test", f"calc {a} {op} {b}", ans, f"calc bit {{a}} {op} {{b}}")

    # G. Hex, Binary, ASCII, and Domain Quantitative Facts
    for h, dec in data["hex_cases"]:
        assert int(h, 16) == dec
        ans = str(dec)
        add("train", f"hex {h}", ans, "hex {h}")
        add("train", f"0x{h} in decimal", ans, "0x{h} in decimal")
        add("train", f"what is 0x{h}?", ans, "what is 0x{h}?")
        add("train", f"hex {h} to dec", ans, "hex {h} to dec")
        add("validation", f"0x{h}?", ans, "0x{h}?")
        add("test", f"convert hex {h} to dec", ans, "convert hex {h} to dec")

    for b_str, dec in data["bin_cases"]:
        assert int(b_str, 2) == dec
        ans = str(dec)
        add("train", f"bin {b_str}", ans, "bin {b}")
        add("train", f"0b{b_str} in dec", ans, "0b{b} in dec")
        add("train", f"binary {b_str} to dec", ans, "binary {b} to dec")
        add("validation", f"0b{b_str}?", ans, "0b{b}?")
        add("test", f"convert bin {b_str} to dec", ans, "convert bin {b} to dec")

    for label, ch, code in data["ascii_cases"]:
        assert ord(ch) == code
        ans = str(code)
        for i, tmpl in enumerate(
            (
                "ASCII of {l}",
                "ASCII code for {l}",
                "ord of {l}?",
                "decimal ASCII {l}",
                "what is ASCII {l}?",
                "char code of {l}",
                "ASCII value of {l}",
                "{l} ASCII code?",
            ),
            start=1,
        ):
            add("train", tmpl.format(l=label), ans, f"ascii:{label}:{i}")
        add("validation", f"ASCII {label}?", ans, f"ascii-v:{label}")
        add("test", f"dec code of {label}?", ans, f"ascii-t:{label}")

    for cat, ans, tr_list, va_list, te_list in data["domain_quant_facts"]:
        for split, plist in zip(SPLITS, (tr_list, va_list, te_list), strict=True):
            for p in plist:
                add(split, p, ans, p, category=cat)

    return out


# Deterministic Dataset Assembly Engine (zero RNG)


def assemble_dataset(spec: dict) -> dict[str, list[dict]]:
    raw: dict[str, list[dict]] = {s: [] for s in SPLITS}
    frames = spec["frames"]
    concept_f = frames["concept"]
    prefix_f = frames["domain_prefix"]
    compare_f = frames["compare"]

    def add_row(split: str, prompt: str, response: str, category: str, family: str):
        p = prompt.strip()
        r = response.strip()
        if not p or not r or len(p) > MAX_PROMPT or len(r) > MAX_RESPONSE:
            return
        if not is_valid_ascii(p, forbid_semicolon=True) or not is_valid_ascii(r):
            return
        raw[split].append(
            {"prompt": p, "response": r, "category": category, "family": family.strip()}
        )

    def add_concept_group(
        category: str, train_frames: int, val_frames: int = 3, test_frames: int = 3
    ):
        p_frames = prefix_f.get(category)
        all_tr = list(concept_f["train"]) + (list(p_frames["train"]) if p_frames else [])
        all_va = list(concept_f["validation"]) + (list(p_frames["validation"]) if p_frames else [])
        all_te = list(concept_f["test"]) + (list(p_frames["test"]) if p_frames else [])
        step = max(1, len(all_tr) // train_frames)

        for idx, (resp, terms, b_tr, b_va, b_te) in enumerate(spec["concepts"][category]):
            for split, bespoke in zip(SPLITS, (b_tr, b_va, b_te), strict=True):
                for p in bespoke:
                    add_row(split, p, resp, category, p)
            term0 = terms[0]
            for k in range(train_frames):
                tmpl = all_tr[(idx * 5 + k * step) % len(all_tr)]
                prompt = tmpl.format(x=terms[k % len(terms)])
                if len(prompt) > MAX_PROMPT:
                    prompt = tmpl.format(x=term0)
                add_row("train", prompt, resp, category, tmpl)
            for split, pool, count in (
                ("validation", all_va, val_frames),
                ("test", all_te, test_frames),
            ):
                for k in range(count):
                    tmpl = pool[(idx * 3 + k) % len(pool)]
                    prompt = tmpl.format(x=terms[k % len(terms)])
                    if len(prompt) > MAX_PROMPT:
                        prompt = tmpl.format(x=term0)
                    add_row(split, prompt, resp, category, tmpl)

    def add_comparisons(category: str):
        for idx, (resp, a, b, b_tr, b_va, b_te) in enumerate(spec["comparisons"][category]):
            for split, bespoke in zip(SPLITS, (b_tr, b_va, b_te), strict=True):
                for p in bespoke:
                    add_row(split, p, resp, category, p)
            for tmpl in compare_f["train"]:
                add_row("train", tmpl.format(a=a, b=b), resp, category, tmpl)
            for split in ("validation", "test"):
                pool = compare_f[split]
                for k in range(2):
                    tmpl = pool[(idx + k) % len(pool)]
                    add_row(split, tmpl.format(a=a, b=b), resp, category, tmpl)

    # 1. Typography, Systems, Graphics
    add_concept_group("typography", train_frames=19)
    add_comparisons("typography")
    add_concept_group("systems", train_frames=18)
    add_comparisons("systems")
    add_concept_group("graphics", train_frames=18)
    add_comparisons("graphics")

    # 2. Shell Recommendations & Explanations
    rec_f = prefix_f["shell_recommend"]
    for idx, (cmd, actions, b_tr, b_va, b_te) in enumerate(spec["shell"]["recommendations"]):
        for split, bespoke in zip(SPLITS, (b_tr, b_va, b_te), strict=True):
            for p in bespoke:
                add_row(split, p, cmd, "shell", p)
        for k, tmpl in enumerate(rec_f["train"]):
            add_row("train", tmpl.format(x=actions[(idx + k) % len(actions)]), cmd, "shell", tmpl)
        for split in ("validation", "test"):
            pool = rec_f[split]
            for k in range(2):
                tmpl = pool[(idx + k) % len(pool)]
                add_row(split, tmpl.format(x=actions[k % len(actions)]), cmd, "shell", tmpl)

    exp_f = prefix_f["shell_explain"]
    for idx, (resp, cmds, b_tr, b_va, b_te) in enumerate(spec["shell"]["explanations"]):
        for split, bespoke in zip(SPLITS, (b_tr, b_va, b_te), strict=True):
            for p in bespoke:
                add_row(split, p, resp, "shell", p)
        for k, tmpl in enumerate(exp_f["train"]):
            add_row("train", tmpl.format(x=cmds[k % len(cmds)]), resp, "shell", tmpl)
        for split in ("validation", "test"):
            pool = exp_f[split]
            for k in range(3):
                tmpl = pool[(idx + k) % len(pool)]
                add_row(split, tmpl.format(x=cmds[0]), resp, "shell", tmpl)

    # 3. Language (Antonyms + Grammar/Alphabet) & Knowledge
    ant_f = frames["antonym"]
    for idx, (word, resp) in enumerate(spec["antonym_pairs"]):
        for tmpl in ant_f["train"]:
            add_row("train", tmpl.format(w=word), resp, "language", tmpl)
        for split in ("validation", "test"):
            pool = ant_f[split]
            for k in range(2):
                tmpl = pool[(idx + k) % len(pool)]
                add_row(split, tmpl.format(w=word), resp, "language", tmpl)

    fact_f = frames["fact_q"]
    def_resps = {
        "Person or thing.",
        "Action word.",
        "Describes noun.",
        "Same meaning.",
        "Opposite word.",
        "Pulls mass.",
        "Light to sugar.",
        "Genetic code.",
    }
    for cat in ("language", "knowledge"):
        for idx, (resp, terms, b_tr, b_va, b_te) in enumerate(spec["concepts"][cat]):
            for split, bespoke in zip(SPLITS, (b_tr, b_va, b_te), strict=True):
                for p in bespoke:
                    add_row(split, p, resp, cat, p)
            if resp in def_resps:
                for k in range(16):
                    tmpl = concept_f["train"][(idx * 3 + k * 2) % len(concept_f["train"])]
                    add_row("train", tmpl.format(x=terms[k % len(terms)]), resp, cat, tmpl)
                for split in ("validation", "test"):
                    pool = concept_f[split]
                    for k in range(2):
                        tmpl = pool[(idx + k) % len(pool)]
                        add_row(split, tmpl.format(x=terms[0]), resp, cat, tmpl)
            else:
                for k, tmpl in enumerate(fact_f["train"]):
                    add_row(
                        "train", tmpl.format(x=terms[k % len(terms)]), resp, cat, f"fact:{tmpl}"
                    )
                for split in ("validation", "test"):
                    for tmpl in fact_f[split]:
                        add_row(split, tmpl.format(x=terms[0]), resp, cat, f"fact:{tmpl}")

    # 4. Intent-only Groups (Color Mixing, Dialogue, Limits)
    for key, cat in (("color_mixing", "graphics"), ("dialogue", "dialogue"), ("limits", "limits")):
        for resp, b_tr, b_va, b_te in spec["intents"][key]:
            for split, bespoke in zip(SPLITS, (b_tr, b_va, b_te), strict=True):
                for p in bespoke:
                    add_row(split, p, resp, cat, p)

    # 5. Programmatically Verified Reasoning
    reasoning = build_reasoning_records(spec)
    for split in SPLITS:
        for row in reasoning[split]:
            add_row(split, row["prompt"], row["response"], row["category"], row["family"])

    # Deduplication, Anti-Leakage Sanitization, and Deterministic Balancing
    seen_norm: dict[str, tuple[str, str]] = {}
    seen_loose: dict[str, tuple[str, str]] = {}
    seen_family: dict[str, str] = {}

    cleaned: dict[str, list[dict]] = {s: [] for s in SPLITS}
    for split in SPLITS:
        for row in raw[split]:
            np_key = norm(row["prompt"])
            lp_key = loose_norm(row["prompt"])
            nf_key = norm(row["family"])
            if np_key in seen_norm:
                continue
            if lp_key in seen_loose and (
                seen_loose[lp_key][0] != split or seen_loose[lp_key][1] != row["response"]
            ):
                continue
            if nf_key in seen_family and seen_family[nf_key] != split:
                continue
            seen_norm[np_key] = (split, row["response"])
            seen_loose[lp_key] = (split, row["response"])
            seen_family[nf_key] = split
            cleaned[split].append(row)

    caps = {"train": 44, "validation": 8, "test": 8}
    balanced: dict[str, list[dict]] = {s: [] for s in SPLITS}
    for split in SPLITS:
        by_resp: dict[str, list[dict]] = defaultdict(list)
        for row in cleaned[split]:
            by_resp[row["response"]].append(row)
        cap = caps[split]
        for items in by_resp.values():
            if len(items) <= cap:
                balanced[split].extend(items)
                continue
            pinned = [r for r in items if norm(r["prompt"]) == "list files"]
            others = sorted(
                (r for r in items if norm(r["prompt"]) != "list files"),
                key=lambda r: stable_rank(f"cap:{split}", r),
            )
            by_cat: dict[str, list[dict]] = defaultdict(list)
            for r in others:
                by_cat[r["category"]].append(r)
            selected = list(pinned)
            cat_names = sorted(by_cat)
            cursor = 0
            while len(selected) < cap and any(by_cat.values()):
                c = cat_names[cursor % len(cat_names)]
                if by_cat[c]:
                    selected.append(by_cat[c].pop(0))
                cursor += 1
            balanced[split].extend(selected)

    train_responses = {r["response"] for r in balanced["train"]}
    for split in ("validation", "test"):
        balanced[split] = [r for r in balanced[split] if r["response"] in train_responses]

    for split in SPLITS:
        balanced[split].sort(key=lambda r: stable_rank(f"order:{split}", r))

    return balanced


# Independent Automated Verification & Audit Suite


def verify_arithmetic_prompt(prompt: str, response: str) -> str | None:
    p = prompt.strip().lower()
    if re.search(r"(/\s*0\b|divided by\s+(0|zero)\b|divide\s+\d+\s+by\s+(0|zero)\b)", p):
        return None if response == "Undefined." else f"Expected Undefined., got {response!r}"

    m = re.search(r"\b(\d+)\s*([+\-*x/])\s*(\d+)\b", p)
    if m and not any(
        k in p for k in ("rgb", "0x", "0b", "x 256", "256x", "8x8", "1920x", "2^", "^2")
    ):
        a, op, b = int(m.group(1)), m.group(2), int(m.group(3))
        if op == "+":
            exp = str(a + b)
        elif op == "-":
            exp = str(a - b)
        elif op in ("*", "x"):
            exp = str(a * b)
        elif op == "/" and b != 0 and a % b == 0:
            exp = str(a // b)
        else:
            return None
        if response != exp:
            return f"Arithmetic mismatch for {prompt!r}: expected {exp}, got {response}"

    for word, fn in (
        ("plus", lambda a, b: a + b),
        ("minus", lambda a, b: a - b),
        ("times", lambda a, b: a * b),
        ("divided by", lambda a, b: a // b if b != 0 else None),
    ):
        wm = re.search(rf"\b(\d+)\s+{word}\s+(\d+)\b", p)
        if wm:
            a, b = int(wm.group(1)), int(wm.group(2))
            if word == "divided by" and b == 0:
                continue
            exp = str(fn(a, b))
            if response != exp:
                return f"Worded math mismatch for {prompt!r}: expected {exp}, got {response}"

    pm = re.search(r"\b2\^(\d+)\b", p)
    if pm and response != str(2 ** int(pm.group(1))):
        return f"Pow2 mismatch for {prompt!r}: got {response}"

    hm = re.search(r"\b(?:0x|hex\s+)([0-9a-f]+)\b", p)
    if hm and response.isdigit() and response != str(int(hm.group(1), 16)):
        return f"Hex mismatch for {prompt!r}: got {response}"

    bm = re.search(r"\b(?:0b|bin\s+|binary\s+)([01]+)\b", p)
    if bm and response.isdigit() and response != str(int(bm.group(1), 2)):
        return f"Bin mismatch for {prompt!r}: got {response}"

    prm = re.search(r"\bis\s+(\d+)\s+(?:a\s+)?prime\b", p)
    if prm and response != ("Yes" if is_prime(int(prm.group(1))) else "No"):
        return f"Prime mismatch for {prompt!r}: got {response}"

    em = re.search(r"\b(\d+)\s+(?:is\s+)?even\b|\bis\s+(\d+)\s+even\b", p)
    if em and response != ("Yes" if int(em.group(1) or em.group(2)) % 2 == 0 else "No"):
        return f"Even mismatch for {prompt!r}: got {response}"

    om = re.search(r"\b(\d+)\s+(?:is\s+)?odd\b|\bis\s+(\d+)\s+odd\b", p)
    if om and response != ("Yes" if int(om.group(1) or om.group(2)) % 2 == 1 else "No"):
        return f"Odd mismatch for {prompt!r}: got {response}"

    return None


def validate_dataset(datasets: dict[str, list[dict]]) -> dict:
    errors: list[str] = []
    seen_prompts: dict[str, tuple[str, str]] = {}
    seen_loose: dict[str, tuple[str, str]] = {}
    seen_families: dict[str, str] = {}
    has_required_ls = False

    for split in SPLITS:
        rows = datasets[split]
        if not rows:
            errors.append(f"Empty split: {split}")
        for idx, row in enumerate(rows):
            if set(row.keys()) != {"prompt", "response", "category", "family"}:
                errors.append(f"{split}[{idx}] bad keys: {row.keys()}")
                continue
            errors.extend(
                f"{split}[{idx}] empty/non-str {key}"
                for key in ("prompt", "response", "category", "family")
                if not isinstance(row[key], str) or not row[key].strip()
            )
            p, r, f = row["prompt"], row["response"], row["family"]
            if not (1 <= len(p) <= MAX_PROMPT) or not (1 <= len(r) <= MAX_RESPONSE):
                errors.append(f"{split}[{idx}] length out of range: {row}")
            if not is_valid_ascii(p, forbid_semicolon=True) or not is_valid_ascii(r):
                errors.append(f"{split}[{idx}] invalid ASCII or ';': {row}")
            if p.startswith("$llm") or r.startswith(">"):
                errors.append(f"{split}[{idx}] forbidden prefix/marker: {row}")

            np_key, lp_key, nf_key = norm(p), loose_norm(p), norm(f)
            if np_key in seen_prompts:
                errors.append(
                    f"Duplicate/leak prompt {np_key!r} across {seen_prompts[np_key][0]} and {split}"
                )
            else:
                seen_prompts[np_key] = (split, r)
            if lp_key in seen_loose:
                prev_s, prev_r = seen_loose[lp_key]
                if prev_s != split or prev_r != r:
                    errors.append(
                        f"Loose leak/conflict {lp_key!r} ({prev_s}:{prev_r!r} vs {split}:{r!r})"
                    )
            else:
                seen_loose[lp_key] = (split, r)
            if nf_key in seen_families and seen_families[nf_key] != split:
                errors.append(f"Family leak {nf_key!r} across {seen_families[nf_key]} and {split}")
            else:
                seen_families[nf_key] = split

            if split == "train" and p == "list files" and r == "ls":
                has_required_ls = True
            if row["category"] in ("reasoning", "limits"):
                math_err = verify_arithmetic_prompt(p, r)
                if math_err:
                    errors.append(f"{split}[{idx}] {math_err}")

    if not has_required_ls:
        errors.append("Missing required train example: 'list files' -> 'ls'")
    train_resps = {r["response"] for r in datasets["train"]}
    for split in ("validation", "test"):
        unseen = {r["response"] for r in datasets[split]} - train_resps
        if unseen:
            errors.append(f"{split} has responses unseen in train: {sorted(unseen)[:5]}")
    if len(train_resps) > 729:
        errors.append(f"Unique train responses ({len(train_resps)}) exceed 6-trit capacity (729)")
    if errors:
        raise ValueError(f"Validation failed with {len(errors)} errors:\n" + "\n".join(errors[:25]))

    train_words = Counter(w for r in datasets["train"] for w in extract_words(r["prompt"]))
    stats = {}
    for split in SPLITS:
        rows = datasets[split]
        cats = Counter(r["category"] for r in rows)
        resps = Counter(r["response"] for r in rows)
        fams = Counter(norm(r["family"]) for r in rows)
        words = Counter(w for r in rows for w in extract_words(r["prompt"]))
        stats[split] = {
            "rows": len(rows),
            "unique_responses": len(resps),
            "unique_families": len(fams),
            "min_resp_count": min(resps.values()),
            "max_resp_count": max(resps.values()),
            "avg_prompt_len": round(sum(len(r["prompt"]) for r in rows) / len(rows), 2),
            "avg_response_len": round(sum(len(r["response"]) for r in rows) / len(rows), 2),
            "chunk_buckets": dict(
                sorted(
                    Counter(
                        "1-8"
                        if len(r["prompt"]) <= 8
                        else "9-16"
                        if len(r["prompt"]) <= 16
                        else "17-24"
                        if len(r["prompt"]) <= 24
                        else "25-35"
                        for r in rows
                    ).items()
                )
            ),
            "categories": dict(sorted(cats.items())),
            "word_coverage_in_train": round(
                100.0
                * sum(c for w, c in words.items() if w in train_words)
                / max(1, sum(words.values())),
                2,
            ),
        }
    return stats


def write_jsonl(datasets: dict[str, list[dict]], output_dir: Path) -> dict[str, str]:
    output_dir.mkdir(parents=True, exist_ok=True)
    hashes = {}
    for split in SPLITS:
        path = output_dir / f"{split}.jsonl"
        raw_bytes = "".join(
            json.dumps(row, ensure_ascii=True) + "\n" for row in datasets[split]
        ).encode("utf-8")
        path.write_bytes(raw_bytes)
        hashes[split] = hashlib.sha256(raw_bytes).hexdigest()
    return hashes


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", type=Path, default=DEFAULT_SPEC)
    parser.add_argument("--output", type=Path, default=DEFAULT_DIR)
    args = parser.parse_args()

    spec = json.loads(args.spec.read_text(encoding="utf-8"))
    datasets = assemble_dataset(spec)
    stats = validate_dataset(datasets)
    hashes = write_jsonl(datasets, args.output)
    print(
        json.dumps(
            {"spec": str(args.spec), "output": str(args.output), "sha256": hashes, "stats": stats},
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
