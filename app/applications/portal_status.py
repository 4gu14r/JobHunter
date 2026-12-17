"""Classificação do estado real de uma candidatura a partir do texto do portal.

Não clica em nada e não decide envio. Serve para o executor e para testes
sem abrir o navegador.
"""

from __future__ import annotations

import re
import unicodedata

REGISTERED_IN_PROGRESS = "registered_in_progress"
SUBMITTED_CONFIRMED = "submitted_confirmed"
DRAFT = "draft_in_progress"
UNCONFIRMED = "finished_without_submission_confirmation"
VACANCY_CLOSED = "vacancy_closed"

_ALREADY_SENT = {
    REGISTERED_IN_PROGRESS,
    SUBMITTED_CONFIRMED,
}

# Candidatura já enviada em 06/12/2026. O portal mostrou "Em andamento".
G4F_VACANCY_ID = "73d73f62-91e4-45ad-8d2e-0851826d96ea"
G4F_SKIP_REASON = (
    "Candidatura G4F de 06/12/2026 já registrada no Senior como Em andamento. "
    "Não reenviar."
)


def is_g4f_vacancy(url: str) -> bool:
    return G4F_VACANCY_ID in (url or "")


from app.applications.platform_registry import identify_portal


def should_skip_new_application(status: str | None) -> bool:
    return (status or "") in _ALREADY_SENT


def _fold(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value or "")
    without_marks = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    return without_marks.casefold()


def classify_senior_history(
    body: str,
    *,
    today: str,
    title_fragment: str = "ASSISTENTE TECNICO ADMINIST",
) -> str:
    """Lê o texto da aba Candidatou-se (ou da página inteira já nessa aba).

    `registered_in_progress` = cartão da vaga na data, status Em andamento.
    Isso não é conclusão do processo seletivo.
    `submitted_confirmed` = o portal marcou a seleção como Concluída.
    """
    lines = (body or "").splitlines()
    for index, line in enumerate(lines):
        if _fold(title_fragment) not in _fold(line):
            continue
        block = "\n".join(lines[index : index + 8])
        if today not in block:
            continue
        if re.search(r"\bEm andamento\b", block, re.IGNORECASE):
            return REGISTERED_IN_PROGRESS
        if re.search(r"\bConcluída\b", block, re.IGNORECASE):
            return SUBMITTED_CONFIRMED
    return UNCONFIRMED


def classify_report(report: str) -> str:
    text = (report or "").casefold()

    if any(
        term in text
        for term in (
            "vaga encerrada",
            "vaga não está mais disponível",
            "não aceita mais candidaturas",
            "candidaturas não são mais aceitas",
            "position has been filled",
            "no longer accepting applications",
            "job is closed",
        )
    ):
        return VACANCY_CLOSED
    if re.search(r"captcha|recaptcha|hcaptcha", text):
        return "captcha_required"
    if any(
        term in text
        for term in (
            "pagamento obrigatório",
            "pagar para se candidatar",
            "payment required",
        )
    ):
        return "blocked_paid_application"
    if any(
        term in text
        for term in (
            "dado obrigatório não disponível",
            "informação obrigatória ausente",
            "precisa informar",
            "aguardando informação do candidato",
            "missing required information",
        )
    ):
        return "needs_candidate_information"
    if "rascunho" in text and "em andamento" in text:
        return DRAFT
    if "candidatura registrada no histórico do senior" in text:
        if re.search(r"situação no portal:\s*em andamento", text):
            return REGISTERED_IN_PROGRESS
        if re.search(r"situação no portal:\s*concluída", text):
            return SUBMITTED_CONFIRMED
        return REGISTERED_IN_PROGRESS
    if any(
        term in text
        for term in (
            "candidatura enviada com sucesso",
            "inscrição realizada com sucesso",
            "candidatura concluída com sucesso",
            "application submitted successfully",
            "inscrição confirmada",
        )
    ):
        return SUBMITTED_CONFIRMED
    return UNCONFIRMED
