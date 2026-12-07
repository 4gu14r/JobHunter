from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.database.repository import JobHunterRepository
from scripts.process_inbox import process_pending_applications


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Executa oportunidades já colocadas na fila de candidaturas."
    )
    parser.add_argument("--limit", type=int, default=1)
    args = parser.parse_args()

    if args.limit < 1:
        parser.error("--limit deve ser maior que zero.")

    repository = JobHunterRepository()
    print("=== FILA DE CANDIDATURAS DO JOBHUNTER ===")
    print("Estados atuais:", repository.application_stats())
    process_pending_applications(repository, limit=args.limit)
    print("Estados finais:", repository.application_stats())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
