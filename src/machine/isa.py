"""Shared physical geometry and a tiny, build-time two-pass assembler."""

PROMPT = "$"
BASE = 16
BANKS = 32
POOL = 256
ABC = "0123456789ABCDEFGHIJKLMNOPQRSTUV"
# Extend the high digit while keeping the original base-32 addresses.
HIABC = ABC + "WXYZabcdefghijklmnopqrstuvwxyz!#$%()*+,-./:?"
HIABC += "@_[]{}<>|~'&^`=\""
SIZE = 32 * len(HIABC)
BYTES = (0, *range(32, 127))
BRANCH = "JT|&"
IMM = '="\\'


def addr(n: int) -> str:
    return HIABC[n // 32] + ABC[n % 32]


class Image:
    def __init__(self) -> None:
        self.code = ""
        self.labels: dict[str, int] = {}
        self.fixups: list[tuple[int, str]] = []

    def mark(self, name: str) -> None:
        assert name not in self.labels
        self.labels[name] = len(self.code)

    def emit(self, text: str) -> None:
        self.code += text

    def branch(self, op: str, name: str) -> None:
        assert op in BRANCH
        self.emit(op)
        self.fixups.append((len(self.code), name))
        self.emit("??")

    def link(self) -> str:
        code = list(self.code)
        for pos, name in self.fixups:
            code[pos : pos + 2] = addr(self.labels[name])
        assert all(ord(c) in BYTES for c in code)
        if BASE + len(code) >= SIZE:
            raise ValueError(f"Image is too large ({len(code)} bytes)")
        return "".join(code)
