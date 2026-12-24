"""Sample local movies as pixel runs or layered quadratic outlines."""

import math
from pathlib import Path

import cv2
import numpy as np

from .codec import pixel_layers

# Ordered from the ground shadow and the body to the smallest dark details.
PALETTE = {
    "gold": "c98612",
    "yellow": "eebc20",
    "light": "f7d75c",
    "belly": "e8d7aa",
    "brown": "705328",
    "green": "779857",
    "dark": "201b17",
    "white": "f7f4e9",
}
INK = ("dark",)


def _paths(mask, scale, offset, min_area=4):
    """Follow both boundaries of each region, preserving hole winding."""
    contours, hierarchy = cv2.findContours(mask, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
    if hierarchy is None:
        return []
    paths = []
    for i, contour in enumerate(contours):
        area = abs(cv2.contourArea(contour))
        if area < min_area:
            continue
        perimeter = cv2.arcLength(contour, True)
        # Cap the number of curve segments on long boundaries.
        desired = max(4, round(perimeter / 8))
        n = next((v for v in (4, 8, 12, 16, 24, 32, 48, 64) if v >= desired), 64)
        points = contour[:, 0, :].astype(np.float64)
        ends = np.roll(points, -1, axis=0)
        lengths = np.linalg.norm(ends - points, axis=1)
        total = lengths.sum()
        if total == 0:
            continue
        distances = np.arange(n) * total / n
        cumulative = np.concatenate(([0.0], np.cumsum(lengths)))
        indices = np.minimum(
            np.searchsorted(cumulative, distances, side="right") - 1, len(points) - 1
        )
        fractions = (distances - cumulative[indices]) / np.maximum(lengths[indices], 1e-9)
        p = points[indices] + (ends[indices] - points[indices]) * fractions[:, None]
        p[:, 0] = p[:, 0] * scale + offset
        p[:, 1] *= scale
        # Quadratics through edge midpoints soften pixel stair-steps while
        # retaining the direction OpenCV assigns to outer and hole contours.
        mids = (p + np.roll(p, 1, axis=0)) / 2
        path = [tuple(mids[0])]
        path.extend((*p[j], *mids[(j + 1) % n]) for j in range(n))
        paths.append(path)
    return paths


def trace(rgb: bytes, width: int, height: int) -> dict[str, list]:
    """Trace an RGB24 frame onto a centered, aspect-preserving 128 × 96 canvas.

    The extra ``mono`` layer is an outlined silhouette and dark internal detail;
    it is intended for the monochrome fallback, not the color palette.
    """
    if width <= 0 or height <= 0 or len(rgb) != width * height * 3:
        raise ValueError("RGB24 buffer size does not match frame dimensions")
    image = np.frombuffer(rgb, dtype=np.uint8).reshape(height, width, 3)
    image = cv2.GaussianBlur(image, (3, 3), 0.65)
    lab = cv2.cvtColor(image, cv2.COLOR_RGB2LAB).astype(np.float32)
    colors = np.array(
        [[int(value[i : i + 2], 16) for i in (0, 2, 4)] for value in PALETTE.values()]
        + [[255, 255, 255]],
        dtype=np.uint8,
    )
    centers = (
        cv2.cvtColor(colors.reshape(1, -1, 3), cv2.COLOR_RGB2LAB).reshape(-1, 3).astype(np.float32)
    )
    # Reduce luminance's influence slightly to preserve the colored regions.
    delta = lab[:, :, None, :] - centers[None, None, :, :]
    delta[:, :, :, 0] *= 0.8
    labels = np.argmin(np.sum(delta * delta, axis=3), axis=2).astype(np.uint8)
    scale = min(128 / width, 96 / height)
    offset = (128 - width * scale) / 2
    kernel = np.ones((3, 3), np.uint8)
    # Build an opaque, continuous silhouette underneath the color regions.
    # Filling its external contour also closes small gaps between color bands.
    candidate = np.uint8((labels != tuple(PALETTE).index("white")) & (labels != len(PALETTE))) * 255
    candidate = cv2.morphologyEx(candidate, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    contours, _ = cv2.findContours(candidate, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    silhouette = np.zeros_like(candidate)
    if contours:
        cv2.drawContours(silhouette, [max(contours, key=cv2.contourArea)], -1, 255, cv2.FILLED)

    result = {"gold": _paths(silhouette, scale, offset)}
    for key in ("yellow", "light", "belly", "brown", "dark", "green"):
        index = tuple(PALETTE).index(key)
        mask = np.uint8(labels == index) * 255
        mask = cv2.bitwise_and(cv2.dilate(mask, kernel), silhouette)
        if key == "green":
            rgb_int = image.astype(np.int16)
            green = (rgb_int[:, :, 1] > rgb_int[:, :, 0] * 1.05) & (
                rgb_int[:, :, 1] > rgb_int[:, :, 2] * 1.05
            )
            mask = cv2.bitwise_and(mask, np.uint8(green) * 255)
        if key == "light":
            mask = cv2.bitwise_and(mask, cv2.erode(silhouette, np.ones((7, 7), np.uint8)))
        result[key] = _paths(mask, scale, offset)

    # Near-white features close to dark marks include the teeth and eye glints.
    dark_index = tuple(PALETTE).index("dark")
    near_dark = cv2.dilate(np.uint8(labels == dark_index) * 255, np.ones((5, 5), np.uint8))
    neutral = (image.min(axis=2) > 150) & ((image.max(axis=2).astype(int) - image.min(axis=2)) < 45)
    white = np.uint8(neutral) * 255
    white = cv2.bitwise_and(cv2.bitwise_and(white, near_dark), silhouette)
    result["white"] = _paths(white, scale, offset, min_area=1)

    border = silhouette - cv2.erode(silhouette, np.ones((5, 5), np.uint8))
    brown_index = tuple(PALETTE).index("brown")
    details = np.uint8((labels == brown_index) | (labels == dark_index)) * 255
    belly_index = tuple(PALETTE).index("belly")
    belly = np.uint8(labels == belly_index) * 255
    belly = cv2.morphologyEx(belly, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    belly_contours, _ = cv2.findContours(belly, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if belly_contours:
        largest = max(belly_contours, key=cv2.contourArea)
        if cv2.contourArea(largest) > width * height * 0.01:
            cv2.drawContours(details, [largest], -1, 255, 2)
    result["mono"] = _paths(cv2.bitwise_or(border, details), scale, offset)
    return result


class Movie:
    """Decode a movie at evenly spaced timestamps without reading its audio."""

    def __init__(self, path: Path, mode: str, fps: int = 10):
        if mode not in ("pixel", "vector") or fps <= 0:
            raise ValueError("mode must be pixel or vector and fps must be positive")
        self.path = Path(path)
        self.mode = mode
        self.fps = fps
        self._capture = None
        self._next = 0
        self._open()
        self._source_fps = self._capture.get(cv2.CAP_PROP_FPS)
        self._frames = int(self._capture.get(cv2.CAP_PROP_FRAME_COUNT))
        self._capture.release()
        self._capture = None
        if self._source_fps <= 0 or self._frames <= 0:
            raise ValueError(f"cannot determine movie duration: {self.path}")
        self.count = math.ceil(self._frames * fps / self._source_fps)

    def _open(self):
        self._capture = cv2.VideoCapture(str(self.path))
        if not self._capture.isOpened():
            self._capture.release()
            self._capture = None
            raise ValueError(f"cannot open movie: {self.path}")
        self._next = 0

    def __call__(self, i: int) -> dict[str, list]:
        if not 0 <= i < self.count:
            raise IndexError("movie frame index out of range")
        if self._capture is None:
            self._open()
        target = min(int(i * self._source_fps / self.fps), self._frames - 1)
        if target < self._next or target - self._next > 20:
            if not self._capture.set(cv2.CAP_PROP_POS_FRAMES, target):
                raise ValueError(f"cannot seek movie to frame {target}")
            self._next = target
        while self._next < target:
            if not self._capture.grab():
                raise ValueError(f"cannot decode movie frame {target}")
            self._next += 1
        ok, frame = self._capture.read()
        self._next += 1
        if not ok:
            raise ValueError(f"cannot decode movie frame {target}")
        if i == self.count - 1:
            self._capture.release()
            self._capture = None
        if self.mode == "pixel":
            gray = cv2.cvtColor(
                cv2.resize(frame, (128, 96), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY
            )
            return {"black": pixel_layers((gray < 128).tolist()).get(True, [])}
        frame = cv2.resize(frame, (352, 480), interpolation=cv2.INTER_AREA)
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        return trace(rgb.tobytes(), 352, 480)
