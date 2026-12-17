from __future__ import annotations

import re
import sqlite3
from typing import Any
from urllib.parse import urlsplit


_SECRET_ASSIGNMENT_RE = re.compile(
    r"(?i)\b(password|senha|token|api[_-]?key|otp|authorization|cookie)\b"
    r"(\s*[:=]\s*)([^\s,;]+)"
)
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")
_EMAIL_RE = re.compile(
    r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b",
    re.IGNORECASE,
)
_OTP_RE = re.compile(
    r"(?i)(c[oó]digo(?:\s+de\s+verifica[cç][aã]o)?|verification code)"
    r"(\s*[:#-]?\s*)\d{4,8}"
)
_HOME_PATH_RE = re.compile(r"(?i)(/home|/Users)/[^/\s]+")
_PHONE_RE = re.compile(
    r"(?<!\w)(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{2,3}\)?[\s.-]?)"
    r"\d{4,5}[\s.-]?\d{4}(?!\w)"
)


def sanitize_log_text(value: Any, limit: int = 2000) -> str:
    """Remove secrets and common personal identifiers before persisting diagnostics."""
    text = str(value or "")
    text = _SECRET_ASSIGNMENT_RE.sub(r"\1\2[REDACTED]", text)
    text = _BEARER_RE.sub("Bearer [REDACTED]", text)
    text = _OTP_RE.sub(r"\1\2[CODE REDACTED]", text)
    text = _EMAIL_RE.sub("[EMAIL REDACTED]", text)
    text = _PHONE_RE.sub("[PHONE REDACTED]", text)
    text = _HOME_PATH_RE.sub(r"\1/[USER]", text)
    return text.strip()[:limit]


def _portal_host(
    application_url: str | None,
    report: str = "",
) -> str | None:
    source_host = None
    if application_url:
        try:
            source_host = urlsplit(application_url).hostname
        except ValueError:
            source_host = None

    portal_line = next(
        (
            line.split(":", 1)[1].strip().strip("`'\".,;)>]")
            for line in (report or "").splitlines()
            if line.strip().casefold().startswith("portal:")
        ),
        "",
    )
    if portal_line:
        candidate = portal_line if "://" in portal_line else f"https://{portal_line}"
        try:
            host = urlsplit(candidate).hostname
        except ValueError:
            host = None
        if host and re.fullmatch(
            r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+",
            host.lower().rstrip("."),
        ):
            return host.lower().rstrip(".")

    ignored_hosts = {
        "linkedin.com", "www.linkedin.com", "gmail.com",
        "google.com", "googleapis.com", "example.com",
    }
    for match in re.finditer(
        r"(?i)\b(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}\b",
        report or "",
    ):
        host = match.group(0).lower().rstrip(".")
        if host in ignored_hosts:
            continue
        if source_host and host == source_host.lower().rstrip("."):
            continue
        return host

    return source_host.lower().rstrip(".") if source_host else None


def diagnose_application_result(
    status: str,
    report: str = "",
    error: str | None = None,
) -> dict[str, str]:
    """Classify common outcomes into stable, searchable diagnostic codes."""
    text = f"{report or ''}\n{error or ''}".casefold()

    reason_code = "unclassified_result"
    stage = "result_verification"
    event_type = "result"
    suggested_action = "Inspecionar o relatório e classificar a causa antes de tentar novamente."
    default_reason = f"Resultado registrado pelo agente: {status}."

    if "duplicate_application_url" in text or "duplicate_application_url:" in text:
        reason_code = "duplicate_application_url"
        stage = "queue_deduplication"
        event_type = "skipped"
        suggested_action = (
            "Não iniciar outra candidatura para esta URL. Preservar o registro "
            "original e consultar o portal antes de qualquer nova tentativa."
        )
        default_reason = (
            "A candidatura foi bloqueada porque já existe outro registro para "
            "a mesma URL canônica."
        )
    elif status == "submitted_confirmed":
        reason_code = "submission_confirmed"
        stage = "submission_verification"
        event_type = "success"
        suggested_action = "Não reenviar. Acompanhar o processo seletivo no portal."
        default_reason = "O portal confirmou explicitamente a candidatura."
    elif status == "registered_in_progress":
        reason_code = "registered_in_progress"
        stage = "submission_verification"
        event_type = "success"
        suggested_action = "Não reenviar. A candidatura já está registrada; acompanhar o andamento."
        default_reason = "O portal registrou a candidatura como em andamento."
    elif status == "draft_saved":
        reason_code = "draft_saved"
        stage = "form_filling"
        event_type = "pending"
        suggested_action = "Retomar o rascunho existente; não criar outra candidatura."
        default_reason = "O portal salvou um rascunho."
    elif status == "in_progress":
        reason_code = "application_in_progress"
        stage = "form_filling"
        event_type = "pending"
        suggested_action = "Consultar o estado no portal antes de continuar."
        default_reason = "A candidatura permanece em andamento."
    elif status == "needs_review":
        reason_code = "execution_interrupted"
        stage = "recovery"
        event_type = "intervention"
        suggested_action = "Verificar o histórico do portal antes de qualquer nova tentativa."
        default_reason = "A execução foi interrompida e exige verificação manual."
    else:
        if any(term in text for term in (
            "no longer accepting applications",
            "não aceita mais candidaturas",
            "vaga encerrada",
            "não está mais aceitando",
        )):
            reason_code = "vacancy_closed"
            stage = "vacancy_validation"
            suggested_action = "Não tentar novamente esta vaga; manter como encerrada."
            default_reason = "O portal informa que a vaga não aceita mais candidaturas."
        elif any(term in text for term in (
            "career5.successfactors.eu",
            "domain not authorized",
            "domínio não autorizado",
            "may only be typed",
            "permissionerror",
            "não consta na lista de domínios",
        )):
            reason_code = "domain_not_authorized"
            stage = "authentication_or_form"
            event_type = "intervention"
            suggested_action = (
                "Conferir o redirecionamento legítimo do ATS e autorizar somente "
                "o domínio exato necessário; não ampliar a permissão para domínios genéricos."
            )
            default_reason = "O domínio real do ATS não está autorizado para digitação de segredos."
        elif any(term in text for term in (
            "otp", "verification code", "código de verificação",
            "código enviado por e-mail", "email verification",
        )):
            reason_code = "otp_required"
            stage = "authentication"
            event_type = "intervention"
            suggested_action = "Solicitar que o usuário informe/digite o código; não ler OTP automaticamente."
            default_reason = "O portal exige código de verificação."
        elif any(term in text for term in (
            "captcha", "verificação humana", "human verification",
        )):
            reason_code = "captcha_required"
            stage = "human_verification"
            event_type = "intervention"
            suggested_action = "Pausar e solicitar resolução manual do desafio."
            default_reason = "O portal exige verificação humana."
        elif any(term in text for term in (
            "invalidtoken", "senha-mestra", "senha mestra",
            "não foi possível desbloquear o cofre",
        )):
            reason_code = "vault_unlock_failed"
            stage = "credential_vault"
            event_type = "failure"
            suggested_action = "Confirmar a senha-mestra. Não recriar nem sobrescrever o cofre."
            default_reason = "O cofre local não foi desbloqueado."
        elif any(term in text for term in (
            "browser_harness", "no module named 'cdp'",
            "cannot import name 'new_tab'", "cannot import name 'screenshot'",
            "find_email_verification_code",
        )):
            reason_code = "browser_tool_unavailable"
            stage = "browser_automation"
            event_type = "failure"
            suggested_action = "Corrigir as ferramentas realmente disponíveis antes de repetir a candidatura."
            default_reason = "O agente tentou utilizar uma ferramenta de navegador indisponível."
        elif any(term in text for term in (
            "503 service unavailable", "resource_exhausted",
            "high demand", "429 too many requests",
        )):
            reason_code = "model_or_api_unavailable"
            stage = "model_request"
            event_type = "failure"
            suggested_action = "Aplicar espera progressiva e retomar sem repetir etapas já concluídas."
            default_reason = "O serviço de modelo/API estava temporariamente indisponível ou limitado."
        elif any(term in text for term in (
            "invalid parameters", "syntaxerror", "javascript evaluation failed",
            "object reference chain is too long",
        )):
            reason_code = "browser_command_failed"
            stage = "browser_automation"
            event_type = "failure"
            suggested_action = "Corrigir a chamada da ferramenta ou simplificar a consulta DOM."
            default_reason = "Uma operação de automação do navegador falhou."
        elif any(term in text for term in (
            "password is invalid", "senha fornecida", "senha inválida",
            "invalid password",
        )):
            reason_code = "portal_rejected_credentials"
            stage = "authentication"
            event_type = "intervention"
            suggested_action = "Conferir os requisitos do portal e a credencial salva; não inventar novas senhas."
            default_reason = "O portal rejeitou a credencial."
        elif any(term in text for term in (
            "unable to locate the vacancy", "incapaz de localizar a vaga",
            "vaga não encontrada", "job not found",
        )):
            reason_code = "vacancy_not_found"
            stage = "vacancy_validation"
            event_type = "failure"
            suggested_action = "Validar o link direto e a identificação da vaga antes de navegar pelo portal geral."
            default_reason = "A vaga não foi localizada no portal."
        elif status == "vacancy_closed":
            reason_code = "vacancy_closed"
            stage = "vacancy_validation"
            event_type = "skipped"
            suggested_action = "Não tentar novamente sem um novo link ou evidência de reabertura."
            default_reason = "A vaga está encerrada ou não aceita novas candidaturas."
        elif status == "needs_intervention":
            reason_code = "intervention_required"
            stage = "manual_intervention"
            event_type = "intervention"
            suggested_action = "Ler a pendência registrada e solicitar somente a ação humana necessária."
            default_reason = "A candidatura exige uma intervenção humana."
        elif status == "failed":
            reason_code = "application_failed"
            stage = "application"
            event_type = "failure"
            suggested_action = "Analisar a evidência antes de liberar uma nova tentativa."
            default_reason = "A candidatura falhou por um motivo ainda não classificado."
        elif status == "uncertain":
            reason_code = "result_uncertain"
            stage = "result_verification"
            event_type = "intervention"
            suggested_action = "Consultar a área de candidaturas no portal antes de tentar novamente."
            default_reason = "Não foi possível confirmar o resultado."
        else:
            reason_code = "application_result"
            stage = "application"
            suggested_action = "Inspecionar o estado e o relatório antes da próxima ação."

    reason = default_reason
    for line in (report or "").splitlines():
        stripped = line.strip()
        lowered = stripped.casefold()
        if lowered.startswith(("pendências:", "pendencia:", "evidência do portal:", "evidencia do portal:")):
            reason = stripped.split(":", 1)[-1].strip() or default_reason
            break

    evidence_lines = []
    for line in (report or "").splitlines():
        stripped = line.strip()
        lowered = stripped.casefold()
        if lowered.startswith((
            "portal:", "captcha_detected:", "status:",
            "evidência do portal:", "evidencia do portal:",
            "pendências:", "pendencia:",
        )):
            evidence_lines.append(stripped)

    error_type = ""
    if error:
        error_type = str(error).split(":", 1)[0].strip()[:120]

    return {
        "event_type": event_type,
        "stage": stage,
        "reason_code": reason_code,
        "reason": sanitize_log_text(reason, 1000),
        "error_type": sanitize_log_text(error_type, 120),
        "error_message": sanitize_log_text(error, 1500),
        "evidence": sanitize_log_text("\n".join(evidence_lines), 2000),
        "suggested_action": sanitize_log_text(suggested_action, 1000),
    }


def initialize_application_logs(connection: sqlite3.Connection) -> None:
    connection.execute("""
        CREATE TABLE IF NOT EXISTS application_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            message_id TEXT NOT NULL,
            company TEXT,
            position TEXT,
            portal_host TEXT,
            attempt INTEGER,
            event_type TEXT NOT NULL,
            stage TEXT NOT NULL,
            status TEXT NOT NULL,
            reason_code TEXT NOT NULL,
            reason TEXT NOT NULL,
            error_type TEXT,
            error_message TEXT,
            evidence TEXT,
            suggested_action TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    connection.execute("""
        CREATE INDEX IF NOT EXISTS idx_application_logs_message_created
        ON application_logs(message_id, created_at DESC)
    """)
    connection.execute("""
        CREATE INDEX IF NOT EXISTS idx_application_logs_reason_portal
        ON application_logs(reason_code, portal_host, created_at DESC)
    """)


def insert_application_log(
    connection: sqlite3.Connection,
    *,
    message_id: str,
    company: str | None,
    position: str | None,
    application_url: str | None,
    attempt: int | None,
    event_type: str,
    stage: str,
    status: str,
    reason_code: str,
    reason: str,
    error_type: str | None = None,
    error_message: str | None = None,
    evidence: str | None = None,
    suggested_action: str | None = None,
    portal_host: str | None = None,
    report: str = "",
) -> None:
    connection.execute("""
        INSERT INTO application_logs (
            message_id, company, position, portal_host, attempt,
            event_type, stage, status, reason_code, reason,
            error_type, error_message, evidence, suggested_action
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        sanitize_log_text(message_id, 200),
        sanitize_log_text(company, 200),
        sanitize_log_text(position, 300),
        sanitize_log_text(portal_host or _portal_host(application_url, report), 255),
        attempt,
        sanitize_log_text(event_type, 80),
        sanitize_log_text(stage, 100),
        sanitize_log_text(status, 80),
        sanitize_log_text(reason_code, 120),
        sanitize_log_text(reason, 1000),
        sanitize_log_text(error_type, 120),
        sanitize_log_text(error_message, 1500),
        sanitize_log_text(evidence, 2000),
        sanitize_log_text(suggested_action, 1000),
    ))


def fetch_application_logs(
    connection: sqlite3.Connection,
    *,
    message_id: str | None = None,
    limit: int = 30,
) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit), 500))
    if message_id:
        rows = connection.execute("""
            SELECT * FROM application_logs
            WHERE message_id = ?
            ORDER BY id DESC
            LIMIT ?
        """, (message_id, limit)).fetchall()
    else:
        rows = connection.execute("""
            SELECT * FROM application_logs
            ORDER BY id DESC
            LIMIT ?
        """, (limit,)).fetchall()
    return [dict(row) for row in rows]


def fetch_application_failure_insights(
    connection: sqlite3.Connection,
    *,
    limit: int = 20,
) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit), 200))
    rows = connection.execute("""
        SELECT
            portal_host,
            reason_code,
            COUNT(*) AS occurrences,
            MAX(created_at) AS last_seen,
            MAX(suggested_action) AS suggested_action
        FROM application_logs
        WHERE event_type IN ('failure', 'intervention')
        GROUP BY portal_host, reason_code
        ORDER BY occurrences DESC, last_seen DESC
        LIMIT ?
    """, (limit,)).fetchall()
    return [dict(row) for row in rows]
