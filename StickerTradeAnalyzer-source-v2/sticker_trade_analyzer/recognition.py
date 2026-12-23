from __future__ import annotations

import logging
from pathlib import Path

from PIL import Image, ImageChops, ImageFilter, ImageOps, ImageStat

from .models import Recognition, Rect, Sticker

log = logging.getLogger(__name__)


def _dhash(image: Image.Image) -> int:
    pixels = list(image.convert("L").resize((9, 8), Image.Resampling.LANCZOS).get_flattened_data())
    result = 0
    for row in range(8):
        for col in range(8):
            result = (result << 1) | int(pixels[row * 9 + col] > pixels[row * 9 + col + 1])
    return result


def _color_histogram(image: Image.Image) -> tuple[float, ...]:
    # 4 bins per RGB channel. This retains broad colour information while being
    # tolerant of moderate scaling, antialiasing and compression.
    small = image.convert("RGB").resize((24, 24), Image.Resampling.BILINEAR)
    values = [0.0] * 12
    for red, green, blue in small.get_flattened_data():
        for channel, value in enumerate((red, green, blue)):
            values[channel * 4 + min(3, value // 64)] += 1
    total = 24 * 24
    return tuple(value / total for value in values)


def _features(image: Image.Image) -> tuple[int, tuple[float, ...], Image.Image, Image.Image]:
    # Normalize illumination, then retain both broad artwork layout and its edges.
    # This is much less brittle than a tiny grayscale hash alone when Roblox scales
    # the catalog artwork or draws it over a different trade-slot background.
    gray = ImageOps.autocontrast(image.convert("L")).resize((28, 28), Image.Resampling.LANCZOS)
    edges = ImageOps.autocontrast(gray.filter(ImageFilter.FIND_EDGES))
    return _dhash(gray), _color_histogram(image), gray, edges


def _score(first: tuple[int, tuple[float, ...], Image.Image, Image.Image],
           second: tuple[int, tuple[float, ...], Image.Image, Image.Image]) -> float:
    hash_similarity = 1 - (first[0] ^ second[0]).bit_count() / 64
    histogram_similarity = 1 - sum(abs(a - b) for a, b in zip(first[1], second[1])) / 2
    pixel_similarity = 1 - ImageStat.Stat(ImageChops.difference(first[2], second[2])).mean[0] / 255
    edge_similarity = 1 - ImageStat.Stat(ImageChops.difference(first[3], second[3])).mean[0] / 255
    return max(0.0, min(1.0, hash_similarity * 0.20 + histogram_similarity * 0.12 +
                         pixel_similarity * 0.38 + edge_similarity * 0.30))


class StickerMatcher:
    def __init__(self, stickers: list[Sticker]) -> None:
        self.templates: list[tuple[Sticker, tuple[int, tuple[float, ...], Image.Image, Image.Image]]] = []
        for sticker in stickers:
            if not sticker.image_path:
                continue
            try:
                with Image.open(sticker.image_path) as source:
                    template = _icon_region(source.convert("RGBA"))
                    self.templates.append((sticker, _features(template)))
            except (OSError, ValueError):
                log.warning("Skipping unreadable icon: %s", sticker.image_path)

    @property
    def template_count(self) -> int:
        return len(self.templates)

    def recognize(self, screenshot: Image.Image, region: Rect, columns: int, rows: int,
                  threshold: float = 0.72) -> list[Recognition]:
        result: list[Recognition] = []
        cell_index = 0
        for row in range(rows):
            for column in range(columns):
                cell_index += 1
                left = round(column * region.width / columns)
                right = round((column + 1) * region.width / columns)
                top = round(row * region.height / rows)
                bottom = round((row + 1) * region.height / rows)
                tile = screenshot.crop((left, top, right, bottom))
                if not _looks_occupied(tile):
                    continue
                targets = [_features(_tile_icon(tile, scale)) for scale in (0.58, 0.68, 0.78, 0.88)]
                ranked = sorted(((max(_score(target, features) for target in targets), item)
                                 for item, features in self.templates), key=lambda pair: pair[0], reverse=True)
                if not ranked:
                    result.append(Recognition(None, 0.0, cell_index, "Нет загруженных шаблонов"))
                    continue
                confidence, item = ranked[0]
                margin = confidence - (ranked[1][0] if len(ranked) > 1 else 0.0)
                if confidence >= threshold and margin >= 0.018:
                    result.append(Recognition(item, confidence, cell_index))
                else:
                    result.append(Recognition(None, confidence, cell_index,
                                              f"Низкая уверенность/похожие шаблоны (отрыв {margin:.2f})"))
        return result


def _icon_region(image: Image.Image) -> Image.Image:
    # Keep the central artwork and discard much of the cell frame around it.
    side = min(image.size)
    width, height = image.size
    crop_side = max(1, round(side * 0.74))
    left, top = (width - crop_side) // 2, (height - crop_side) // 2
    crop = image.crop((left, top, left + crop_side, top + crop_side))
    background = Image.new("RGBA", (40, 40), (31, 42, 54, 255))
    icon = crop.resize((40, 40), Image.Resampling.LANCZOS)
    return Image.alpha_composite(background, icon).convert("RGB")


def _tile_icon(tile: Image.Image, scale: float) -> Image.Image:
    side = min(tile.size)
    crop_side = max(1, round(side * scale))
    left = (tile.width - crop_side) // 2
    top = (tile.height - crop_side) // 2
    return tile.crop((left, top, left + crop_side, top + crop_side)).convert("RGB")


def _looks_occupied(tile: Image.Image) -> bool:
    if tile.width < 8 or tile.height < 8:
        return False
    width, height = tile.size
    inset = max(1, round(min(width, height) * 0.2))
    center = tile.crop((inset, inset, width - inset, height - inset)).convert("RGB")
    # Compare the icon zone with its border; blank trade slots tend to be uniform.
    border = Image.new("RGB", tile.size, (0, 0, 0))
    border.paste(tile.convert("RGB"), (0, 0))
    border.paste((0, 0, 0), (inset, inset, width - inset, height - inset))
    stat = ImageStat.Stat(border)
    pixels = max(1, width * height - center.width * center.height)
    mean_border = sum(stat.mean) / 3 * (width * height / pixels)
    center_mean = sum(ImageStat.Stat(center).mean) / 3
    # This coarse gate prevents empty cells from being reported as a random icon.
    return abs(center_mean - mean_border) > 9.0 or sum(ImageStat.Stat(center).stddev) > 52

