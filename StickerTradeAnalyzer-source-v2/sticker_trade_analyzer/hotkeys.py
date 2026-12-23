from __future__ import annotations

import ctypes
import os
import queue
import threading
from ctypes import wintypes


VK = {f"F{i}": 0x70 + i - 1 for i in range(1, 13)}
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
MOD_NOREPEAT = 0x4000


class GlobalHotkeys:
    """Win32 global function-key registration on a dedicated message thread."""
    def __init__(self, keys: dict[str, str], events: queue.Queue[tuple[str, str]]) -> None:
        self.keys = dict(keys)
        self.events = events
        self.thread: threading.Thread | None = None
        self.thread_id = 0
        self.started = threading.Event()

    def start(self) -> None:
        if os.name != "nt":
            self.events.put(("error", "Глобальные горячие клавиши доступны только в Windows."))
            return
        if self.thread and self.thread.is_alive():
            return
        self.started.clear()
        self.thread = threading.Thread(target=self._run, name="global-hotkeys", daemon=True)
        self.thread.start()
        self.started.wait(2.0)

    def stop(self) -> None:
        if os.name == "nt" and self.thread_id:
            ctypes.windll.user32.PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0)
            if self.thread and self.thread.is_alive():
                self.thread.join(timeout=2)
        self.thread_id = 0

    def _run(self) -> None:
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        self.thread_id = kernel32.GetCurrentThreadId()
        # Create the calling thread's message queue before the UI can request stop.
        msg = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        registered: dict[int, str] = {}
        errors: list[str] = []
        for index, (action, key) in enumerate(self.keys.items(), start=1):
            if user32.RegisterHotKey(None, index, MOD_NOREPEAT, VK[key]):
                registered[index] = action
            else:
                errors.append(f"{key} занята другой программой")
        self.events.put(("hotkey_status", "; ".join(errors) if errors else "Горячие клавиши активны"))
        self.started.set()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY:
                    action = registered.get(int(msg.wParam))
                    if action:
                        self.events.put(("hotkey", action))
        finally:
            for index in registered:
                user32.UnregisterHotKey(None, index)
            self.started.set()

