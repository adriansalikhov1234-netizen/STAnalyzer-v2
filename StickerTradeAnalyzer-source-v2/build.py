from __future__ import annotations

import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def main() -> int:
    command = [sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm",
               str(ROOT / "StickerTradeAnalyzer.spec")]
    return subprocess.call(command, cwd=ROOT)


if __name__ == "__main__":
    raise SystemExit(main())
