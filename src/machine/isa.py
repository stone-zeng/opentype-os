"""Shared physical geometry and a tiny, build-time two-pass assembler."""

PROMPT = "$"
BASE = 16
BANKS = 32
BF_BANK = BANKS  # Extra ROM bank, outside the writable directory.
POOL = 256
ABC = "0123456789ABCDEFGHIJKLMNOPQRSTUV"
# Extend the high digit while keeping the original base-32 addresses.
HIABC = ABC + "WXYZabcdefghijklmnopqrstuvwxyz!#$%()*+,-./:?"
HIABC += "@_[]{}<>|~'&^`=\""
SIZE = 32 * len(HIABC)
BYTES = (0, *range(32, 127))
BRANCH = "JT|&"
# In ROM, frequently used shell branches and calls have single-byte
# encodings. Writable programs still use digits as short absolute jumps.
ROM_BRANCHES = {
    "8": ("|", "error"),
    "7": ("&", "draw_number"),
    "6": ("T", "error"),
    "5": ("J", "ok"),
    "4": ("&", "require_end"),
    "3": ("J", "draft_changed"),
    "1": ("&", "one_char"),
}
IMM = '="\\'


def addr(n: int) -> str:
    return HIABC[n // 32] + ABC[n % 32]


class Image:
    def __init__(self) -> None:
        self.code = ""
        self.labels: dict[str, int] = {}
        self.fixups: list[tuple[int, str]] = []
        self.switches: list[int] = []
        self.lines: dict[int, str] = {}

    def mark(self, name: str) -> None:
        assert name not in self.labels
        self.labels[name] = len(self.code)

    def emit(self, text: str) -> None:
        self.code += text

    def puts(self, text: str) -> None:
        """Emit one inline, NUL-terminated line of ROM text."""
        self.lines[len(self.code)] = text
        self.emit(";" + text + "\0")

    def branch(self, op: str, name: str) -> None:
        assert op in BRANCH
        self.emit(op)
        self.target(name)

    def switch(self, cases: dict[str, str], default: str, eof: str) -> None:
        """Branch on the cached byte at X using an inline ROM jump table."""
        self.switches.append(len(self.code))
        self.emit("n")
        self.target(default)
        self.target(eof)
        for char, label in cases.items():
            assert len(char) == 1 and char != "\0"
            self.emit(char)
            self.target(label)
        self.emit("\0")

    def target(self, name: str) -> None:
        self.fixups.append((len(self.code), name))
        self.emit("??")

    def link(self, origin: int = 0) -> str:
        """Resolve each branch to an absolute PC in the common ROM."""
        if origin < 0 or BASE + origin + len(self.code) >= SIZE:
            raise ValueError(f"Image is too large ({len(self.code)} bytes at {origin})")
        code = list(self.code)
        for pos, name in self.fixups:
            code[pos : pos + 2] = addr(origin + self.labels[name])
        assert all(ord(c) in BYTES for c in code)
        return "".join(code)
