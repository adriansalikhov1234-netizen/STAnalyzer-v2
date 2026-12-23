from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .settings import user_data_dir


class HistoryManager:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or user_data_dir() / "history.json"

    def load(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (OSError, ValueError):
            return []

    def add(self, side_a: list[dict[str, Any]], side_b: list[dict[str, Any]],
            analysis: dict[str, Any]) -> dict[str, Any]:
        entries = self.load()
        item = {"timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "side_a": side_a, "side_b": side_b, "analysis": analysis}
        entries.insert(0, item)
        entries = entries[:1000]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(self.path)
        return item

    def export_csv(self, destination: Path) -> int:
        entries = self.load()
        with destination.open("w", newline="", encoding="utf-8-sig") as file:
            writer = csv.writer(file)
            writer.writerow(["timestamp_utc", "side_a_items", "side_b_items", "side_a_range",
                             "side_b_range", "difference_b_minus_a", "status", "confidence"])
            for row in entries:
                analysis = row.get("analysis", {})
                writer.writerow([
                    row.get("timestamp", ""), _format_items(row.get("side_a", [])),
                    _format_items(row.get("side_b", [])), analysis.get("side_a_range", ""),
                    analysis.get("side_b_range", ""), analysis.get("difference", ""),
                    analysis.get("status", ""), analysis.get("confidence", ""),
                ])
        return len(entries)


def _format_items(items: list[dict[str, Any]]) -> str:
    return "; ".join(f"{item.get('name', '?')} × {item.get('quantity', 0)}" for item in items)

