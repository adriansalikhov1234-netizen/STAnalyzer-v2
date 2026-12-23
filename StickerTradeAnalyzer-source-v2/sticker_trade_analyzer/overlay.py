from __future__ import annotations

import ctypes
import tkinter as tk
from tkinter import font as tkfont

from .models import Rect
from .verdict import COLORS


_CLEAR = "#13a7c9"


GAP = 0


class ScreenOverlay:
    """Click-through, transparent labels drawn over recognized trade slots."""

    def __init__(self, root: tk.Tk, desktop: Rect) -> None:
        self.desktop = desktop
        self.window = tk.Toplevel(root)
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        try:
            self.window.attributes("-transparentcolor", _CLEAR)
        except tk.TclError:
            pass
        self.window.geometry(f"{desktop.width}x{desktop.height}{desktop.x:+d}{desktop.y:+d}")
        self.canvas = tk.Canvas(self.window, bg=_CLEAR, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.window.update()  # map it, so Tk creates the top-level wrapper
        self.hwnd = self.window.winfo_id()
        if hasattr(ctypes, "windll"):
            self.hwnd = ctypes.windll.user32.GetAncestor(self.hwnd, 2) or self.hwnd
        self._make_click_through()
        self.excluded = False
        if hasattr(ctypes, "windll"):
            self.excluded = bool(ctypes.windll.user32.SetWindowDisplayAffinity(self.hwnd, 0x11))
        self.label_font = tkfont.Font(root=root, family="Segoe UI", size=10, weight="bold")
        self.hide_for_capture()

    def _make_click_through(self) -> None:
        if not hasattr(ctypes, "windll"):
            return
        user32 = ctypes.windll.user32
        try:
            style = user32.GetWindowLongW(self.hwnd, -20)
            style |= 0x00000020 | 0x00080000 | 0x00000080 | 0x08000000
            user32.SetWindowLongW(self.hwnd, -20, style)
            user32.SetWindowPos(self.hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0020)
        except (AttributeError, OSError):
            pass

    def render(self, marks: list[tuple[Rect, str, str]], badges=()) -> None:
        """marks: (screen rect, price shown above, name shown below)."""
        self.canvas.delete("all")
        for rect, price, name in marks:
            left, top = rect.x - self.desktop.x - GAP, rect.y - self.desktop.y - GAP
            width, height = rect.width + 2 * GAP, rect.height + 2 * GAP
            self.canvas.create_rectangle(left, top, left + width, top + height,
                                         outline="#70f1b2", width=3)
            sizes = [(self.label_font.measure(t) + 12, 22) for t in (price, name)]
            spots = place_labels(left, top, width, height, sizes,
                                 self.desktop.width, self.desktop.height)
            for text, (x, y), (w, h) in zip((price, name), spots, sizes):
                self.canvas.create_rectangle(x, y, x + w, y + h, fill="#15382a", outline="#e1bd68")
                self.canvas.create_text(x + w // 2, y + h // 2, text=text,
                                        fill="#fff4d7", font=self.label_font)
        for rect, letter in badges:
            left, top = rect.x - self.desktop.x, rect.y - self.desktop.y
            self.canvas.create_rectangle(left, top, left + rect.width, top + rect.height,
                                         fill=COLORS[letter], outline="#1b1b1b", width=3)
            self.canvas.create_text(left + rect.width // 2, top + rect.height // 2, text=letter,
                                    fill="#111111", font=("Segoe UI", 20, "bold"))
        if marks or badges:
            self.show_for_capture()
        else:
            self.hide_for_capture()

    def hide_for_capture(self) -> None:
        if hasattr(ctypes, "windll"):
            ctypes.windll.user32.ShowWindow(self.hwnd, 0)

    def show_for_capture(self) -> None:
        if hasattr(ctypes, "windll"):
            ctypes.windll.user32.ShowWindow(self.hwnd, 4)  # SW_SHOWNOACTIVATE
            ctypes.windll.user32.SetWindowPos(self.hwnd, -1, 0, 0, 0, 0,
                                              0x0001 | 0x0002 | 0x0010)

    def close(self) -> None:
        self.window.destroy()


def place_labels(left, top, width, height, sizes, screen_w, screen_h):
    """Price above, name below; at a screen edge stack both on the free side."""
    (pw, ph), (nw, nh) = sizes
    centre = left + width // 2
    price_y, name_y = top - ph - 3, top + height + 3
    if price_y < 0:
        price_y, name_y = top + height + 3, top + height + ph + 6
    elif name_y + nh > screen_h:
        price_y, name_y = top - ph - nh - 6, top - nh - 3
    return [(max(0, min(centre - w // 2, screen_w - w)), y) for w, y in ((pw, price_y), (nw, name_y))]
