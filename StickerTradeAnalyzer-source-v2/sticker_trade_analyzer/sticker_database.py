from __future__ import annotations

import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import requests

from .models import Sticker
from .settings import user_data_dir
from .value_fetcher import ValueFetcher

log = logging.getLogger(__name__)


class StickerDatabase:
    def __init__(self, root: Path | None = None) -> None:
        self.root = root or user_data_dir() / "database"
        self.root.mkdir(parents=True, exist_ok=True)
        self.images_dir = self.root / "images"
        self.images_dir.mkdir(exist_ok=True)
        self.cache_file = self.root / "stickers.json"
        self.items: list[Sticker] = []
        self.updated_at: str | None = None
        self.source_updated_at: str | None = None
        self.source = "неизвестен"
        self.load_cache()

    def load_cache(self) -> list[Sticker]:
        if not self.cache_file.exists():
            return self.items
        try:
            raw = json.loads(self.cache_file.read_text(encoding="utf-8"))
            items = [Sticker.from_dict(row) for row in raw.get("items", [])]
            if items:
                self.items = items
                self.updated_at = raw.get("fetched_at")
                self.source_updated_at = raw.get("source_updated_at")
                self.source = raw.get("source", "неизвестен")
        except (OSError, ValueError, TypeError, KeyError) as exc:
            log.exception("Could not load sticker cache: %s", exc)
        return self.items

    def refresh(self, fetcher: ValueFetcher | None = None) -> tuple[int, str, str]:
        """Refresh values immediately; image downloads happen in a second phase."""
        value_fetcher = fetcher or ValueFetcher()
        items, source_stamp, source = value_fetcher.fetch()
        self.items = [Sticker(item.slug, item.name, item.category, item.value_low,
                              item.value_high, item.demand, item.image_url,
                              self._existing_image(item.slug), item.stability,
                              item.change_7d, item.change_30d, item.value_text,
                              item.note, item.source_updated_at)
                      for item in items]
        self.updated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.source_updated_at = source_stamp
        self.source = source
        self._save_cache()
        return len(items), source_stamp, source

    def download_images(self) -> tuple[int, int]:
        """Fill missing icon files after the price catalog is already usable."""
        requested = [item for item in self.items if item.image_url]
        futures_by_slug = {}
        with ThreadPoolExecutor(max_workers=12, thread_name_prefix="sticker-image") as pool:
            futures_by_slug = {
                pool.submit(self._fetch_image, item): item.slug
                for item in requested
                if not item.image_path or not Path(item.image_path).exists()
            }
            image_paths: dict[str, str] = {}
            for future in as_completed(futures_by_slug):
                slug = futures_by_slug[future]
                try:
                    path = future.result()
                    if path:
                        image_paths[slug] = str(path)
                except Exception:
                    log.exception("Image download failed for %s", slug)
        if image_paths:
            self.items = [replace(item, image_path=image_paths.get(item.slug) or item.image_path)
                          for item in self.items]
            self._save_cache()
        cached = sum(bool(item.image_path and Path(item.image_path).exists()) for item in self.items)
        return cached, len(requested)

    def _save_cache(self) -> None:
        payload = {"source_updated_at": self.source_updated_at, "fetched_at": self.updated_at,
                   "source": self.source, "items": [item.to_dict() for item in self.items]}
        temp = self.cache_file.with_suffix(".tmp")
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(self.cache_file)

    def _fetch_image(self, item: Sticker) -> Path | None:
        if not item.image_url or not item.image_url.startswith("https://"):
            return None
        existing = self._existing_image(item.slug)
        if existing:
            return Path(existing)
        response = requests.get(item.image_url, timeout=15,
                                headers={"User-Agent": "StickerTradeAnalyzer/0.1"})
        response.raise_for_status()
        if len(response.content) > 4_000_000:
            raise ValueError("Icon exceeds the 4 MB cache limit")
        extension = ".png"
        content_type = response.headers.get("Content-Type", "").split(";")[0].lower()
        if content_type in ("image/jpeg", "image/webp", "image/gif"):
            extension = {"image/jpeg": ".jpg", "image/webp": ".webp", "image/gif": ".gif"}[content_type]
        path = self.images_dir / f"{_safe_slug(item.slug)}{extension}"
        path.write_bytes(response.content)
        return path

    def _existing_image(self, slug: str) -> str | None:
        for suffix in (".png", ".jpg", ".webp", ".gif"):
            path = self.images_dir / f"{_safe_slug(slug)}{suffix}"
            if path.exists():
                return str(path)
        return None

    def by_name(self, name: str) -> Sticker | None:
        folded = name.casefold()
        return next((item for item in self.items if item.name.casefold() == folded), None)


def _safe_slug(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]", "_", value)

