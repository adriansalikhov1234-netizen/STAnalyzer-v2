from __future__ import annotations

import logging
import re

import numpy as np
from PIL import Image

from .models import Rect

log = logging.getLogger(__name__)

_YOUR_LABELS = ("your offer", "your items", "your side", "you offer", "your trade")
_THEIR_LABELS = ("their offer", "their items", "their side", "partner offer", "partner items",
                 "their trade", "other offer")
_TRADE_MARKERS = ("trade", "offer", "accept", "decline", "confirm", "counter")


def _normalize(text: str) -> str:
    return re.sub(r"[^a-z ]", " ", text.casefold()).strip()


class TradeDetector:
    """Find Roblox trade panels using on-screen text and derive both offer grids."""

    def __init__(self) -> None:
        from rapidocr_onnxruntime import RapidOCR

        self.ocr = RapidOCR()

    def locate(self, image: Image.Image, window: Rect) -> tuple[Rect, Rect] | None:
        result, _ = self.ocr(np.asarray(image.convert("RGB")))
        if not result:
            return None
        labels: list[tuple[str, Rect, str]] = []
        words: list[tuple[Rect, str]] = []
        markers = 0
        for row in result:
            points, raw_text, confidence = row
            confidence = float(confidence)
            text = _normalize(str(raw_text))
            if confidence < 0.42 or not text:
                continue
            x_values = [float(point[0]) for point in points]
            y_values = [float(point[1]) for point in points]
            box = Rect(round(min(x_values)), round(min(y_values)),
                       max(1, round(max(x_values) - min(x_values))),
                       max(1, round(max(y_values) - min(y_values))))
            if any(marker in text for marker in _TRADE_MARKERS):
                markers += 1
            words.append((box, text))
            if any(label in text for label in _YOUR_LABELS):
                labels.append(("A", box, text))
            elif any(label in text for label in _THEIR_LABELS):
                labels.append(("B", box, text))
            elif "offer" in text:
                labels.append(("A" if box.x + box.width / 2 < image.width / 2 else "B", box, text))

        for first_box, first_text in words:
            for second_box, second_text in words:
                if first_box == second_box or abs(first_box.y - second_box.y) > max(first_box.height, second_box.height):
                    continue
                if abs(first_box.x + first_box.width - second_box.x) > max(100, first_box.height * 7):
                    continue
                combined = _normalize(f"{first_text} {second_text}")
                left = min(first_box.x, second_box.x)
                top = min(first_box.y, second_box.y)
                right = max(first_box.x + first_box.width, second_box.x + second_box.width)
                bottom = max(first_box.y + first_box.height, second_box.y + second_box.height)
                box = Rect(left, top, right - left, bottom - top)
                if any(label in combined for label in _YOUR_LABELS):
                    labels.append(("A", box, combined))
                elif any(label in combined for label in _THEIR_LABELS):
                    labels.append(("B", box, combined))

        if not labels or (not any(side == "A" for side, _, _ in labels) and markers < 2):
            return None
        labels = self._deduplicate(labels)
        your = next((box for side, box, _ in labels if side == "A"), None)
        their = next((box for side, box, _ in labels if side == "B"), None)
        if your is None:
            return None

        width, height = image.size
        panel_width = max(160, round(width * 0.43))
        panel_height = max(120, round(height * 0.34))
        default_y = round(height * 0.28)
        if their is not None:
            same_header_row = abs((your.y + your.height // 2) - (their.y + their.height // 2)) < height * 0.12
            if same_header_row and abs(your.x - their.x) < width * 0.12:
                your_x, their_x = round(width * 0.04), round(width * 0.53)
            else:
                your_x = max(0, min(width - panel_width, your.x - round(width * 0.015)))
                their_x = max(0, min(width - panel_width, their.x - round(width * 0.015)))
            your_y = min(height - panel_height, max(0, your.y + your.height + round(height * 0.015)))
            their_y = min(height - panel_height, max(0, their.y + their.height + round(height * 0.015)))
        else:
            your_x = max(0, min(width - panel_width, your.x - round(width * 0.015)))
            your_y = min(height - panel_height, max(default_y, your.y + your.height + round(height * 0.015)))
            their_x = width - panel_width - round(width * 0.04) if your_x < width // 2 else round(width * 0.04)
            their_y = your_y

        def absolute(x: int, y: int) -> Rect:
            x = max(0, min(width - panel_width, x))
            y = max(0, min(height - panel_height, y))
            return Rect(window.x + x, window.y + y, panel_width, panel_height)

        return absolute(your_x, your_y), absolute(their_x, their_y)

    @staticmethod
    def _deduplicate(labels: list[tuple[str, Rect, str]]) -> list[tuple[str, Rect, str]]:
        result: list[tuple[str, Rect, str]] = []
        for entry in labels:
            side, box, _ = entry
            if any(old_side == side and abs(old_box.x - box.x) < 35 and abs(old_box.y - box.y) < 35
                   for old_side, old_box, _ in result):
                continue
            result.append(entry)
        return result
