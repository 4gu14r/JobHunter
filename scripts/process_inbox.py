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
from app.ai.gemini import GeminiTemporaryError
from app.ai.local_filter import (
    classify_email,
    classify_professional_notification,
    detect_specific_job_alert,
)
from app.applications.profile_matcher import normalize_fit_assessment
from app.email.links import choose_application_url
from app.database.repository import JobHunterRepository
from app.profile.profile_store import load_profile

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
        "email_category": "unrelated",
    }


def professional_notification_result(reason: str) -> dict:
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
        "summary": reason,
        "missing_information": [],
        "email_category": "professional_notification",
    }


def apply_specific_job_alert_hint(
    result: dict,
    subject: str,
    message: dict,
    candidate_profile: dict | None,
) -> dict:
    """Prevent a specific single-role alert from being lost as a generic newsletter."""
    hint = detect_specific_job_alert(subject, message.get("sender", ""))
    if not hint:
        return result

    was_job = result.get("is_job_opportunity") is True
    result["is_job_opportunity"] = True
    result["email_category"] = "job_opportunity"
    result["company"] = result.get("company") or hint["company"]
    result["position"] = result.get("position") or hint["position"]
    result["application_url"] = choose_application_url(
        result.get("application_url"),
        message.get("links"),
        message.get("body", ""),
    )
    if not was_job:
        result["confidence"] = max(85, int(result.get("confidence") or 0))
        result["summary"] = (
            "Alerta de vaga individual reconhecido pelo assunto, apesar de o modelo "
            "ter interpretado a mensagem como newsletter. "
            + str(result.get("summary") or "")
        ).strip()
        result["fit_assessment"] = normalize_fit_assessment(
            result,
            candidate_profile,
            {},
        )
    return result


def _verify_gmail_trash_label(gmail, message_id: str, response=None) -> bool:
    labels = set(response.get("labelIds", [])) if isinstance(response, dict) else set()
    if "TRASH" not in labels:
        labels = set(gmail.get_message_labels(message_id))
    return "TRASH" in labels


def move_processed_email_to_trash(gmail, repository, message_id: str) -> bool:
    """Move persisted vacancies and explicitly classified professional notices to Trash."""
    if not repository.is_email_trash_eligible(message_id):
        repository.mark_email_trash_not_required(message_id)
        return False

    try:
        response = gmail.trash_message(message_id)
        if not _verify_gmail_trash_label(gmail, message_id, response):
            raise RuntimeError("Gmail não confirmou a etiqueta TRASH após mover a mensagem.")
        repository.mark_email_trashed(message_id)
        logging.info("E-mail salvo no SQLite e confirmado na Lixeira do Gmail: %s", message_id)
        return True
    except Exception as error:
        repository.mark_email_trash_pending(message_id)
        logging.exception(
            "Resultado salvo no SQLite, mas a Lixeira não foi confirmada; ficará pendente: %s",
            message_id,
        )
        return False


def retry_pending_email_trash(gmail, repository) -> None:
    for message_id in repository.pending_email_trash():
        move_processed_email_to_trash(gmail, repository, message_id)


def repair_processed_email_trash(gmail, repository) -> dict[str, int]:
    """Trash vacancies/professional notices and restore unrelated old messages."""
    eligible_rows = repository.processed_emails_for_trash_audit()
    non_job_rows = repository.processed_non_opportunities_for_restore()
    totals = {
        "eligible_already_in_trash": 0,
        "eligible_moved_to_trash": 0,
        "eligible_failed": 0,
        "non_jobs_restored_to_inbox": 0,
        "non_jobs_already_safe": 0,
        "non_jobs_restore_failed": 0,
    }

    for row in non_job_rows:
        message_id = row["message_id"]
        try:
            labels = set(gmail.get_message_labels(message_id))
            if "TRASH" in labels:
                gmail.restore_message_to_inbox(message_id)
                confirmed_labels = set(gmail.get_message_labels(message_id))
                if "TRASH" in confirmed_labels or "INBOX" not in confirmed_labels:
                    raise RuntimeError(
                        "Gmail não confirmou a restauração da mensagem à Caixa de Entrada."
                    )
                totals["non_jobs_restored_to_inbox"] += 1
            else:
                totals["non_jobs_already_safe"] += 1
            repository.mark_email_trash_not_required(message_id)
        except Exception as error:
            totals["non_jobs_restore_failed"] += 1
            logging.error(
                "Não foi possível restaurar uma mensagem não relacionada a vaga (%s): %s",
                type(error).__name__,
                str(error)[:300],
            )

    for row in eligible_rows:
        message_id = row["message_id"]
        try:
            labels = set(gmail.get_message_labels(message_id))
            if "TRASH" in labels:
                repository.mark_email_trashed(message_id)
                totals["eligible_already_in_trash"] += 1
                continue

            response = gmail.trash_message(message_id)
            if not _verify_gmail_trash_label(gmail, message_id, response):
                raise RuntimeError("Gmail não confirmou a etiqueta TRASH após mover a mensagem.")

            repository.mark_email_trashed(message_id)
            totals["eligible_moved_to_trash"] += 1
        except Exception as error:
            repository.mark_email_trash_pending(message_id)
            totals["eligible_failed"] += 1
            logging.error(
                "Não foi possível confirmar a Lixeira para uma mensagem processada (%s): %s",
                type(error).__name__,
                str(error)[:300],
            )

    print("\n=== RECONCILIAÇÃO SELETIVA DO GMAIL ===")
    print(f"Vagas/notificações profissionais já na Lixeira: {totals['eligible_already_in_trash']}")
    print(f"Vagas/notificações profissionais movidas à Lixeira: {totals['eligible_moved_to_trash']}")
    print(f"Falhas ao mover mensagens profissionais (continuam pendentes): {totals['eligible_failed']}")
    print(f"E-mails sem vaga restaurados à Caixa de Entrada: {totals['non_jobs_restored_to_inbox']}")
    print(f"E-mails sem vaga que já estavam fora da Lixeira: {totals['non_jobs_already_safe']}")
    print(f"Falhas ao restaurar e-mails sem vaga: {totals['non_jobs_restore_failed']}")
    print(f"Mensagens profissionais conferidas: {len(eligible_rows)} | mensagens sem vaga restauráveis verificadas: {len(non_job_rows)}")
    return totals


def log_triage_summary(repository) -> None:
    stats = repository.triage_stats()
    applications = stats["applications"]
    logging.info(
        "Resumo acumulado da triagem: e-mails analisados=%s | e-mails com vaga=%s | "
        "oportunidades distintas=%s | não são vagas=%s | compatíveis (Estágio/Trainee/Júnior/Pleno e perfil)=%s | "
        "fora do perfil/nível=%s | sem aprovação automática=%s | "
        "histórico sem avaliação=%s | vagas sem link=%s | notificações profissionais=%s | e-mails aguardando Lixeira=%s",
        stats["emails_analyzed"],
        stats["opportunity_alerts"],
        stats["opportunities_identified"],
        stats["non_opportunities"],
        stats["fit_apply"],
        stats["fit_skip"],
        stats["fit_review"],
        stats["fit_unassessed"],
        stats["opportunities_without_link"],
        stats["professional_notifications"],
        stats["emails_pending_trash"],
    )
    logging.info(
        "Lixeira confirmada no Gmail=%s | candidaturas confirmadas nesta fila=%s",
        stats["emails_trashed_confirmed"],
        stats["applications_confirmed"],
    )
    logging.info("Fila de candidaturas (etapa futura, não executada nesta triagem): %s", applications)


def print_triage_summary(repository) -> None:
    stats = repository.triage_stats()
    print("\n=== RESUMO DA TRIAGEM — ACUMULADO NO SQLITE ===")
    print(f"E-mails analisados: {stats['emails_analyzed']}")
    print(f"E-mails que continham oportunidade: {stats['opportunity_alerts']}")
    print(f"Oportunidades distintas identificadas: {stats['opportunities_identified']}")
    print(f"E-mails que não são oportunidades: {stats['non_opportunities']}")
    print(f"Notificações profissionais descartáveis: {stats['professional_notifications']}")
    print(f"Compatíveis com o perfil (Estágio/Trainee/Júnior/Pleno): {stats['fit_apply']}")
    print(f"Fora do perfil ou acima do nível permitido: {stats['fit_skip']}")
    print(f"Sem aprovação automática (não vão para candidatura): {stats['fit_review']}")
    print(f"Oportunidades antigas ainda sem avaliação: {stats['fit_unassessed']}")
    print(f"Oportunidades sem link de candidatura: {stats['opportunities_without_link']}")
    print(f"E-mails confirmados na Lixeira do Gmail: {stats['emails_trashed_confirmed']}")
    print(f"Mensagens profissionais aguardando ida à Lixeira: {stats['emails_pending_trash']}")
    print(f"E-mails sem vaga aguardando restauração à Caixa de Entrada: {stats['emails_non_opportunities_awaiting_restore']}")
    print(f"Candidaturas com registro confirmado nesta fila: {stats['applications_confirmed']}")
    print(f"Fila de candidaturas (etapa 6 ainda não executada): {stats['applications']}")


def print_opportunities(repository) -> None:
    opportunities = repository.list_opportunities()
    print("\n=== OPORTUNIDADES DISTINTAS IDENTIFICADAS ===")
    print(f"Total: {len(opportunities)}")
    if not opportunities:
        print("Nenhuma oportunidade identificada.")
        return

    for index, item in enumerate(opportunities, start=1):
        print(
            f"\n{index}. {item['company']} | {item['position']} "
            f"| decisão={item['decision']} | nível={item['seniority']} "
            f"| compatibilidade={item['match_score']}/100 "
            f"| confiança={item['confidence']:.2f} "
            f"| e-mails={item['email_count']}"
        )
        for reason in item["reasons"]:
            print(f"   Motivo: {reason}")
        for requirement in item["missing_requirements"]:
            print(f"   Requisito não comprovado: {requirement}")
        if item["application_url"]:
            print(f"   Link: {item['application_url']}")


def reassess_existing_opportunities(
    analyzer,
    repository,
    candidate_profile: dict,
    limit: int = 100,
) -> int:
    """Re-evaluate saved opportunities with the candidate profile, without opening portals."""
    items = repository.unassessed_opportunities(limit=limit)
    if not items:
        logging.info("Não há oportunidades antigas aguardando avaliação de perfil.")
        return 0

    assessed = 0
    for index, item in enumerate(items):
        result = item["result"]
        fit = analyzer.assess_existing_opportunity(result, candidate_profile)
        result["fit_assessment"] = fit
        repository.save_opportunity_assessment(item["message_id"], result)
        assessed += 1
        logging.info(
            "Etapa 5: %s | %s | decisão=%s | nível=%s | compatibilidade=%s/100",
            result.get("company") or "Empresa desconhecida",
            result.get("position") or "Cargo desconhecido",
            fit["decision"],
            fit["seniority"],
            fit["match_score"],
        )
        if index + 1 < len(items):
            time.sleep(REQUEST_INTERVAL)

    logging.info("Oportunidades antigas reavaliadas: %s", assessed)
    return assessed


def process_pending_applications(repository, limit: int = 1) -> None:
    """Executa somente vagas aprovadas, uma por vez, sem repetir resultados ambíguos."""
    from app.browser.browser_use_agent import BrowserUseAgent
    from app.browser.stagehand_inspector import StagehandStartupError

    recovered = repository.recover_interrupted_applications()
    if recovered:
        logging.warning(
            "Candidaturas interrompidas movidas para needs_review: %s", recovered
        )

    processed = 0
    agent = None

    while processed < limit:
        item = repository.next_pending_application()
        if item is None:
            break

        message_id = item["message_id"]
        company = item.get("company") or "Empresa não identificada"
        position = item.get("position") or "Cargo não identificado"
        application_url = item.get("application_url") or ""
        fit = item.get("result", {}).get("fit_assessment", {})

        prior_status = repository.blocking_status_for_vacancy(
            application_url,
            company=company,
            position=position,
            exclude_message_id=message_id,
        )
        if prior_status is not None:
            duplicate_report = (
                "STATUS: needs_review\n"
                "DUPLICATE_APPLICATION_URL: YES\n"
                "Já existe registro anterior para esta vaga/URL "
                f"(status: {prior_status}). Nenhuma ação de navegador foi iniciada."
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

        if not isinstance(fit, dict) or fit.get("decision") != "apply" or fit.get("seniority") == "senior":
            repository.finish_application(
                message_id,
                "needs_review",
                report=(
                    "STATUS: needs_review\n"
                    "A vaga não possui aprovação válida da etapa 5. "
                    "Nenhum navegador foi iniciado."
                ),
            )
            logging.warning(
                "Candidatura bloqueada por falta de aprovação de perfil: %s | %s",
                company,
                position,
            )
            processed += 1
            continue

        if not application_url:
            repository.finish_application(
                message_id,
                "needs_review",
                report=(
                    "STATUS: needs_review\n"
                    "A oportunidade não possui link de candidatura. "
                    "Nenhum navegador foi iniciado."
                ),
            )
            processed += 1
            continue

        # Inicializar o agente antes de reivindicar a vaga evita deixar a linha
        # em processing quando falta configuração local (API/cofre/dependências).
        if agent is None:
            try:
                agent = BrowserUseAgent()
            except Exception:
                logging.exception(
                    "Não foi possível inicializar o executor local. "
                    "A candidatura permanece pendente."
                )
                break

        if not repository.mark_application_processing(message_id):
            logging.warning(
                "Candidatura %s não foi assumida por este worker; ignorando.",
                message_id,
            )
            processed += 1
            continue

        logging.info("Iniciando candidatura: %s | %s", company, position)
        try:
            failure_insights = repository.application_failure_insights(limit=10)
            outcome = agent.apply_to_vacancy(
                application_url,
                item["result"],
                failure_insights=failure_insights,
            )
            if not isinstance(outcome, dict):
                outcome = {}

            allowed_statuses = {
                "submitted_confirmed",
                "registered_in_progress",
                "needs_intervention",
                "draft_saved",
                "in_progress",
                "uncertain",
                "failed",
            }
            status = str(outcome.get("status") or "uncertain").strip().lower()
            if status not in allowed_statuses:
                status = "uncertain"
            report = str(
                outcome.get("report")
                or "O executor não retornou evidência textual verificável."
            )
            repository.finish_application(message_id, status, report=report)

            logging.info("Resultado da candidatura: %s | %s", status, position)
            if report:
                logging.info("Relatório do agente: %s", report[:3500])

        except StagehandStartupError as error:
            repository.finish_application(
                message_id,
                "failed",
                report=(
                    "STATUS: failed\\n"
                    "BROWSER_STARTUP_FAILED: YES\\n"
                    "O Chromium não iniciou corretamente. A fila foi pausada "
                    "para não abrir outras janelas vazias nem consumir novas chamadas Gemini."
                ),
                error=str(error),
            )
            logging.error(
                "Inicialização do Chromium falhou em %s | %s; a fila restante permanecerá pending: %s",
                company,
                position,
                error,
            )
            processed += 1
            break

        except KeyboardInterrupt:
            # Uma interrupção durante o navegador não pode provocar reenvio.
            # A próxima execução moverá esta linha para needs_review.
            raise
        except Exception as error:
            repository.finish_application(
                message_id,
                "failed",
                report=(
                    "STATUS: failed\n"
                    "A execução do navegador falhou antes de confirmar o resultado."
                ),
                error=f"{type(error).__name__}: falha técnica na execução local.",
            )
            logging.exception("Falha na candidatura: %s", position)
            status = "failed"

        processed += 1

        # CAPTCHA é a única pausa humana autorizada. Não iniciar outra vaga
        # enquanto a candidatura atual aguarda a resolução do desafio.
        if status == "needs_intervention":
            logging.warning(
                "Fila pausada: CAPTCHA/verificação humana pendente em %s | %s.",
                company,
                position,
            )
            break

    logging.info(
        "Execução da fila encerrada. Candidaturas processadas nesta rodada=%s | estados=%s",
        processed,
        repository.application_stats(),
    )

def process_cycle(
    gmail,
    analyzer,
    repository,
    query,
    max_results,
    apply_enabled=False,
    application_limit=1,
    candidate_profile=None,
    enqueue_new_messages=True,
    retry_existing_trash=True,
    pending_message_ids=None,
    recover_interrupted_messages=True,
):
    recovered = (
        repository.recover_interrupted()
        if recover_interrupted_messages
        else 0
    )

    if recovered:
        logging.warning("Mensagens recuperadas: %s", recovered)

    if retry_existing_trash:
        # Retry only previously persisted, explicitly eligible messages.
        retry_pending_email_trash(gmail, repository)

    if enqueue_new_messages:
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
    else:
        logging.info(
            "Modo de recuperação direcionada: não consultará nem enfileirará outros e-mails do Gmail."
        )

    last_request = 0.0

    while True:
        item = repository.next_pending(message_ids=pending_message_ids)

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

            notification_reason = classify_professional_notification(
                subject=message["subject"],
                sender=message["sender"],
            )
            if notification_reason:
                result = professional_notification_result(notification_reason)
                repository.complete(message, result)
                move_processed_email_to_trash(gmail, repository, message_id)
                logging.info(
                    "Notificação profissional classificada separadamente e removida da Caixa de Entrada: %s",
                    subject,
                )
                continue

            filter_reason = classify_email(
                subject=message["subject"],
                sender=message["sender"],
            )

            if filter_reason:
                result = local_filter_result(filter_reason)
                repository.complete(message, result)
                logging.info(
                    "Filtro local: %s | mensagem preservada na Caixa de Entrada | %s",
                    filter_reason,
                    subject,
                )
                continue

            elapsed = time.monotonic() - last_request

            if last_request and elapsed < REQUEST_INTERVAL:
                time.sleep(REQUEST_INTERVAL - elapsed)

            last_request = time.monotonic()

            result = analyzer.analyze_email(
                subject=message["subject"],
                sender=message["sender"],
                body=message["body"],
                candidate_profile=candidate_profile,
            )
            result = apply_specific_job_alert_hint(
                result,
                message["subject"],
                message,
                candidate_profile,
            )

            repository.complete(message, result)
            if repository.is_email_trash_eligible(message_id):
                move_processed_email_to_trash(gmail, repository, message_id)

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

            if isinstance(error, GeminiTemporaryError):
                repository.mark_failed(
                    message_id,
                    str(error),
                    retry=False,
                )
                logging.error(
                    "Gemini indisponível após o limitador compartilhado esgotar as retentativas. "
                    "O e-mail ficará isolado como falha temporária para recuperação direcionada."
                )
                continue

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
    log_triage_summary(repository)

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
            "Candidaturas aprovadas ficam registradas como pending; etapas 6/7 ainda desativadas: %s",
            repository.application_stats(),
        )


def repair_professional_email_triage(gmail, analyzer, repository, candidate_profile) -> dict[str, int]:
    """Repair only known professional messages; never re-ingest the whole mailbox."""
    reanalysis_ids: list[str] = []
    notification_ids: list[str] = []
    false_negative_candidates = repository.processed_non_opportunity_emails_for_triage()

    for row in false_negative_candidates:
        notification_reason = classify_professional_notification(
            row["subject"], row.get("sender", "")
        )
        if notification_reason:
            if repository.mark_professional_notification(
                row["message_id"], notification_reason
            ):
                notification_ids.append(row["message_id"])
            continue

        if detect_specific_job_alert(row["subject"], row.get("sender", "")):
            if repository.requeue_processed_email_for_reanalysis(row["message_id"]):
                reanalysis_ids.append(row["message_id"])

    transient_candidates = repository.transient_failed_emails()
    transient_requeued = []
    for row in transient_candidates:
        # Retry only failures whose subject independently identifies a specific job.
        if not detect_specific_job_alert(row["subject"], row.get("sender", "")):
            continue
        if repository.requeue_transient_failed_email(row["message_id"]):
            transient_requeued.append(row["message_id"])

    notification_moved = 0
    for message_id in notification_ids:
        if move_processed_email_to_trash(gmail, repository, message_id):
            notification_moved += 1

    selected_ids = list(dict.fromkeys(reanalysis_ids + transient_requeued))
    if selected_ids:
        process_cycle(
            gmail,
            analyzer,
            repository,
            query="",
            max_results=1,
            candidate_profile=candidate_profile,
            enqueue_new_messages=False,
            retry_existing_trash=False,
            pending_message_ids=selected_ids,
            recover_interrupted_messages=False,
        )

    results = {
        "false_negative_job_alerts_requeued": len(reanalysis_ids),
        "transient_job_failures_requeued": len(transient_requeued),
        "professional_notifications_reclassified": len(notification_ids),
        "professional_notifications_moved_to_trash": notification_moved,
        "selected_job_messages_processed": len(selected_ids),
    }
    print("\n=== RECUPERAÇÃO DIRECIONADA DE MENSAGENS PROFISSIONAIS ===")
    for key, value in results.items():
        print(f"{key}: {value}")
    print_triage_summary(repository)
    return results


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
        help="Processa a Caixa de Entrada e executa candidaturas aprovadas; use --apply-pending para rodar somente a fila atual.",
    )
    parser.add_argument(
        "--application-limit",
        type=int,
        default=1,
        help="Máximo de candidaturas por ciclo (padrão: 1).",
    )
    parser.add_argument(
        "--apply-pending",
        action="store_true",
        help="Executa somente candidaturas já aprovadas no SQLite, sem consultar o Gmail.",
    )
    parser.add_argument(
        "--retry-browser-startup-failures",
        action="store_true",
        help="Recupera somente falhas comprovadas de inicialização do Chromium sem página carregada e executa a fila.",
    )
    parser.add_argument(
        "--show-opportunities",
        action="store_true",
        help="Lista cada oportunidade distinta, decisão de perfil, pontuação e motivos.",
    )
    parser.add_argument(
        "--repair-processed-email-trash",
        action="store_true",
        help="Move somente vagas/notificações profissionais para a Lixeira e restaura mensagens sem vaga movidas pelo comportamento antigo.",
    )
    parser.add_argument(
        "--repair-professional-email-triage",
        action="store_true",
        help="Reclassifica somente alertas específicos de vaga já descartados, falhas 429/503 de assuntos de vaga e notificações profissionais claras.",
    )
    parser.add_argument(
        "--show-summary",
        action="store_true",
        help="Mostra totais separados de e-mails, oportunidades e compatibilidade do perfil.",
    )
    parser.add_argument(
        "--reassess-existing-opportunities",
        action="store_true",
        help="Reavalia oportunidades já salvas com o perfil; não abre portais nem candidata.",
    )
    parser.add_argument(
        "--reassess-limit",
        type=int,
        default=100,
        help="Máximo de oportunidades antigas avaliadas em uma execução (padrão: 100).",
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
    if args.reassess_limit < 1:
        parser.error("--reassess-limit deve ser maior que zero.")

    if args.show_summary or args.show_opportunities or args.show_application_logs or args.show_failure_insights:
        repository = JobHunterRepository()
        if args.show_summary:
            print_triage_summary(repository)

        if args.show_opportunities:
            print_opportunities(repository)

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

    if args.retry_browser_startup_failures:
        if os.getenv("JOBHUNTER_ALLOW_GEMINI", "").lower() != "true":
            parser.error("Configure JOBHUNTER_ALLOW_GEMINI=true no arquivo .env.")
        configure_logging()
        repository = JobHunterRepository()
        recovered = repository.requeue_browser_startup_failures()
        print(f"Falhas de inicialização do Chromium recuperadas: {recovered}")
        if recovered:
            process_pending_applications(repository, limit=args.application_limit)
        print("Estados finais da fila:", repository.application_stats())
        return

    if args.apply_pending:
        if os.getenv("JOBHUNTER_ALLOW_GEMINI", "").lower() != "true":
            parser.error("Configure JOBHUNTER_ALLOW_GEMINI=true no arquivo .env.")
        configure_logging()
        repository = JobHunterRepository()
        recovered_opportunities = repository.enqueue_existing_opportunities()
        if recovered_opportunities:
            logging.info(
                "Oportunidades aprovadas recuperadas do SQLite para a fila: %s",
                recovered_opportunities,
            )
        process_pending_applications(repository, limit=args.application_limit)
        print("\nEstados finais da fila:", repository.application_stats())
        return

    if args.repair_processed_email_trash:
        configure_logging()
        repository = JobHunterRepository()
        gmail = GmailConnector()
        gmail.connect()
        repair_processed_email_trash(gmail, repository)
        print_triage_summary(repository)
        return

    if args.repair_professional_email_triage:
        if os.getenv("JOBHUNTER_ALLOW_GEMINI", "").lower() != "true":
            parser.error("Configure JOBHUNTER_ALLOW_GEMINI=true no arquivo .env.")
        configure_logging()
        repository = JobHunterRepository()
        gmail = GmailConnector()
        gmail.connect()
        analyzer = VacancyAnalyzer()
        candidate_profile = load_profile()
        repair_professional_email_triage(
            gmail, analyzer, repository, candidate_profile
        )
        return

    if os.getenv("JOBHUNTER_ALLOW_GEMINI", "").lower() != "true":
        parser.error("Configure JOBHUNTER_ALLOW_GEMINI=true no arquivo .env.")

    configure_logging()

    analyzer = VacancyAnalyzer()
    repository = JobHunterRepository()
    candidate_profile = load_profile()

    if args.reassess_existing_opportunities:
        reassess_existing_opportunities(
            analyzer,
            repository,
            candidate_profile,
            limit=args.reassess_limit,
        )
        print_triage_summary(repository)
        return

    gmail = GmailConnector()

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
                candidate_profile=candidate_profile,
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
