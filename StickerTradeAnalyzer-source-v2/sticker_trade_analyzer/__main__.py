from __future__ import annotations

import logging
from .screen_capture import enable_dpi_awareness


def main() -> None:
    enable_dpi_awareness()
    import tkinter as tk
    from .ui import AnalyzerApp
    root = tk.Tk()
    try:
        AnalyzerApp(root)
        root.mainloop()
    except Exception:
        logging.exception("Application startup failed")
        raise


if __name__ == "__main__":
    main()
