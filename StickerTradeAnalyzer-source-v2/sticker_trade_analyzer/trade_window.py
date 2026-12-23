"""Confirm the Trade Offer window and return the yellow item areas of both players."""
from __future__ import annotations

import re
import threading
from dataclasses import dataclass

import cv2
import numpy as np

from .models import Rect

# OpenCV HSV ranges
YELLOW = ((16, 45, 150), (38, 255, 255))
GREEN = ((40, 70, 60), (90, 255, 255))
BLUE = ((95, 90, 60), (130, 255, 255))
RED = (((0, 100, 70), (10, 255, 255)), ((168, 100, 70), (180, 255, 255)))


@dataclass
class TradeLayout:
    yours: list[Rect]
    theirs: list[Rect]
    partner: str
    totals: tuple[Rect, ...] = ()


def crop(frame, r: Rect):
    return frame[r.y:r.y + r.height, r.x:r.x + r.width]


def _share(hsv, *ranges) -> float:
    if not hsv.size:
        return 0.0
    mask = sum((cv2.inRange(hsv, *item) > 0).astype(np.uint8) for item in ranges)
    return float(np.count_nonzero(mask)) / mask.size


def yellow_share(rgb) -> float:
    return _share(cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV), YELLOW) if rgb.size else 0.0


def _boxes(mask, kernel: int):
    closed = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((kernel, kernel), np.uint8))
    contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    return [(cv2.boundingRect(c), cv2.contourArea(c)) for c in contours]


def parse_layout(frame, words: list[tuple[str, Rect]]) -> TradeLayout | None:
    hsv = cv2.cvtColor(frame, cv2.COLOR_RGB2HSV)

    def on(box: Rect, *ranges) -> bool:
        pad = max(2, box.height // 4)
        area = hsv[max(0, box.y - pad):box.y + box.height + pad,
                   max(0, box.x - pad):box.x + box.width + pad]
        return _share(area, *ranges) > 0.35

    compact = [(re.sub(r"[^a-z]", "", text.casefold()), text, box) for text, box in words]
    red = next((b for c, _, b in compact if "youroffer" in c and on(b, *RED)), None)
    green, partner = None, ""
    for c, text, box in compact:
        if c.endswith("offer") and on(box, GREEN):
            partner = re.sub(r"(?i)\W*offer\W*$", "", text).strip() or " ".join(
                t for t, b in words if b.x < box.x and abs(b.y - box.y) < box.height and on(b, GREEN))
            if partner:
                green = box
                break
    if red is None or green is None:
        return None
    if not any("tradeoffer" in c and b.y < min(red.y, green.y) for c, _, b in compact):
        return None

    size = min(red.height, green.height)
    zones: dict[str, list[Rect]] = {"yours": [], "theirs": []}
    for (x, y, w, h), area in _boxes(cv2.inRange(hsv, *YELLOW), 7):
        if w < 2 * size or h < 2 * size or area < 0.6 * w * h:
            continue
        owners = []
        for side, plate in (("yours", red), ("theirs", green)):
            gap = y - (plate.y + plate.height)
            if -plate.height // 2 <= gap <= 4 * plate.height and x <= plate.x + plate.width // 2 <= x + w:
                owners.append((gap, side))
        if owners:
            zones[min(owners)[1]].append(Rect(x, y, w, h))
    if not zones["yours"] or not zones["theirs"]:
        return None

    # The blue sticker panel at the bottom is never part of an offer: cut zones above it.
    widest = max(z.width for side in zones.values() for z in side)
    lowest = max(red.y + red.height, green.y + green.height)
    floor = min([y for (x, y, w, h), _ in _boxes(cv2.inRange(hsv, *BLUE), 15)
                 if w >= widest and y > lowest], default=frame.shape[0])
    for side in zones:
        zones[side] = [Rect(z.x, z.y, z.width, min(z.y + z.height, floor) - z.y)
                       for z in zones[side] if min(z.y + z.height, floor) - z.y >= 2 * size]
    if not zones["yours"] or not zones["theirs"]:
        return None
    return TradeLayout(zones["yours"], zones["theirs"], partner,
                       tuple(b for c, _, b in compact if "total" in c))


class TradeWindow:
    def __init__(self) -> None:
        from rapidocr_onnxruntime import RapidOCR

        self.ocr, self.lock = RapidOCR(), threading.Lock()

    def locate(self, frame) -> TradeLayout | None:
        with self.lock:
            rows, _ = self.ocr(frame)
        words = []
        for points, text, confidence in rows or []:
            if float(confidence) >= 0.45:
                xs, ys = [int(p[0]) for p in points], [int(p[1]) for p in points]
                words.append((str(text), Rect(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))))
        return parse_layout(frame, words)
