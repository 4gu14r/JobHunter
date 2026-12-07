from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "jobhunter.sqlite3"
sys.path.insert(0, str(ROOT))

from app.browser.browser_use_agent import (
    BrowserUseAgent,
    is_linkedin_url,
    validate_application_url,
)


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def connect():
    connection = sqlite3.connect(DB_PATH, timeout=30)
    connection.row_factory = sqlite3.Row
    return connection


def initialize():
    with connect() as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS browser_inspections (
                message_id TEXT PRIMARY KEY,
                application_url TEXT,
                status TEXT NOT NULL,
                report TEXT,
                error TEXT,
                updated_at TEXT NOT NULL
            )
        """)


def save_status(message_id, url, status, report=None, error=None):
    with connect() as connection:
        connection.execute("""
            INSERT INTO browser_inspections
                (message_id, application_url, status, report, error, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(message_id) DO UPDATE SET
                application_url = excluded.application_url,
                status = excluded.status,
                report = excluded.report,
                error = excluded.error,
                updated_at = excluded.updated_at
        """, (message_id, url, status, report, error, now()))


def get_opportunities():
    with connect() as connection:
        rows = connection.execute("""
            SELECT p.message_id, p.subject, p.result_json,
                   b.status AS inspection_status
            FROM processed_emails p
            LEFT JOIN browser_inspections b
                ON b.message_id = p.message_id
            WHERE p.is_job_opportunity = 1
            ORDER BY p.analyzed_at DESC
        """).fetchall()

    opportunities = []

    for row in rows:
        item = dict(row)
        try:
            item["result"] = json.loads(item.pop("result_json"))
        except (TypeError, json.JSONDecodeError):
            print(f"JSON inválido: {item['message_id']}")
            continue
        opportunities.append(item)

    return opportunities


def requires_login(report):
    text = report.lower()
    indicators = (
        "tela de login",
        "login required",
        "sign in",
        "log in",
        "autenticação necessária",
        "authentication required",
        "requires authentication",
    )
    return any(term in text for term in indicators)


def main():
    parser = argparse.ArgumentParser(
        description="Direciona oportunidades para o fluxo adequado."
    )
    parser.add_argument("--limit", type=int, default=1)
    parser.add_argument("--retry-failed", action="store_true")
    parser.add_argument("--retry-login", action="store_true")
    args = parser.parse_args()

    if args.limit < 1:
        parser.error("--limit deve ser maior que zero.")

    if not DB_PATH.exists():
        print(f"Banco não encontrado: {DB_PATH}")
        return 1

    initialize()
    opportunities = get_opportunities()

    print(f"=== OPORTUNIDADES: {len(opportunities)} ===")

    agent = None
    inspected = 0
    manual = 0
    failed = 0

    for item in opportunities:
        if inspected >= args.limit:
            break

        message_id = item["message_id"]
        result = item["result"]
        url = result.get("application_url")
        status = item.get("inspection_status")

        company = result.get("company") or "Empresa não identificada"
        position = result.get("position") or "Cargo não identificado"

        print("\n----------------------------------------")
        print(f"Empresa: {company}")
        print(f"Cargo: {position}")

        if not url or not isinstance(url, str):
            if status != "skipped_no_url":
                save_status(
                    message_id,
                    None,
                    "skipped_no_url",
                    error="Gemini não encontrou link de candidatura.",
                )
            print("Sem link de candidatura.")
            continue

        if is_linkedin_url(url):
            report = (
                "REVISÃO MANUAL NECESSÁRIA.\n"
                "O link aponta para uma vaga do LinkedIn.\n"
                "Abra a vaga manualmente e verifique:\n"
                "1. Se existe Candidatura simplificada (Easy Apply).\n"
                "2. Se existe Candidatar-se no site da empresa.\n"
                "3. Se houver site externo, utilize o endereço externo "
                "com o inspector do JobHunter.\n"
                "O Browser Use não automatizará ações dentro do LinkedIn."
            )

            if status != "manual_review" or item.get("inspection_status") == "completed":
                save_status(
                    message_id,
                    url,
                    "manual_review",
                    report=report,
                )

            print("DESTINO: LINKEDIN")
            print("Ação: abrir manualmente e verificar Easy Apply ou site externo.")
            manual += 1
            continue

        if status in {"completed", "skipped_no_url", "rejected"}:
            continue

        if status == "login_required" and not args.retry_login:
            print("Aguardando login manual no site externo.")
            continue

        if status == "failed" and not args.retry_failed:
            continue

        try:
            safe_url = validate_application_url(url)
        except ValueError as exc:
            save_status(message_id, url, "rejected", error=str(exc))
            print(f"Link rejeitado: {exc}")
            failed += 1
            continue

        print(f"DESTINO: SITE EXTERNO ({urlsplit(safe_url).hostname})")

        save_status(message_id, safe_url, "processing")

        try:
            if agent is None:
                agent = BrowserUseAgent()

            report = agent.inspect_application_page(safe_url)

            if requires_login(report):
                final_status = "login_required"
            else:
                final_status = "completed"

            save_status(
                message_id,
                safe_url,
                final_status,
                report=report,
            )

            print(f"Estado: {final_status}")
            print("\nRELATÓRIO:")
            print(report)
            inspected += 1

        except Exception as exc:
            save_status(
                message_id,
                safe_url,
                "failed",
                error=f"{type(exc).__name__}: {exc}",
            )
            print(f"Falha: {type(exc).__name__}: {exc}")
            failed += 1
            inspected += 1

    print("\n========== RESUMO ==========")
    print(f"Oportunidades encontradas: {len(opportunities)}")
    print(f"Páginas externas inspecionadas: {inspected}")
    print(f"Vagas aguardando revisão manual no LinkedIn: {manual}")
    print(f"Falhas ou links rejeitados: {failed}")
    print("============================")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
