"""Sample Bad Apple!! as pixel runs, with a calibration card when absent.

See assets/README.md for the input clip's provenance.
"""

import math
from collections.abc import Mapping
from pathlib import Path

import cv2
from cv2.typing import MatLike

from src.display.types import VideoPaths
from src.display.video.codec import pixel_layers


class PixelMovie:
    """Decode a movie at evenly spaced timestamps without reading its audio."""

    def __init__(self, path: Path, fps: int = 10) -> None:
        if fps <= 0:
            raise ValueError("fps must be positive")
        self.path = Path(path)
        self.fps = fps
        self._capture: cv2.VideoCapture | None = None
        self._next = 0
        self._open()
        capture = self._capture
        assert capture is not None
        self._source_fps = capture.get(cv2.CAP_PROP_FPS)
        self._frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        capture.release()
        self._capture = None
        if self._source_fps <= 0 or self._frames <= 0:
            raise ValueError(f"cannot determine movie duration: {self.path}")
        self.count = math.ceil(self._frames * fps / self._source_fps)

    def _open(self) -> None:
        self._capture = cv2.VideoCapture(str(self.path))
        if not self._capture.isOpened():
            self._capture.release()
            self._capture = None
            raise ValueError(f"cannot open movie: {self.path}")
        self._next = 0

    def read(self, i: int) -> MatLike:
        """Return the BGR frame at a sampled timestamp."""
        if not 0 <= i < self.count:
            raise IndexError("movie frame index out of range")
        if self._capture is None:
            self._open()
        capture = self._capture
        assert capture is not None
        target = min(int(i * self._source_fps / self.fps), self._frames - 1)
        if target < self._next or target - self._next > 20:
            if not capture.set(cv2.CAP_PROP_POS_FRAMES, target):
                raise ValueError(f"cannot seek movie to frame {target}")
            self._next = target
        while self._next < target:
            if not capture.grab():
                raise ValueError(f"cannot decode movie frame {target}")
            self._next += 1
        ok, frame = capture.read()
        self._next += 1
        if not ok:
            raise ValueError(f"cannot decode movie frame {target}")
        if i == self.count - 1:
            capture.release()
            self._capture = None
        return frame

    def __call__(self, i: int) -> Mapping[str, VideoPaths]:
        frame = self.read(i)
        gray = cv2.cvtColor(
            cv2.resize(frame, (128, 96), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY
        )
        return {"black": pixel_layers((gray < 128).tolist()).get(True, [])}


CARD_PALETTE = {
    "a": "10151e",
    "b": "eee9dc",
    "c": "e8c45f",
    "d": "6cc5c5",
    "e": "68af78",
    "f": "b874ac",
    "g": "d66c67",
    "h": "607fc1",
    "i": "535b64",
    "j": "949b9c",
    "k": "c6c8c1",
}
CARD_INK = "adfh"


def card(i: int) -> list[str]:
    """Return a television-style color, grayscale, and resolution card."""
    rows = [list("a" * 128) for _ in range(96)]

    def rect(x: int, y: int, w: int, h: int, color: str) -> None:
        for row in rows[y : y + h]:
            row[x : x + w] = [color] * w

    # Thin neutral frame and seven equal-width color bars.
    rect(3, 3, 122, 90, "b")
    rect(5, 5, 118, 86, "a")
    for n, color in enumerate("bcdefgh"):
        rect(8 + 16 * n, 8, 16, 42, color)
    # Registration band, neutral steps, and alternating frequency combs.
    for n, color in enumerate("ahgfedcb"):
        rect(8 + 14 * n, 52, 14, 5, color)
    for n, color in enumerate("aijkb"):
        rect(8 + 12 * n, 61, 12, 11, color)
    rect(72, 61, 48, 11, "b")
    for x in range(72, 88, 2):
        rect(x, 61, 1, 11, "a")
    for x in range(88, 104, 4):
        rect(x, 61, 2, 11, "a")
    for x in range(104, 120, 8):
        rect(x, 61, 4, 11, "a")
    rect(8, 77, 112, 10, "b")
    for y in range(77, 87, 2):
        rect(8, y, 35, 1, "a")
    for y in range(77, 87, 4):
        rect(46, y, 35, 2, "a")
    rect(84, 77, 36, 5, "a")
    return ["".join(row) for row in rows]
