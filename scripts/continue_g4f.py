from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.apply_g4f import main


if __name__ == "__main__":
    print("Usando o executor único scripts/apply_g4f.py.")
    raise SystemExit(asyncio.run(main()))
