import random, sys, tempfile, time, types, unittest
try:
    import tkinter
except ImportError:  # headless CI: only the pure layout function is needed
    tk = types.ModuleType("tkinter"); tk.Tk = object; tk.font = types.ModuleType("tkinter.font")
    sys.modules.update({"tkinter": tk, "tkinter.font": tk.font})
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw
from sticker_trade_analyzer.detector import ScreenDetector
from sticker_trade_analyzer.models import Sticker
from sticker_trade_analyzer.overlay import place_labels

def icon(seed):
    r = random.Random(seed)
    im = Image.new("RGBA", (96, 96)); d = ImageDraw.Draw(im)
    color = lambda: tuple(r.randrange(256) for _ in range(3))
    d.ellipse((4, 4, 92, 92), fill=color(), outline="white", width=4)
    for _ in range(6):
        x, y = r.randrange(16, 55), r.randrange(16, 55)
        getattr(d, r.choice(["ellipse", "rectangle"]))((x, y, x + r.randrange(12, 28), y + r.randrange(12, 28)), fill=color())
    return im

class DetectorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory(); items = []
        for i in range(300):
            p = Path(cls.dir.name) / f"s{i}.png"; icon(i).save(p)
            items.append(Sticker(f"s{i}", f"S{i}", "x", 1, 1, None, image_path=str(p)))
        cls.detector = ScreenDetector(items)

    def scene(self, placed):
        screen = Image.new("RGB", (1920, 1080), (60, 90, 70))
        for seed, x, y, size, angle in placed:
            s = icon(seed).resize((size, size)).rotate(angle, Image.Resampling.BICUBIC, expand=True)
            screen.paste(s, (x, y), s)
        return screen

    def check(self, placed):
        start = time.perf_counter(); found = self.detector.detect(np.array(self.scene(placed)))
        print(f"{len(found)}/{len(placed)} {time.perf_counter() - start:.2f}s")
        self.assertEqual(sorted(d.sticker.name for d in found if d.sticker), sorted(f"S{p[0]}" for p in placed))
        for seed, x, y, size, angle in placed:
            r = next(d.rect for d in found if d.sticker and d.sticker.name == f"S{seed}")
            if angle == 0:
                self.assertLessEqual(max(abs(r.x - x - size * 4 / 96), abs(r.y - y - size * 4 / 96)), 5)

    def test_center(self): self.check([(1, 912, 492, 96, 0)])
    def test_corners(self): self.check([(2, 0, 0, 96, 0), (3, 1824, 984, 96, 0)])
    def test_many_scales(self): self.check([(4, 100, 500, 48, 0), (5, 700, 100, 72, 0), (6, 1500, 700, 180, 0)])
    def test_rotation(self): self.check([(7, 300, 300, 96, 20), (8, 1200, 400, 96, -10), (9, 800, 800, 96, 90)])

    def test_lookalikes(self):
        screen = self.scene([(s, 100 + 200 * n, 400, 96, 0) for n, s in enumerate(range(1000, 1008))])
        found = self.detector.detect(np.array(screen))
        print("false positives:", len(found)); self.assertEqual(found, [])

    def test_tracking(self):
        first = self.detector.detect(np.array(self.scene([(10, 500, 500, 96, 0)])))
        start = time.perf_counter()
        moved = self.detector.track(np.array(self.scene([(10, 540, 470, 96, 0)])), first)
        print(f"track {time.perf_counter() - start:.3f}s")
        self.assertEqual((moved[0].rect.x - first[0].rect.x, moved[0].rect.y - first[0].rect.y), (40, -30))

    def test_labels_stay_on_screen(self):
        for x, y in ((0, 0), (1824, 984)):
            sizes = [(160, 22), (200, 22)]
            for (a, b), (w, h) in zip(place_labels(x, y, 96, 96, sizes, 1920, 1080), sizes):
                self.assertTrue(0 <= a <= 1920 - w and 0 <= b <= 1080 - h)
