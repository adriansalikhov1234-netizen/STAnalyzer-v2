from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from sticker_trade_analyzer.models import Rect, Sticker
from sticker_trade_analyzer.recognition import StickerMatcher
from sticker_trade_analyzer.settings import Settings
from sticker_trade_analyzer.sticker_database import StickerDatabase
from sticker_trade_analyzer.trade_analyzer import analyze_trade
from sticker_trade_analyzer.value_fetcher import parse_bss_page, parse_records


class TradeAnalyzerTests(unittest.TestCase):
    def sticker(self, slug: str, low: float, high: float, demand: str = "Average") -> Sticker:
        return Sticker(slug, slug, "Bee Stickers", low, high, demand)

    def test_totals_preserve_published_ranges_and_difference(self) -> None:
        a = [(self.sticker("a", 1, 2), 2)]
        b = [(self.sticker("b", 5, 7, "High"), 1)]
        result = analyze_trade(a, b)
        self.assertEqual((result.side_a.low, result.side_a.high), (2, 4))
        self.assertEqual((result.side_b.low, result.side_b.high), (5, 7))
        self.assertEqual((result.difference_low, result.difference_high), (1, 5))
        self.assertEqual(result.status, "W")
        self.assertIn("получает сторона A", result.demand_signal)

    def test_definite_win_and_loss(self) -> None:
        self.assertEqual(analyze_trade([(self.sticker("a", 1, 1), 1)],
                                       [(self.sticker("b", 4, 4), 1)]).status, "W")
        self.assertEqual(analyze_trade([(self.sticker("a", 4, 4), 1)],
                                       [(self.sticker("b", 1, 1), 1)]).status, "L")

    def test_unpriced_item_reduces_confidence_without_fabricating_value(self) -> None:
        unknown = Sticker("unknown", "unknown", "Misc", None, None, None)
        result = analyze_trade([(unknown, 1)], [(self.sticker("b", 1, 2), 1)])
        self.assertEqual(result.side_a.low, 0)
        self.assertEqual(result.side_a.unpriced_count, 1)
        self.assertEqual(result.confidence, "Низкая")

    def test_numeric_demand_is_used_as_a_separate_signal(self) -> None:
        low_demand = Sticker("a", "A", "Services", 1, 1, "0/5")
        high_demand = Sticker("b", "B", "Services", 1, 1, "5/5")
        result = analyze_trade([(low_demand, 1)], [(high_demand, 1)])
        self.assertEqual(result.status, "F")
        self.assertIn("получает сторона A", result.demand_signal)


class DataTests(unittest.TestCase):
    def test_parser_keeps_ranges_and_filters_beequips(self) -> None:
        rows = parse_records([
            {"slug": "round-bee", "name": "Round Bee", "category": "Bee Stickers",
             "valueLow": 1.5, "valueHigh": 2, "demand": "High", "image": "https://example/icon.png",
             "stability": "Rising", "change7d": 3.2},
            {"slug": "service", "name": "Service Sticker", "category": "Services", "value": 1},
            {"slug": "beequip", "name": "Beequip", "category": "Beequips", "value": 90},
            {"slug": "bad", "name": "Bad", "category": "Misc", "valueLow": 4, "valueHigh": 2},
        ])
        self.assertEqual(len(rows), 2)
        self.assertEqual((rows[0].value_low, rows[0].value_high), (1.5, 2.0))
        self.assertEqual(rows[0].demand, "High")
        self.assertEqual((rows[0].stability, rows[0].change_7d), ("Rising", 3.2))

    def test_bss_page_parser_preserves_exact_and_non_numeric_values(self) -> None:
        initial = {"initial": {"Sticker": {"groups": {"Services": {"items": {
            "Service Pack": {"image": "/images/service.webp", "value_min": "1",
                             "value_max": None, "demand": 4,
                             "last_updated": "2026-12-20T00:00:00Z"},
            "Debug Wax": {"image": "/images/debug.webp",
                          "value_min": ">={Bee Cub}+{Noob Cub}", "value_max": None,
                          "demand": 5, "last_updated": "2026-12-21T00:00:00Z"},
        }}}}}}
        rsc = "1f:" + json.dumps(["$", "$21", None, {"children": ["$", "$L28", None, initial]}])
        html = "<html><script>self.__next_f.push(" + json.dumps([1, rsc]) + ")</script></html>"
        items, stamp = parse_bss_page(html)
        service = next(item for item in items if item.name == "Service Pack")
        debug = next(item for item in items if item.name == "Debug Wax")
        self.assertEqual((service.value_low, service.value_high), (1.0, 1.0))
        self.assertEqual(service.demand, "4/5")
        self.assertEqual(service.image_url, "https://bssmvalues.com/images/service.webp")
        self.assertIsNone(debug.value_low)
        self.assertEqual(debug.value_text, ">={Bee Cub}+{Noob Cub}")
        self.assertTrue(stamp.startswith("2026-12-21"))

    def test_settings_reject_duplicate_hotkeys_and_clamp_dimensions(self) -> None:
        settings = Settings(grid_columns=99, grid_rows=0)
        settings.validate()
        self.assertEqual((settings.grid_columns, settings.grid_rows), (8, 1))
        with self.assertRaises(ValueError):
            Settings(hotkeys={"start": "F1", "pause": "F1", "stop": "F3"}).validate()

    def test_sticker_cache_survives_offline_reload(self) -> None:
        class FakeFetcher:
            def fetch(self):
                return ([Sticker("cached", "Cached Service", "Services", 1, 1, "4/5",
                                 note="source note", source_updated_at="2026-12-20T00:00:00Z")],
                        "2026-12-20T00:00:00Z", "BSS Values page")
        with tempfile.TemporaryDirectory() as directory:
            first = StickerDatabase(Path(directory))
            first.refresh(FakeFetcher())
            second = StickerDatabase(Path(directory))
            self.assertEqual(second.source, "BSS Values page")
            self.assertEqual(second.items[0].name, "Cached Service")
            self.assertEqual(second.items[0].source_updated_at, "2026-12-20T00:00:00Z")

    def test_matcher_identifies_exact_cached_template(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "icon.png"
            icon = Image.new("RGB", (64, 64), "#203a7a")
            draw = ImageDraw.Draw(icon)
            draw.ellipse((11, 9, 52, 51), fill="#f2c431", outline="#ffffff", width=3)
            draw.rectangle((24, 23, 39, 55), fill="#d74938")
            icon.save(path)
            item = Sticker("test", "Test Sticker", "Art", 1, 1, "High", image_path=str(path))
            matcher = StickerMatcher([item])
            found = matcher.recognize(icon, Rect(0, 0, 64, 64), 1, 1, threshold=0.5)
            self.assertEqual(len(found), 1)
            self.assertIs(found[0].sticker, item)
            self.assertGreaterEqual(found[0].confidence, 0.5)


if __name__ == "__main__":
    unittest.main()
