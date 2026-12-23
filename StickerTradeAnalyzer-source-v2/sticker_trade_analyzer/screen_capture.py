from __future__ import annotations

import ctypes
import logging
import os
from typing import Any
from ctypes import wintypes

from .models import Rect

log = logging.getLogger(__name__)


def enable_dpi_awareness() -> None:
    """Make Tk, Win32 window bounds and MSS use the same physical screen pixels."""
    if os.name != "nt":
        return
    user32 = ctypes.windll.user32
    try:
        # Per-monitor v2 keeps selections aligned across mixed-DPI displays.
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except (AttributeError, OSError):
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except (AttributeError, OSError):
        pass
    try:
        user32.SetProcessDPIAware()
    except (AttributeError, OSError):
        log.debug("Could not enable process DPI awareness", exc_info=True)


def capture(rect: Rect | None = None):
    """Return a detached PIL image; mss import stays lazy for non-capture use."""
    import mss
    from PIL import Image

    with mss.MSS() as sct:
        monitor = (sct.monitors[0] if rect is None else
                   {"left": rect.x, "top": rect.y, "width": rect.width, "height": rect.height})
        shot = sct.grab(monitor)
        return Image.frombytes("RGB", shot.size, shot.rgb)


def virtual_desktop() -> Rect:
    import mss
    with mss.MSS() as sct:
        monitor = sct.monitors[0]
    return Rect(int(monitor["left"]), int(monitor["top"]),
                int(monitor["width"]), int(monitor["height"]))


def roblox_windows() -> list[tuple[str, Rect]]:
    if os.name != "nt":
        return []
    user32 = ctypes.windll.user32
    results: list[tuple[str, Rect]] = []
    enum_callback = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def visit(hwnd: int, _: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        title_buf = ctypes.create_unicode_buffer(512)
        user32.GetWindowTextW(hwnd, title_buf, len(title_buf))
        title = title_buf.value
        if "roblox" not in title.casefold():
            return True
        rect = wintypes.RECT()
        if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            width, height = rect.right - rect.left, rect.bottom - rect.top
            if width > 200 and height > 200:
                results.append((title or "Roblox", Rect(rect.left, rect.top, width, height)))
        return True
    user32.EnumWindows(enum_callback(visit), 0)
    return results

