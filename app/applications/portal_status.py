"""Classificação do estado de uma candidatura a partir de evidências do portal.

O módulo é independente de qualquer empregador específico.
Não clica, não envia candidatura e não presume que um status de seleção
represente o envio da candidatura.
"""

from __future__ import annotations

import re
import unicodedata

REGISTERED_IN_PROGRESS = "registered_in_progress"
SUBMITTED_CONFIRMED = "submitted_confirmed"
DRAFT = "draft_in_progress"
UNCONFIRMED = "finished_without_submission_confirmation"

# States that must not start a second submission until verified/resolved.
APPLICATION_BLOCKING_STATUSES = {
    REGISTERED_IN_PROGRESS,
    SUBMITTED_CONFIRMED,
    "processing",
    "in_progress",
    "needs_review",
    "needs_intervention",
    "uncertain",
    "draft_saved",
}


from app.applications.platform_registry import identify_portal  # noqa: E402


def should_skip_new_application(status: str | None) -> bool:
    return (status or "") in APPLICATION_BLOCKING_STATUSES


def _fold(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value or "")
    without_marks = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    return without_marks.casefold()


def classify_senior_history(
    body: str,
    *,
    today: str,
    title_fragment: str | None = None,
    company_fragment: str | None = None,
) -> str:
    """Classifica um cartão de candidatura no histórico de qualquer empregador.

    Para páginas com vários cartões, informe título e/ou empresa para evitar
    atribuir o estado de outra vaga. Sem identificadores, só aceita um único
    cartão candidato inequívoco na data informada.
    """
    lines = (body or "").splitlines()
    candidates: list[str] = []
    title = _fold(title_fragment or "")
    company = _fold(company_fragment or "")

    for index, line in enumerate(lines):
        if today not in line:
            continue
        block = "\n".join(lines[max(0, index - 3) : index + 6])
        folded = _fold(block)
        if title and title not in folded:
            continue
        if company and company not in folded:
            continue
        if re.search(r"\bEm andamento\b", block, re.IGNORECASE):
            candidates.append(REGISTERED_IN_PROGRESS)
        elif re.search(r"\bConclu[ií]d[ao]\b", block, re.IGNORECASE):
            candidates.append(SUBMITTED_CONFIRMED)

    unique = set(candidates)
    if len(unique) == 1 and (title or company or len(candidates) == 1):
        return candidates[0]
    return UNCONFIRMED


def classify_report(report: str) -> str:
    text = (report or "").casefold()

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
    if "candidatura registrada no histórico" in text:
        if re.search(r"situação no portal:\s*em andamento", text):
            return REGISTERED_IN_PROGRESS
        if re.search(r"situação no portal:\s*conclu[ií]d[ao]", text):
            return SUBMITTED_CONFIRMED
        return REGISTERED_IN_PROGRESS
    if any(
        term in text
        for term in (
            "candidatura enviada com sucesso",
            "inscrição realizada com sucesso",
            "candidatura concluída com sucesso",
            "application submitted successfully",
            "application received",
            "inscrição confirmada",
        )
    ):
        return SUBMITTED_CONFIRMED
    return UNCONFIRMED
