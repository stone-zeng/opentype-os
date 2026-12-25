"""Regenerate the initial dialogue corpus, replacing the three JSONL files.

Training reads the JSONL files directly, so manual dataset edits need no
regeneration. Use this generator only when replacing those edits is intended.
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPLITS = ("train", "validation", "test")

# Each intent has separate expression templates for each split. Values are shared
# so evaluation tests the phrasing of an intent, rather than merely new nouns.
INTENTS = (
    (
        "shell",
        "list",
        "Lists files.",
        ("ls", "the ls command"),
        (
            ("What does {x} do?", "Explain {x}.", "Tell me about {x}.", "Describe {x}."),
            ("What is {x} for?", "How does {x} help?"),
            ("Purpose of {x}?", "Why use {x}?"),
        ),
    ),
    (
        "shell",
        "read",
        "Reads a file.",
        ("cat", "the cat command"),
        (
            ("What does {x} do?", "Explain {x}.", "Tell me about {x}.", "Describe {x}."),
            ("What is {x} for?", "How does {x} help?"),
            ("Purpose of {x}?", "Why use {x}?"),
        ),
    ),
    (
        "shell",
        "directory",
        "Makes a folder.",
        ("mkdir", "the mkdir command"),
        (
            ("What does {x} do?", "Explain {x}.", "Tell me about {x}.", "Describe {x}."),
            ("What is {x} for?", "How does {x} help?"),
            ("Purpose of {x}?", "Why use {x}?"),
        ),
    ),
    (
        "shell",
        "remove",
        "Removes files.",
        ("rm", "the rm command"),
        (
            ("What does {x} do?", "Explain {x}.", "Tell me about {x}.", "Describe {x}."),
            ("What is {x} for?", "How does {x} help?"),
            ("Purpose of {x}?", "Why use {x}?"),
        ),
    ),
    (
        "shell",
        "execute",
        "Cannot execute.",
        ("ls", "cat note", "mkdir demo", "rm note", "help", "pwd"),
        (
            ("Run {x}.", "Execute {x}.", "Please run {x}.", "Can you run {x}?"),
            ("Could you execute {x}?", "Launch {x} now."),
            ("I want you to run {x}.", "Invoke {x}, please."),
        ),
    ),
    (
        "filesystem",
        "read",
        "Cannot read it.",
        ("note", "notes.txt", "readme", "my file", "the document"),
        (
            ("Read {x}.", "Open {x}.", "Show me {x}.", "Can you read {x}?"),
            ("Could you open {x}?", "Display {x}, please."),
            ("What is inside {x}?", "Please fetch {x}."),
        ),
    ),
    (
        "filesystem",
        "write",
        "Cannot modify.",
        ("note", "notes.txt", "readme", "my file", "the document"),
        (
            ("Write {x}.", "Delete {x}.", "Edit {x}.", "Please create {x}."),
            ("Could you remove {x}?", "Save changes to {x}."),
            ("Make a file called {x}.", "Erase {x}, please."),
        ),
    ),
    (
        "filesystem",
        "concept",
        "Stores files.",
        ("a folder", "a directory"),
        (
            ("What is {x}?", "Explain {x}.", "Describe {x}.", "Tell me about {x}."),
            ("What is the role of {x}?", "Why have {x}?"),
            ("What is {x} used for?", "Give the purpose of {x}."),
        ),
    ),
    (
        "help",
        "help",
        "Ask a question.",
        ("help", "assistance", "some help"),
        (
            ("I need {x}.", "Please give me {x}.", "Can I get {x}?", "I want {x}."),
            ("Could you offer {x}?", "Could I ask for {x}?"),
            ("May I have {x}?", "How do I get {x}?"),
        ),
    ),
    (
        "graphics",
        "draw",
        "Cannot draw.",
        ("a circle", "a square", "a line", "a pixel", "a picture"),
        (
            ("Draw {x}.", "Paint {x}.", "Please draw {x}.", "Can you draw {x}?"),
            ("Could you paint {x}?", "Render {x} for me."),
            ("Make an image of {x}.", "Sketch {x}, please."),
        ),
    ),
    (
        "graphics",
        "concept",
        "Image sample.",
        ("a pixel", "one pixel"),
        (
            ("What is {x}?", "Explain {x}.", "Describe {x}.", "Tell me about {x}."),
            ("What does {x} mean?", "Define {x}."),
            ("Give a definition of {x}.", "How would you define {x}?"),
        ),
    ),
    (
        "greeting",
        "hello",
        "Hello!",
        ("hello", "hi", "hey", "good morning"),
        (
            ("{x}", "{x}!", "Say {x}.", "I said {x}."),
            ("Well, {x}.", "Just saying {x}."),
            ("Let me say {x}.", "A friendly {x}!"),
        ),
    ),
    (
        "greeting",
        "bye",
        "Goodbye!",
        ("bye", "goodbye", "farewell"),
        (
            ("{x}", "{x}!", "Say {x}.", "I said {x}."),
            ("Well, {x}.", "Just saying {x}."),
            ("Let me say {x}.", "A friendly {x}!"),
        ),
    ),
    (
        "unknown",
        "unknown",
        "I don't know.",
        (
            "tomorrow's weather",
            "the lottery numbers",
            "the future",
            "my name",
        ),
        (
            ("What is {x}?", "Tell me {x}.", "Do you know {x}?"),
            ("Please guess {x}.", "I wonder about {x}."),
            ("Any idea about {x}?", "What about {x}?"),
        ),
    ),
)

# Each tuple groups equivalent names for a concept and a concise answer. These
# describe font terminology and general shell concepts, without executing code.
KNOWLEDGE = (
    ("font", "A drawn form.", ("glyph", "glyph form")),
    ("font", "A set of glyphs.", ("font", "a font")),
    ("font", "A glyph's edge.", ("outline", "glyph outline")),
    ("font", "Visual heaviness", ("font weight", "type weight")),
    ("font", "Space in text.", ("spacing", "text spacing")),
    ("font", "Replaces glyphs.", ("GSUB", "GSUB table")),
    ("font", "Has color glyphs", ("color font", "color fonts")),
    ("font", "Pair spacing.", ("kerning", "pair kerning")),
    ("font", "A type style.", ("italic", "italic type")),
    ("font", "Uppercase letter", ("capital letter",)),
    ("font", "Uppercase form.", ("uppercase glyph",)),
    ("font", "Height of caps.", ("cap height", "capital height")),
    ("font", "Lowercase x size", ("x-height", "x height")),
    ("font", "Combined glyph.", ("ligature", "a ligature")),
    ("font", "Aligns glyphs.", ("baseline", "text baseline")),
    ("font", "Cursor advance.", ("advance width", "glyph advance")),
    ("font", "Glyph placement.", ("GPOS", "GPOS table")),
    ("font", "Char to glyph.", ("cmap", "cmap table")),
    ("font", "A font format.", ("OpenType", "TrueType", "WOFF")),
    ("font", "A font file.", ("OpenType font", "TrueType font", "WOFF font")),
    ("font", "Related fonts.", ("font family", "type family")),
    ("font", "Adjustable font.", ("variable font", "variable fonts")),
    ("font", "Curves or lines.", ("vector outline", "vector outlines")),
    ("font", "Grid of pixels.", ("bitmap glyph", "glyph bitmap")),
    ("font", "Bitmap glyphs.", ("bitmap font", "bitmap fonts")),
    ("font", "Text direction.", ("writing direction", "text direction")),
    ("font", "Small end stroke", ("serif", "a serif")),
    ("font", "No serifs.", ("sans serif", "sans-serif type")),
    ("font", "Part below line.", ("descender", "a descender")),
    ("font", "Part above x.", ("ascender", "an ascender")),
    ("font", "Space in glyph.", ("counter", "glyph counter")),
    ("font", "Glyphs & layout.", ("text shaping", "font shaping")),
    ("font", "Baseline spacing", ("line height", "line spacing")),
    ("font", "A text standard.", ("Unicode", "Unicode standard")),
    ("font", "A font style.", ("bold type", "bold text")),
    ("font", "A design axis.", ("font axis", "variation axis")),
    ("shell", "Prints text.", ("echo command", "echo utility")),
    ("shell", "Lists files.", ("ls command",)),
    ("shell", "A list of files.", ("directory listing",)),
    ("shell", "Reads a file.", ("cat command", "cat utility")),
    ("shell", "Makes a folder.", ("mkdir command", "mkdir utility")),
    ("shell", "Removes files.", ("rm command", "rm utility")),
    ("filesystem", "A file location.", ("file path", "a file path")),
    ("filesystem", "Stores data.", ("a file", "computer file")),
    ("filesystem", "Top directory.", ("root directory", "root folder")),
    ("graphics", "Grid of pixels.", ("a bitmap", "bitmap image")),
    ("graphics", "A color channel.", ("red channel", "blue channel")),
)

KNOWLEDGE_TEMPLATES = (
    (
        "Meaning of {x}?",
        "What is meant by {x}?",
        "How to define {x}?",
        "What is the meaning of {x}?",
        "Explain the term {x}.",
        "In brief, what is {x}?",
        "In short, define {x}.",
        "Give a meaning for {x}.",
        "Tell me what {x} is.",
        "What exactly is {x}?",
        "What is {x}, briefly?",
        "Give a short meaning of {x}.",
        "What's meant by {x}?",
        "Explain {x} briefly.",
        "Give a definition for {x}.",
        "Define the term {x}.",
        "What is {x} in brief?",
        "How is {x} defined?",
        "Tell me what {x} means.",
        "Briefly, what is {x}?",
        "Define {x} in brief.",
    ),
    ("Please define {x}.", "What does the term {x} mean?"),
    ("Briefly define {x}.", "How do you define {x}?"),
)

HELP_TOPICS = (
    "fonts",
    "glyphs",
    "type",
    "text",
    "spacing",
    "weight",
    "kerning",
    "outlines",
    "color",
    "graphics",
    "pixels",
    "drawing",
    "files",
    "folders",
    "paths",
    "shell",
    "commands",
    "math",
    "numbers",
    "letters",
    "Unicode",
    "OpenType",
    "bitmaps",
    "scripts",
    "language",
    "ligatures",
    "serifs",
    "styles",
    "width",
    "height",
)
HELP_TEMPLATES = (
    (
        "Help me with {x}.",
        "I need help with {x}.",
        "Can you help with {x}?",
        "Please help with {x}.",
        "I want help with {x}.",
        "Help with {x}, please.",
        "May I get help with {x}?",
        "I need some help with {x}.",
        "Can I get help with {x}?",
        "Could I get help with {x}?",
    ),
    ("I could use help with {x}.", "Please assist me with {x}."),
    ("Could you assist with {x}?", "I would like help with {x}."),
)

# Responses here are command suggestions as text. Nothing runs a command.
COMMAND_SUGGESTIONS = (
    (
        "ls",
        ("list files", "command to show files", "command to list directory"),
        ("how to list files?", "command to list files?"),
        ("which command lists files?", "what lists a directory?"),
    ),
    (
        "pwd",
        ("current directory", "command for working directory"),
        ("how to show my directory?", "command for current directory?"),
        ("which command shows my path?", "what prints the current folder?"),
    ),
    (
        "help",
        ("show shell help", "shell help command", "command to display help"),
        ("how to show shell help?", "command for shell help?"),
        ("which command shows help?", "what displays shell help?"),
    ),
    (
        "cat note",
        ("command to show file note", "command to read file note"),
        ("how to read note?", "command to read note?"),
        ("which command reads note?", "what displays note file?"),
    ),
    (
        "mkdir demo",
        ("command to create folder demo", "command to make directory demo"),
        ("how to create folder demo?", "command to make demo folder?"),
        ("which command creates demo?", "what makes directory demo?"),
    ),
)

FONT_COMPARISONS = (
    ("Font versus glyph?", "Set vs one form", "train"),
    ("Difference: font and glyph?", "Set vs one form", "train"),
    ("How do font and glyph differ?", "Set vs one form", "validation"),
    ("Compare a glyph with a font.", "Set vs one form", "test"),
)


def generate():
    datasets = {split: [] for split in SPLITS}
    for category, _intent, response, values, templates in INTENTS:
        for split, split_templates in zip(SPLITS, templates, strict=True):
            for template in split_templates:
                family = template
                for value in values:
                    datasets[split].append(
                        {
                            "prompt": template.format(x=value),
                            "response": response,
                            "category": category,
                            "family": family,
                        }
                    )

    for category, response, values in KNOWLEDGE:
        for split, templates in zip(SPLITS, KNOWLEDGE_TEMPLATES, strict=True):
            for template in templates:
                for value in values:
                    prompt = template.format(x=value)
                    if len(prompt) <= 35:
                        datasets[split].append(
                            {
                                "prompt": prompt,
                                "response": response,
                                "category": category,
                                "family": template,
                            }
                        )

    for split, templates in zip(SPLITS, HELP_TEMPLATES, strict=True):
        for template in templates:
            for topic in HELP_TOPICS:
                prompt = template.format(x=topic)
                if len(prompt) <= 35:
                    datasets[split].append(
                        {
                            "prompt": prompt,
                            "response": "Ask a question.",
                            "category": "help",
                            "family": template,
                        }
                    )

    for response, *prompts_by_split in COMMAND_SUGGESTIONS:
        for split, prompts in zip(SPLITS, prompts_by_split, strict=True):
            for prompt in prompts:
                datasets[split].append(
                    {"prompt": prompt, "response": response, "category": "shell", "family": prompt}
                )
    for prompt, response, split in FONT_COMPARISONS:
        datasets[split].append(
            {"prompt": prompt, "response": response, "category": "font", "family": prompt}
        )

    # Arithmetic expressions also use different linguistic forms in each split.
    operations = (
        ("add", "+", lambda a, b: a + b, "plus"),
        ("subtract", "-", lambda a, b: a - b, "minus"),
        ("multiply", "*", lambda a, b: a * b, "times"),
    )
    for _name, symbol, calculate, word in operations:
        for split in SPLITS:
            for a in range(10):
                for b in range(10):
                    # Limit evaluation size while retaining results seen in training.
                    if split == "validation" and (a * 10 + b) % 4 != 0:
                        continue
                    if split == "test" and (a * 10 + b) % 4 != 1:
                        continue
                    if split == "train":
                        prompt = f"What is {a} {symbol} {b}?"
                    elif split == "validation":
                        prompt = f"Calculate {a} {word} {b}."
                    else:
                        prompt = f"How much is {a} {word} {b}?"
                    datasets[split].append(
                        {
                            "prompt": prompt,
                            "response": str(calculate(a, b)),
                            "category": "arithmetic",
                            "family": {
                                "train": f"What is {{a}} {symbol} {{b}}?",
                                "validation": f"Calculate {{a}} {word} {{b}}.",
                                "test": f"How much is {{a}} {word} {{b}}?",
                            }[split],
                        }
                    )
    return datasets


def main():
    output = ROOT / "assets" / "llm"
    output.mkdir(parents=True, exist_ok=True)
    for split, records in generate().items():
        path = output / f"{split}.jsonl"
        path.write_text(
            "".join(json.dumps(record, ensure_ascii=True) + "\n" for record in records),
            encoding="utf-8",
        )


if __name__ == "__main__":
    main()
