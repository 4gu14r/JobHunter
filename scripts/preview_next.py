"""Mostra a próxima vaga da fila sem abrir navegador nem enviar candidatura."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.applications.preview import describe_next, format_preview
from app.database.repository import JobHunterRepository


def main() -> int:
    repository = JobHunterRepository()
    print(format_preview(describe_next(repository)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
