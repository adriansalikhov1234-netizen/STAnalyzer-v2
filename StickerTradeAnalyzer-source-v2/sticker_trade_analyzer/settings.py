from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .models import Rect


def user_data_dir() -> Path:
    if os.name == "nt":
        root = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    else:
        root = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    path = root / "StickerTradeAnalyzer"
    path.mkdir(parents=True, exist_ok=True)
    return path


@dataclass
class Settings:
    side_a_region: Rect | None = None
    side_b_region: Rect | None = None
    grid_columns: int = 4
    grid_rows: int = 3
    scan_interval_seconds: float = 1.5
    confidence_threshold: float = 0.72
    auto_update_prices: bool = True
    price_update_hours: int = 12
    hotkeys: dict[str, str] | None = None
    always_on_top: bool = False
    compact_mode: bool = True
    theme: str = "Game Center"
    show_overlay: bool = True
    coordinate_version: int = 2

    def __post_init__(self) -> None:
        if self.hotkeys is None:
            self.hotkeys = {"start": "F1", "pause": "F2", "stop": "F3"}

    @classmethod
    def load(cls, path: Path | None = None) -> Settings:
        file = path or user_data_dir() / "settings.json"
        if not file.exists():
            return cls()
        try:
            raw: dict[str, Any] = json.loads(file.read_text(encoding="utf-8"))
            if int(raw.get("coordinate_version", 1)) < 2:
                # Old releases mixed DPI-scaled Tk points with desktop pixels.
                # Those rectangles can silently point at a different window.
                raw["side_a_region"] = None
                raw["side_b_region"] = None
                raw["confidence_threshold"] = 0.72
                raw["coordinate_version"] = 2
            raw["side_a_region"] = Rect.from_dict(raw.get("side_a_region"))
            raw["side_b_region"] = Rect.from_dict(raw.get("side_b_region"))
            result = cls(**{key: val for key, val in raw.items() if key in cls.__dataclass_fields__})
            result.validate()
            return result
        except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
            return cls()

    def validate(self) -> None:
        self.grid_columns = min(8, max(1, int(self.grid_columns)))
        self.grid_rows = min(8, max(1, int(self.grid_rows)))
        self.scan_interval_seconds = min(20.0, max(0.25, float(self.scan_interval_seconds)))
        self.confidence_threshold = min(0.99, max(0.5, float(self.confidence_threshold)))
        self.price_update_hours = min(168, max(1, int(self.price_update_hours)))
        # Keep older settings files readable after the visual theme refresh.
        if self.theme in {"Brass", "Forest"}:
            self.theme = "Game Center"
        if self.theme not in {"Game Center", "Notebook"}:
            raise ValueError("Theme must be Game Center or Notebook")
        keys = list((self.hotkeys or {}).values())
        if len(set(keys)) != len(keys) or any(key not in {f"F{i}" for i in range(1, 13)} for key in keys):
            raise ValueError("Hotkeys must be unique function keys from F1 through F12")

    def save(self, path: Path | None = None) -> None:
        self.validate()
        file = path or user_data_dir() / "settings.json"
        file.parent.mkdir(parents=True, exist_ok=True)
        data = asdict(self)
        file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

