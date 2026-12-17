from __future__ import annotations

import argparse
import logging
import os
import re
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv

load_dotenv(PROJECT_ROOT / ".env")

from app.email.gmail import GmailConnector
from app.ai.vacancy_analyzer import VacancyAnalyzer
from app.ai.local_filter import classify_email
from app.database.repository import JobHunterRepository

REQUEST_INTERVAL = 5
MAX_ATTEMPTS = 5


def configure_logging():
    log_dir = PROJECT_ROOT / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.FileHandler(log_dir / "worker.log", encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )


def is_rate_limit(error):
    message = str(error).upper()
    return "429" in message or "RESOURCE_EXHAUSTED" in message


def retry_delay(error):
    message = str(error)

    match = re.search(r"retryDelay['\"]?\s*:\s*['\"](\d+)s", message)
    if match:
        return int(match.group(1)) + 2

    match = re.search(r"retry in ([\d.]+)s", message, re.IGNORECASE)
    if match:
        return int(float(match.group(1))) + 2

    return 30


def local_filter_result(reason):
    return {
        "is_job_opportunity": False,
        "confidence": 100,
        "company": None,
        "position": None,
        "location": None,
        "salary": None,
        "employment_type": None,
        "requirements": [],
        "benefits": [],
        "application_url": None,
        "application_deadline": None,
        "summary": f"Descartado pelo filtro local: {reason}.",
        "missing_information": [],
    }


def process_pending_applications(repository, limit: int = 1) -> None:
    """Apply queued vacancies one at a time; never replay interrupted submissions."""
    from app.browser.browser_use_agent import BrowserUseAgent

    recovered = repository.recover_interrupted_applications()
    if recovered:
        logging.warning(
            "Candidaturas interrompidas movidas para needs_review: %s", recovered
        )

    agent = None
    processed = 0

    while processed < limit:
        item = repository.next_pending_application()
        if item is None:
            break

        message_id = item["message_id"]
        company = item.get("company") or "Empresa não identificada"
        position = item.get("position") or "Cargo não identificado"

        # Uma mesma vaga pode chegar por alertas/e-mails diferentes. A chave
        # message_id impede apenas o mesmo e-mail de ser processado duas vezes;
        # por isso, a URL canônica também precisa ser verificada no worker.
        prior_status = repository.blocking_status_for_url(
            item["application_url"],
            exclude_message_id=message_id,
        )
        if prior_status is not None:
            duplicate_report = (
                "STATUS: needs_review\n"
                "DUPLICATE_APPLICATION_URL: YES\n"
                "Pendências: Já existe outro registro para a mesma URL canônica "
                f"com status {prior_status}. Nenhuma ação de navegador foi iniciada. "
                "Consultar o registro original antes de qualquer nova tentativa."
            )
            repository.finish_application(
                message_id,
                "needs_review",
                report=duplicate_report,
            )
            logging.warning(
                "Candidatura duplicada bloqueada: %s | %s | registro existente: %s",
                company,
                position,
                prior_status,
            )
            processed += 1
            continue

        logging.info("Iniciando candidatura: %s | %s", company, position)
        if not repository.mark_application_processing(message_id):
            logging.warning(
                "Candidatura %s não foi assumida por este worker; ignorando.",
                message_id,
            )
            processed += 1
            continue

        try:
            if agent is None:
                agent = BrowserUseAgent()
            # O pensador recebe padrões agregados do SQLite para evitar repetir
            # estratégias que já falharam neste portal.
            failure_insights = repository.application_failure_insights(limit=10)
            outcome = agent.apply_to_vacancy(
                item["application_url"],
                item["result"],
                failure_insights=failure_insights,
            )
            status = outcome.get("status", "uncertain")
            report = outcome.get("report", "")
            repository.finish_application(message_id, status, report=report)

            logging.info("Resultado da candidatura: %s | %s", status, position)
            if report:
                logging.info("Relatório do agente: %s", report[:5000])

        except KeyboardInterrupt:
            # Leave the row as processing; next run moves it to needs_review
            # instead of risking a duplicate submission.
            raise
        except Exception as error:
            repository.finish_application(
                message_id,
                "failed",
                report="A execução do navegador falhou antes de confirmar o resultado.",
                error=f"{type(error).__name__}: {error}",
            )
            logging.exception("Falha na candidatura: %s", position)

        processed += 1

    logging.info("Estado da fila de candidaturas: %s", repository.application_stats())


def process_cycle(gmail, analyzer, repository, query, max_results, apply_enabled=False, application_limit=1):
    recovered = repository.recover_interrupted()

    if recovered:
        logging.warning("Mensagens recuperadas: %s", recovered)

    messages = gmail.list_recent_messages(
        query=query,
        max_results=max_results,
    )

    added = repository.enqueue(messages)

    logging.info(
        "Encontradas: %s | Adicionadas à fila: %s",
        len(messages),
        added,
    )

    last_request = 0.0

    while True:
        item = repository.next_pending()

        if item is None:
            break

        message_id = item["message_id"]
        subject = item.get("subject") or "(sem assunto)"
        attempt = item["attempts"] + 1

        if item["attempts"] >= MAX_ATTEMPTS:
            repository.mark_failed(
                message_id,
                "Limite de tentativas excedido.",
                retry=False,
            )
            continue

        if not repository.mark_processing(message_id):
            logging.info(
                "Mensagem %s já foi assumida por outro worker; ignorando.",
                message_id,
            )
            continue

        logging.info("Processando: %s (tentativa %s)", subject, attempt)

        try:
            message = gmail.get_message_content(message_id)

            if not message["body"]:
                repository.mark_failed(
                    message_id,
                    "Mensagem sem conteúdo textual.",
                    retry=False,
                )
                continue

            filter_reason = classify_email(
                subject=message["subject"],
                sender=message["sender"],
            )

            if filter_reason:
                result = local_filter_result(filter_reason)
                repository.complete(message, result)
                logging.info("Filtro local: %s | %s", filter_reason, subject)
                continue

            elapsed = time.monotonic() - last_request

            if last_request and elapsed < REQUEST_INTERVAL:
                time.sleep(REQUEST_INTERVAL - elapsed)

            last_request = time.monotonic()

            result = analyzer.analyze_email(
                subject=message["subject"],
                sender=message["sender"],
                body=message["body"],
            )

            repository.complete(message, result)

            # A análise e o resultado já estão persistidos no SQLite. Só agora
            # mover a mensagem para a Lixeira; falha no Gmail não desfaz a análise.
            try:
                gmail.trash_message(message_id)
                logging.info("E-mail analisado movido para a Lixeira: %s", message_id)
            except Exception:
                logging.exception(
                    "Análise salva, mas não foi possível mover o e-mail %s para a Lixeira.",
                    message_id,
                )

            if result.get("is_job_opportunity") is True:
                logging.info(
                    "OPORTUNIDADE: %s | %s",
                    result.get("company"),
                    result.get("position"),
                )
            else:
                logging.info("Não é uma oportunidade.")

        except Exception as error:
            logging.exception("Falha ao processar: %s", subject)

            if attempt >= MAX_ATTEMPTS:
                repository.mark_failed(
                    message_id,
                    str(error),
                    retry=False,
                )
                continue

            delay = (
                retry_delay(error)
                if is_rate_limit(error)
                else min(10 * (2 ** (attempt - 1)), 120)
            )

            repository.mark_failed(
                message_id,
                str(error),
                retry=True,
            )

            logging.warning("Nova tentativa em %s segundos.", delay)
            time.sleep(delay)

    logging.info("Estado da fila de e-mails: %s", repository.queue_stats())

    if apply_enabled:
        recovered_opportunities = repository.enqueue_existing_opportunities()
        if recovered_opportunities:
            logging.info(
                "Oportunidades anteriormente analisadas recuperadas: %s",
                recovered_opportunities,
            )

        process_pending_applications(repository, limit=application_limit)
    else:
        logging.info(
            "Candidaturas aguardando execução: %s. Use --apply para iniciar.",
            repository.application_stats(),
        )


def main():
    parser = argparse.ArgumentParser(
        description="Agente de processamento do JobHunter."
    )

    parser.add_argument("--query", default="newer_than:30d")
    parser.add_argument("--max-results", type=int, default=100)
    parser.add_argument("--watch", action="store_true")
    parser.add_argument("--interval", type=int, default=300)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Executa candidaturas das oportunidades novas, uma por vez.",
    )
    parser.add_argument(
        "--application-limit",
        type=int,
        default=1,
        help="Máximo de candidaturas por ciclo (padrão: 1).",
    )
    parser.add_argument(
        "--show-application-logs",
        action="store_true",
        help="Mostra o histórico de eventos das candidaturas no SQLite.",
    )
    parser.add_argument(
        "--show-failure-insights",
        action="store_true",
        help="Agrupa erros e intervenções recorrentes por portal e motivo.",
    )
    parser.add_argument(
        "--log-limit",
        type=int,
        default=30,
        help="Quantidade máxima de eventos exibidos (padrão: 30).",
    )

    args = parser.parse_args()

    if not 1 <= args.max_results <= 100:
        parser.error("--max-results deve estar entre 1 e 100.")

    if args.interval < 30:
        parser.error("--interval deve ser de pelo menos 30 segundos.")

    if args.application_limit < 1:
        parser.error("--application-limit deve ser maior que zero.")
    if args.log_limit < 1:
        parser.error("--log-limit deve ser maior que zero.")

    if args.show_application_logs or args.show_failure_insights:
        repository = JobHunterRepository()

        if args.show_application_logs:
            events = repository.list_application_logs(limit=args.log_limit)
            print("\n=== HISTÓRICO DE CANDIDATURAS ===")
            if not events:
                print("Ainda não existem eventos registrados.")
            for event in events:
                print(
                    f"[{event['created_at']}] {event['company'] or 'Empresa desconhecida'}"
                    f" | {event['position'] or 'Cargo desconhecido'}"
                )
                print(
                    f"  Resultado: {event['status']} | Etapa: {event['stage']}"
                    f" | Código: {event['reason_code']}"
                )
                print(f"  Motivo: {event['reason']}")
                if event["portal_host"]:
                    print(f"  Portal: {event['portal_host']}")
                if event["error_type"]:
                    print(f"  Erro técnico: {event['error_type']}")
                if event["error_message"]:
                    print(f"  Detalhe: {event['error_message']}")
                if event["evidence"]:
                    print(f"  Evidência: {event['evidence']}")
                if event["suggested_action"]:
                    print(f"  Próxima ação: {event['suggested_action']}")
                print()

        if args.show_failure_insights:
            insights = repository.application_failure_insights(limit=args.log_limit)
            print("\n=== PADRÕES DE FALHA / INTERVENÇÃO ===")
            if not insights:
                print("Ainda não existem falhas ou intervenções registradas.")
            for insight in insights:
                portal = insight["portal_host"] or "portal não identificado"
                print(
                    f"{portal} | {insight['reason_code']} | "
                    f"{insight['occurrences']} ocorrência(s) | "
                    f"última: {insight['last_seen']}"
                )
                print(f"  Próxima ação: {insight['suggested_action']}")

        return

    if os.getenv("JOBHUNTER_ALLOW_GEMINI", "").lower() != "true":
        parser.error("Configure JOBHUNTER_ALLOW_GEMINI=true no arquivo .env.")

    configure_logging()

    gmail = GmailConnector()
    analyzer = VacancyAnalyzer()
    repository = JobHunterRepository()

    logging.info("JobHunter iniciado.")

    while True:
        try:
            process_cycle(
                gmail,
                analyzer,
                repository,
                args.query,
                args.max_results,
                apply_enabled=args.apply,
                application_limit=args.application_limit,
            )
        except KeyboardInterrupt:
            logging.info("JobHunter encerrado.")
            break
        except Exception:
            logging.exception("Erro no ciclo de monitoramento.")

        if not args.watch:
            break

        logging.info("Próxima verificação em %s segundos.", args.interval)
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
