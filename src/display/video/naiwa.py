"""Trace 402 × 549 RGB frames of Naiwa as layered quadratic paths.

Geometry is centered on the 128 × 96 player canvas.
See assets/README.md for the input clip's provenance.
"""

from collections.abc import Mapping
from typing import cast

import cv2
import numpy as np
from cv2.typing import MatLike
from numpy.typing import NDArray

from src.display.types import VideoPaths
from src.display.video.pixel import PixelMovie
from src.font.color import Gradient

PALETTE = {
    "gold": Gradient("f4b83f", "dc8e2d", "ae601e", clip_above=True),
    "yellow": Gradient("ffdc64", "f3b13b", "c67920", radial=True),
    "light": Gradient("ffef95", "ffd367", "ffb741"),
    "belly": Gradient("fff6df", "efd09a", "ca9459", radial=True),
    "brown": Gradient("906d43", "725031", "4d3118"),
    "green": Gradient("b7d77c", "719557", "345633", radial=True),
    "dark": "281416",
    "white": "fff8e8",
}


def disk(n: int) -> MatLike:
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (n, n))


def clean(
    mask: NDArray[np.bool_], area: int, smooth: int = 3, bridge: int = 3, keep_largest: bool = False
) -> NDArray[np.bool_]:
    m = np.asarray(mask, dtype=np.uint8) * 255
    if bridge:
        m = cv2.morphologyEx(cast(MatLike, m), cv2.MORPH_CLOSE, disk(bridge))
    if smooth:
        m = cv2.morphologyEx(cast(MatLike, m), cv2.MORPH_OPEN, disk(smooth))
    _, labels, stats, _ = cv2.connectedComponentsWithStats(cast(MatLike, m), connectivity=8)
    labels = cast(NDArray[np.int32], labels)
    stats = cast(NDArray[np.int32], stats)
    sizes = stats[:, cv2.CC_STAT_AREA].copy()
    sizes[0] = 0
    if keep_largest:
        area = max(area, int(sizes.max()))
    return sizes[labels] >= area


def filled(mask: NDArray[np.bool_], minimum: int) -> NDArray[np.bool_]:
    m = np.asarray(mask, dtype=np.uint8)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(cast(MatLike, 1 - m), connectivity=8)
    labels = cast(NDArray[np.int32], labels)
    stats = cast(NDArray[np.int32], stats)
    return mask | (stats[:, cv2.CC_STAT_AREA][labels] < minimum)


def paths(
    mask: NDArray[np.bool_], minimum: int = 16, spacing: float = 4.0, *, reverse: bool = False
) -> list[list[tuple[float, ...]]]:
    h, w = mask.shape
    scale = min(128 / w, 96 / h)
    contours, _ = cv2.findContours(
        cast(MatLike, np.uint8(mask)), cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE
    )
    output = []
    for contour in contours:
        if len(contour) < 4 or abs(cv2.contourArea(contour)) < minimum:
            continue
        # Average samples along each contour to keep narrow gaps open.
        xy = contour[:, 0].astype(float)
        if reverse:
            xy = xy[::-1]
        steps = np.linalg.norm(np.roll(xy, -1, axis=0) - xy, axis=1).cumsum()
        n = max(6, round(steps[-1] / spacing))
        t = np.arange(n) * steps[-1] / n
        samples = np.stack(
            [np.interp(t, steps, xy[:, i], period=steps[-1]) for i in (0, 1)], axis=1
        )
        samples = (np.roll(samples, -1, axis=0) + 6 * samples + np.roll(samples, 1, axis=0)) / 8
        samples = (samples + 0.5) * scale + [(128 - w * scale) / 2, 0]
        mid = (samples + np.roll(samples, 1, axis=0)) / 2
        output.append(
            [tuple(mid[0]), *map(tuple, np.column_stack((samples, np.roll(mid, -1, axis=0))))]
        )
    return output


def trace(src: np.ndarray) -> dict[str, list[list[tuple[float, ...]]]]:
    height, width = src.shape[:2]
    soft = cv2.GaussianBlur(src, (5, 5), 0.95)
    r, g, b = soft.astype(np.int16).transpose(2, 0, 1)
    hue, s, _ = cv2.cvtColor(soft, cv2.COLOR_RGB2HSV).transpose(2, 0, 1)
    y = np.arange(height)[:, None] / height
    # Neutral low-saturation pixels at floor level include the cast shadow.
    on_floor = y > 0.845
    candidate = (r - b > 21) | ((r < 135) & (s > 66)) | (r < 65) | ((g > b + 17) & (g > r))
    candidate &= ~on_floor | (s >= 109) | (r < 71)
    body = filled(clean(candidate, 500, 5, 5, True), 600)
    lying = np.argmax(body.any(axis=1)) > height * 0.44
    if lying:
        # The lowest saturated band is the contact edge of the body.
        body = clean(body & ((y < 0.86) | (s > 161) | (r < 62)), 500, 9, 5, True)
        body = filled(body, 450)
    green = clean((g > r - 1) & (g > b + 16) & (r > 24) & body & (g > 54), 55, 3, 5)
    green = filled(green, 550)
    green = cv2.dilate(cast(MatLike, np.uint8(green)), disk(3)).astype(bool) & body
    gray = cv2.cvtColor(src, cv2.COLOR_RGB2GRAY)
    contrast = cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT, disk(13))
    lines = clean((contrast > 43) & (gray < 111) & body & ~on_floor, 20, 0, 3)
    dark = clean(((r < 63) & (g < 50) & (b > g - 18)) & body & ~on_floor, 29, 3, 3)
    mouth = clean((r < 100) & (g < 67) & (b > g - 15) & body, 315, 3, 13)
    # A nearly closed smile can be divided down the middle by the row of teeth.
    smile = clean((gray < 111) & (r - b < 85) & body & (y < 0.31), 285, 3, 11)
    # Joined hands above the head can also form a dark arc, wider than a smile.
    _, regions, boxes, _ = cv2.connectedComponentsWithStats(
        cast(MatLike, smile.astype(np.uint8)), connectivity=8
    )
    for j, (_x0, _y0, w0, h0, _) in enumerate(boxes[1:], 1):
        if 27 <= w0 <= width / 5 and w0 > 1.75 * h0 and (gray[regions == j] < 38).sum() > 20:
            mouth |= regions == j
    mouth = filled(mouth, 550)
    near_mouth = cv2.dilate(cast(MatLike, mouth.astype(np.uint8)), disk(15)).astype(bool)
    R0, G0, B0 = src.astype(np.int16).transpose(2, 0, 1)
    white = clean(
        near_mouth & body & (R0 > 95) & (R0 - B0 < 50) & (G0 > 79) & (R0 >= G0 - 7), 12, 0, 5
    )
    white = clean(white, 25, 0, 3)
    mouth = clean(mouth | white, 245, 3, 9)
    dark = dark | lines
    floor = on_floor & (r < 170) & (r - b < 120)
    hands = (r < 151) & (g < 123) & (r - b < 105) & ((hue >= 16) | (r < 85))
    rim = body & ~cv2.erode(cast(MatLike, np.uint8(body)), disk(53)).astype(bool)
    tips = rim & (r < 157) & (g < 127) & (r - b < 114) & (hue >= 14) & (y < 0.845)
    brown = clean((hands | floor | tips) & body & ~green, 175, 5, 7)
    brown &= ~cv2.dilate(cast(MatLike, np.uint8(mouth)), disk(3)).astype(bool)
    # The raised foot is much narrower when lying down.
    brown = filled(clean(brown, 175, 5 if lying else 9, 3), 180)
    # Filter out the contact shadow under the reclining body.
    n, groups, stats, _ = cv2.connectedComponentsWithStats(
        cast(MatLike, np.uint8(brown)), connectivity=8
    )
    for i in range(1, n):
        x0, y0, w0, h0, a = stats[i]
        if (lying and y0 > height * 0.81 and x0 > width * 0.22) or (
            a < 335 and min(w0, h0) > 15 and not lying
        ):
            brown[groups == i] = False
    dark = clean(dark & body, 21, 0, 3)
    link = cv2.dilate(cast(MatLike, np.uint8(brown)), disk(9)).astype(bool)
    brown = clean(brown | (link & dark & ~green & ~near_mouth), 170, 5, 5)
    # Keep the eyelids and mouth edges. Discard dark dots on the ground.
    dark &= (y < 0.80) | green | near_mouth
    dark = clean(dark, 25, 0, 3)
    lids = clean((gray < 142) & (contrast > 46) & body & (y < 0.30), 12, 0, 3)
    dark |= cv2.dilate(cast(MatLike, lids.astype(np.uint8)), disk(3)).astype(bool) & body
    # Smooth lighting across the body, with small details retained on their own masks.
    warm = cv2.GaussianBlur(soft, (13, 13), 2.7).astype(np.int16)
    R, G, B = warm.transpose(2, 0, 1)
    cream = clean((R - B < 124) & (R > 116) & (G > 81) & body & ~green & ~near_mouth, 1250, 11, 11)
    cream = filled(clean(cream, 2360, 9, 9), 550)
    # Avoid isolated marks in the middle of the belly.
    dark &= ~(cv2.erode(cast(MatLike, np.uint8(cream)), disk(5)).astype(bool) & ~link)
    yellow = clean((G > 136) & body, 580, 11, 11)
    light = clean((G > 186) & (R - B > 100) & body, 550, 11, 9)
    # Keep the flat fallback layers inside the silhouette after closing gaps.
    brown &= body
    cream &= body
    mouth &= body
    white &= body
    result = {
        "gold": paths(body),
        "yellow": paths(filled(yellow, 1390) & body, 300, 7),
        "light": paths(filled(light, 480) & body, 260, 7),
        "belly": paths(cream, 120, 6),
        "brown": paths(brown, 100, 4.5),
        "green": paths(green, 25, 3),
        "dark": paths(dark | mouth, 12, 2.3),
        "white": paths(white, 8, 2.2),
    }

    # Cut white counters out of the same silhouette. Outline the hands and
    # feet like the belly, omitting shadows inside them and hidden belly lines.
    def border(mask: NDArray[np.bool_]) -> NDArray[np.bool_]:
        return mask & ~cv2.erode(cast(MatLike, np.uint8(mask)), disk(5)).astype(bool)

    lines = border(green) | border(brown) | (border(cream) & ~brown)
    features = (dark & (~brown | green | near_mouth)) | mouth
    interior = cv2.erode(cast(MatLike, np.uint8(body)), disk(7)).astype(bool)
    interior &= ~(lines | features) | white
    result["mono"] = [*result["gold"], *paths(interior, 12, 3.8, reverse=True)]
    return result


class NaiwaMovie(PixelMovie):
    """Trace sampled movie frames at the source artwork's resolution."""

    def __call__(self, i: int) -> Mapping[str, VideoPaths]:
        frame = cv2.resize(self.read(i), (402, 549), interpolation=cv2.INTER_CUBIC)
        return trace(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
