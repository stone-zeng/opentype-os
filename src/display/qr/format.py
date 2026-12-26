"""Version 4-L QR geometry and finite-field constants for the font builder."""

SIDE = 33
DATA = 80
ECC = 20
CAPACITY = DATA - 2


def multiply(x: int, y: int) -> int:
    """Multiply two QR field elements modulo x^8 + x^4 + x^3 + x^2 + 1."""
    product = 0
    for _ in range(8):
        if y & 1:
            product ^= x
        x = (x << 1) ^ (0x11D if x & 128 else 0)
        y >>= 1
    return product


def generator() -> list[int]:
    # Multiply by (x + alpha^i) successively, keeping the leading 1 implicit.
    poly = [0] * (ECC - 1) + [1]
    root = 1
    for _ in range(ECC):
        poly = [multiply(x, root) ^ y for x, y in zip(poly, [*poly[1:], 0], strict=True)]
        root = multiply(root, 2)
    return poly


GENERATOR = generator()


def layout() -> tuple[set[tuple[int, int]], list[tuple[int, int, bool]]]:
    """Return fixed black modules and scan positions for MSB-first data bits."""
    fixed = {}
    for i in range(SIDE):
        fixed[i, 6] = fixed[6, i] = i % 2 == 0
    for cx, cy in ((3, 3), (SIDE - 4, 3), (3, SIDE - 4)):
        for y in range(max(0, cy - 4), min(SIDE, cy + 5)):
            for x in range(max(0, cx - 4), min(SIDE, cx + 5)):
                fixed[x, y] = max(abs(cx - x), abs(cy - y)) in (0, 1, 3)
    center = SIDE - 7
    for x in range(center - 2, center + 3):
        for y in range(center - 2, center + 3):
            fixed[x, y] = max(abs(x - center), abs(y - center)) != 1

    # Error correction L, mask 0. Place the two copies, least significant bit first.
    near = [(8, y) for y in (0, 1, 2, 3, 4, 5, 7, 8)] + [(x, 8) for x in (7, 5, 4, 3, 2, 1, 0)]
    far = [(SIDE - i - 1, 8) for i in range(8)] + [(8, i) for i in range(SIDE - 7, SIDE)]
    for i, (a, b) in enumerate(zip(near, far, strict=True)):
        fixed[a] = fixed[b] = bool((0x77C4 >> i) & 1)
    fixed[8, SIDE - 8] = True

    placements = []
    for stripe, right in enumerate(range(SIDE - 1, 0, -2)):
        if right <= 6:
            right -= 1
        for step in range(SIDE):
            y = step if stripe % 2 else SIDE - 1 - step
            for x in (right, right - 1):
                if (x, y) not in fixed:
                    placements.extend([(x, y, (x + y) % 2 == 0)])
    payload = (DATA + ECC) * 8
    assert len(placements) == payload + 7
    for x, y, flip in placements[payload:]:
        fixed[x, y] = flip
    return {cell for cell, dark in fixed.items() if dark}, placements[:payload]
