"""Full-screen sticker detection: contour proposals + masked colour correlation."""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .models import Rect, Sticker

SIDE = 24
ANGLES = (0, -30, -20, -10, 10, 20, 30, 90, 180, 270)
ACCEPT, MARGIN = 0.82, 0.03


class Detection:
    def __init__(self, rect: Rect, sticker: Sticker | None, score: float, patch=None):
        self.rect, self.sticker, self.score, self.patch = rect, sticker, score, patch


def foreground(zone: np.ndarray) -> list[tuple[int, int, int, int]]:
    background = np.median(zone.reshape(-1, 3), axis=0)
    mask = (np.abs(zone - background).max(2) > 45).astype(np.uint8) * 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    return [(x, y, w, h) for x, y, w, h in map(cv2.boundingRect, contours)
            if 20 <= w <= 320 and 20 <= h <= 320]


def unknown_items(zone: np.ndarray, found: list) -> list[tuple[int, int, int, int]]:
    taken = [(d.rect.x, d.rect.y, d.rect.width, d.rect.height) for d in found]
    result = []
    for box in sorted(foreground(zone), key=lambda b: b[2] * b[3], reverse=True):
        if min(box[2:]) >= 32 and not any(_overlap(box, other) > 0.3 for other in taken):
            taken.append(box)
            result.append(box)
    return result


class ScreenDetector:
    def __init__(self, stickers: list[Sticker]) -> None:
        self.items: list[Sticker] = []
        templates, masks = [], []
        for item in stickers:
            if not item.image_path:
                continue
            main = Path(item.image_path)
            # User-supplied in-game shots: images/extra/<slug>/*.png
            for path in [main, *sorted((main.parent / "extra" / main.stem).glob("*.png"))]:
                try:
                    icon = Image.open(path).convert("RGBA")
                except (OSError, ValueError):
                    continue
                for angle in ANGLES:
                    turned = icon.rotate(angle, Image.Resampling.BICUBIC, expand=True)
                    box = turned.getchannel("A").point(lambda a: 255 if a > 40 else 0).getbbox()
                    if not box:
                        continue
                    data = np.asarray(turned.crop(box).resize((SIDE, SIDE)), np.float32)
                    mask = np.repeat((data[..., 3:] > 128).astype(np.float32), 3, 2)
                    count = mask.sum() / 3
                    if count < 20:
                        continue
                    mean = (data[..., :3] * mask).sum((0, 1)) / count
                    value = (data[..., :3] - mean) * mask
                    norm = np.linalg.norm(value)
                    if norm < 1:
                        continue
                    templates.append((value / norm).ravel())
                    masks.append(mask.ravel())
                    self.items.append(item)
        if templates:
            self.t = np.stack(templates).T
            self.m = np.stack(masks).T
            self.counts = self.m.sum(0) / 3

    @staticmethod
    def _proposals(frame: np.ndarray) -> list[tuple[int, int, int, int]]:
        edges = np.max([cv2.Canny(frame[..., c], 50, 130) for c in range(3)], axis=0).astype(np.uint8)
        saturated = cv2.inRange(cv2.cvtColor(frame, cv2.COLOR_RGB2HSV), (0, 90, 60), (180, 255, 255))
        boxes: list[tuple[int, int, int, int]] = []
        for source in (edges, cv2.dilate(edges, np.ones((3, 3), np.uint8)), saturated):
            contours, _ = cv2.findContours(source, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
            for contour in contours:
                x, y, w, h = cv2.boundingRect(contour)
                if 20 <= w <= 320 and 20 <= h <= 320 and 0.4 <= w / h <= 2.5:
                    if not any(_iou((x, y, w, h), other) > 0.85 for other in boxes):
                        boxes.append((x, y, w, h))
        return sorted(boxes, key=lambda b: b[2] * b[3], reverse=True)[:800]

    def detect(self, frame: np.ndarray, plain: bool = False) -> list[Detection]:
        """frame: RGB uint8 array; returned rects are frame coordinates."""
        boxes = self._proposals(frame) if self.items else []
        if plain and self.items:
            boxes = foreground(frame) + boxes
        if not boxes:
            return []
        found = []
        for start in range(0, len(boxes), 200):
            part = boxes[start:start + 200]
            crops = np.stack([cv2.resize(frame[y:y + h, x:x + w], (SIDE, SIDE),
                                         interpolation=cv2.INTER_AREA).astype(np.float32)
                              for x, y, w, h in part])
            flat = crops.reshape(len(part), -1)
            sums = sum((crops[..., c].reshape(len(part), -1) @ self.m[c::3]) ** 2 for c in range(3))
            energy = (flat ** 2) @ self.m - sums / self.counts
            scores = (flat @ self.t) / np.sqrt(np.maximum(energy, 400))
            for box, row in zip(part, scores):
                best = int(row.argmax())
                score, item = float(row[best]), self.items[best]
                if score < ACCEPT:
                    continue
                rival = max((float(row[i]) for i in np.flatnonzero(row > score - MARGIN)
                             if self.items[i].slug != item.slug), default=None)
                found.append((score, box, None if rival is not None else item))
        kept: list[Detection] = []
        taken: list[tuple[int, int, int, int]] = []
        for score, (x, y, w, h), item in sorted(found, key=lambda f: f[0], reverse=True):
            if any(_overlap((x, y, w, h), other) > 0.5 for other in taken):
                continue
            taken.append((x, y, w, h))
            kept.append(Detection(Rect(x, y, w, h), item, score, frame[y:y + h, x:x + w].copy()))
        return kept

    @staticmethod
    def track(frame: np.ndarray, previous: list[Detection], reach: int = 80) -> list[Detection]:
        """Cheap between-scan update: look for each patch near its last position."""
        result = []
        for d in previous:
            r = d.rect
            left, top = max(0, r.x - reach), max(0, r.y - reach)
            area = frame[top:r.y + r.height + reach, left:r.x + r.width + reach]
            if area.shape[0] < r.height or area.shape[1] < r.width:
                continue
            match = cv2.matchTemplate(area, d.patch, cv2.TM_CCOEFF_NORMED)
            _, score, _, (x, y) = cv2.minMaxLoc(match)
            if score >= 0.75:
                result.append(Detection(Rect(left + x, top + y, r.width, r.height),
                                        d.sticker, d.score, d.patch))
        return result


def _intersection(a, b) -> int:
    return (max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])) *
            max(0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])))


def _iou(a, b) -> float:
    common = _intersection(a, b)
    return common / (a[2] * a[3] + b[2] * b[3] - common)


def _overlap(a, b) -> float:
    return _intersection(a, b) / min(a[2] * a[3], b[2] * b[3])
