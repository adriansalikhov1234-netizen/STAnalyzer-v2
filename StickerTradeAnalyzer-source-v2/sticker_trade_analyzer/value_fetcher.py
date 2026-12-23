from __future__ import annotations

import json
import logging
import re
import unicodedata
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin

import requests

from .models import Sticker

log = logging.getLogger(__name__)
BSS_VALUES_URL = "https://bssmvalues.com/values/stickers"
BSS_BASE_URL = "https://bssmvalues.com"
# Public JSON fallback. The BSS Values page currently has an additional Services
# group which is not present in this index, so the BSS Values page is primary.
INDEX_URL = "https://bss-index.vercel.app/api/v1/items.json"


class ValueFetcher:
    def __init__(self, timeout: float = 15.0) -> None:
        self.timeout = timeout
        self.source = "BSS Values page"

    def fetch(self) -> tuple[list[Sticker], str, str]:
        try:
            response = requests.get(BSS_VALUES_URL, timeout=self.timeout,
                                   headers={"User-Agent": "StickerTradeAnalyzer/0.1"})
            response.raise_for_status()
            stickers, stamp = parse_bss_page(response.text)
            if stickers:
                self.source = "BSS Values page"
                return stickers, stamp, self.source
            raise ValueError("The BSS Values page did not expose sticker groups")
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            log.warning("BSS Values page parsing failed; trying public JSON index: %s", exc)

        response = requests.get(INDEX_URL, timeout=self.timeout,
                               headers={"User-Agent": "StickerTradeAnalyzer/0.1"})
        response.raise_for_status()
        raw = response.json()
        items = parse_records(raw)
        if not items:
            raise ValueError("Both the BSS Values page and JSON index returned no usable items")
        updated = raw.get("updatedAt") or raw.get("updated_at") if isinstance(raw, dict) else None
        stamp = str(updated) if updated else datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.source = "BSS Index API (fallback)"
        return sorted(items, key=lambda row: row.name.casefold()), stamp, self.source


class _ScriptCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.inside_script = False
        self.current: list[str] = []
        self.scripts: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag.casefold() == "script":
            self.inside_script = True
            self.current = []

    def handle_endtag(self, tag: str) -> None:
        if tag.casefold() == "script" and self.inside_script:
            self.scripts.append("".join(self.current))
            self.inside_script = False
            self.current = []

    def handle_data(self, data: str) -> None:
        if self.inside_script:
            self.current.append(data)


def parse_bss_page(html: str) -> tuple[list[Sticker], str]:
    """Read the structured initial data embedded by the BSS Values page."""
    groups = _extract_sticker_groups(html)
    if not groups:
        raise ValueError("Could not find the page's embedded Sticker groups")
    output: list[Sticker] = []
    used_slugs: set[str] = set()
    stamps: list[str] = []
    for category, group in groups.items():
        if not isinstance(group, dict) or not isinstance(group.get("items"), dict):
            continue
        for name, record in group["items"].items():
            if not isinstance(name, str) or not name.strip() or not isinstance(record, dict):
                continue
            raw_low = record.get("value_min")
            raw_high = record.get("value_max")
            low, high = _number(raw_low), _number(raw_high)
            value_text = None
            # On the BSS Values page a numeric min with null max is displayed as
            # a single exact price. Text values such as the Debug Wax formula are
            # not numeric prices and remain unpriced for trade calculations.
            if low is not None and raw_high is None:
                high = low
            elif low is None:
                value_text = _string_or_none(raw_low) or _string_or_none(raw_high)
            if low is not None and high is not None and low > high:
                log.warning("Skipping invalid price band for %s", name)
                continue
            base_slug = _slug(name)
            slug = base_slug
            if slug in used_slugs:
                slug = f"{_slug(category)}-{base_slug}"
            used_slugs.add(slug)
            image = _string_or_none(record.get("image"))
            image_url = urljoin(BSS_BASE_URL, image) if image else None
            demand = _demand_text(record.get("demand"))
            updated = _string_or_none(record.get("last_updated"))
            if updated:
                stamps.append(updated)
            output.append(Sticker(
                slug=slug,
                name=name.strip(),
                category=str(category),
                value_low=low,
                value_high=high,
                demand=demand,
                image_url=image_url,
                stability=None,
                value_text=value_text,
                note=_string_or_none(record.get("note")),
                source_updated_at=updated,
            ))
    if not output:
        raise ValueError("The page's Sticker groups contained no usable item records")
    stamp = max(stamps) if stamps else datetime.now(timezone.utc).isoformat(timespec="seconds")
    return sorted(output, key=lambda row: row.name.casefold()), stamp


def _extract_sticker_groups(html: str) -> dict[str, Any] | None:
    parser = _ScriptCollector()
    parser.feed(html)
    decoder = json.JSONDecoder()
    for script in parser.scripts:
        position = 0
        while True:
            start = script.find("self.__next_f.push(", position)
            if start < 0:
                break
            start += len("self.__next_f.push(")
            try:
                value, end = decoder.raw_decode(script, start)
            except json.JSONDecodeError:
                position = start
                continue
            position = end
            if not isinstance(value, list) or len(value) < 2 or not isinstance(value[1], str):
                continue
            payload = value[1]
            if "groups" not in payload or "Sticker" not in payload or ":" not in payload:
                continue
            try:
                root = json.loads(payload.split(":", 1)[1])
            except json.JSONDecodeError:
                continue
            initial = _find_initial(root)
            sticker = initial.get("Sticker") if initial else None
            groups = sticker.get("groups") if isinstance(sticker, dict) else None
            if isinstance(groups, dict):
                return groups
    return None


def _find_initial(value: Any) -> dict[str, Any] | None:
    if isinstance(value, dict):
        candidate = value.get("initial")
        if isinstance(candidate, dict) and isinstance(candidate.get("Sticker"), dict):
            return candidate
        for child in value.values():
            found = _find_initial(child)
            if found is not None:
                return found
    elif isinstance(value, list):
        for child in value:
            found = _find_initial(child)
            if found is not None:
                return found
    return None


def parse_records(raw: Any) -> list[Sticker]:
    """Parse the documented BSS Index API shape for the fallback path."""
    if isinstance(raw, list):
        rows = raw
    elif isinstance(raw, dict):
        rows = raw.get("items", raw.get("data", []))
    else:
        rows = []
    values: list[Sticker] = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        category = str(item.get("category", ""))
        if not category.strip() or category.strip().casefold() == "beequips":
            continue
        if not item.get("slug") or not item.get("name"):
            continue
        low = _number(item.get("valueLow", item.get("value")))
        high = _number(item.get("valueHigh", item.get("value")))
        if low is not None and high is not None and low > high:
            continue
        values.append(Sticker(str(item["slug"]), str(item["name"]), category,
                              low, high, _string_or_none(item.get("demand")),
                              _string_or_none(item.get("image")),
                              stability=_string_or_none(item.get("stability")),
                              change_7d=_number(item.get("change7d")),
                              change_30d=_number(item.get("change30d"))))
    return values


def _slug(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode().casefold()
    return re.sub(r"[^a-z0-9]+", "-", normalized).strip("-") or "sticker"


def _number(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, str):
        try:
            number = float(value.strip())
            return number if number >= 0 else None
        except ValueError:
            return None
    return None


def _demand_text(value: Any) -> str | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 5:
        number = f"{value:g}"
        return f"{number}/5"
    return _string_or_none(value)


def _string_or_none(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None

