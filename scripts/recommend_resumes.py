from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "jobhunter.sqlite3"
sys.path.insert(0, str(ROOT))

from app.profile.resume_selector import select_resume


def as_text(value) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return " ".join(as_text(item) for item in value)
    if isinstance(value, dict):
        return " ".join(as_text(item) for item in value.values())
    return str(value) if value is not None else ""


def main() -> int:
    if not DB.exists():
        print(f"Banco não encontrado: {DB}")
        return 1

    with sqlite3.connect(DB) as connection:
        rows = connection.execute("""
            SELECT subject, result_json
            FROM processed_emails
            WHERE is_job_opportunity = 1
            ORDER BY analyzed_at DESC
        """).fetchall()

    print(f"OPORTUNIDADES ENCONTRADAS: {len(rows)}")
    print("=" * 60)

    for subject, raw_json in rows:
        try:
            result = json.loads(raw_json)
        except (TypeError, json.JSONDecodeError):
            print(f"\n{subject}\nResultado JSON inválido.")
            continue

        position = as_text(result.get("position"))
        description = as_text(result.get("summary"))
        requirements = as_text(result.get("requirements"))

        decision = select_resume(
            position=position,
            description=description,
            requirements=requirements,
            max_bytes=1024 * 1024,
        )

        print(f"\nVaga: {position or subject}")
        print(f"Empresa: {result.get('company', 'Não identificada')}")
        print(f"Currículo: {decision.category or 'REVISÃO MANUAL'}")
        print(
            f"Pontuação: administrativo={decision.administrative_score} | "
            f"técnico={decision.technical_score}"
        )
        print(f"Revisão necessária: {'SIM' if decision.requires_review else 'NÃO'}")
        print(f"Motivo: {decision.reason}")

        if decision.path:
            print(f"Arquivo: {decision.path}")

    print("\n" + "=" * 60)
    print("SIMULAÇÃO CONCLUÍDA. Nenhum formulário ou candidatura foi enviado.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
