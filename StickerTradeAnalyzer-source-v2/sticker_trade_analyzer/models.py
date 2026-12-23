from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class Rect:
    x: int
    y: int
    width: int
    height: int

    @classmethod
    def from_dict(cls, value: dict[str, Any] | None) -> Rect | None:
        if not value:
            return None
        rect = cls(*(int(value[key]) for key in ("x", "y", "width", "height")))
        if rect.width <= 0 or rect.height <= 0:
            return None
        return rect

    def to_dict(self) -> dict[str, int]:
        return asdict(self)


@dataclass(frozen=True)
class Sticker:
    slug: str
    name: str
    category: str
    value_low: float | None
    value_high: float | None
    demand: str | None
    image_url: str | None = None
    image_path: str | None = None
    stability: str | None = None
    change_7d: float | None = None
    change_30d: float | None = None
    value_text: str | None = None
    note: str | None = None
    source_updated_at: str | None = None

    @property
    def has_value(self) -> bool:
        return self.value_low is not None and self.value_high is not None

    @property
    def midpoint(self) -> float | None:
        if not self.has_value:
            return None
        return (self.value_low + self.value_high) / 2

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> Sticker:
        return cls(
            slug=str(value["slug"]), name=str(value["name"]),
            category=str(value.get("category", "")),
            value_low=_optional_float(value.get("value_low", value.get("valueLow"))),
            value_high=_optional_float(value.get("value_high", value.get("valueHigh"))),
            demand=value.get("demand"), image_url=value.get("image_url", value.get("image")),
            image_path=value.get("image_path"),
            stability=value.get("stability"),
            change_7d=_optional_float(value.get("change_7d", value.get("change7d"))),
            change_30d=_optional_float(value.get("change_30d", value.get("change30d"))),
            value_text=value.get("value_text"), note=value.get("note"),
            source_updated_at=value.get("source_updated_at"),
        )


def _optional_float(value: Any) -> float | None:
    if isinstance(value, (float, int)) and not isinstance(value, bool):
        return float(value)
    return None


@dataclass(frozen=True)
class Recognition:
    sticker: Sticker | None
    confidence: float
    cell: int
    note: str = ""


@dataclass(frozen=True)
class SideTotal:
    low: float
    high: float
    unpriced_count: int
    demand_mean: float | None

    @property
    def midpoint(self) -> float:
        return (self.low + self.high) / 2


@dataclass(frozen=True)
class TradeAnalysis:
    status: str
    difference_low: float
    difference_high: float
    percentage_difference: float | None
    side_a: SideTotal
    side_b: SideTotal
    confidence: str
    demand_signal: str
    note: str

