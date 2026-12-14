"""Classificação do estado real de uma candidatura a partir do texto do portal.

Não clica em nada e não decide envio. Serve para o executor e para testes
sem abrir o navegador.
"""

from __future__ import annotations

import re
import unicodedata
from urllib.parse import urlsplit

REGISTERED_IN_PROGRESS = "registered_in_progress"
SUBMITTED_CONFIRMED = "submitted_confirmed"
DRAFT = "draft_in_progress"
UNCONFIRMED = "finished_without_submission_confirmation"

_ALREADY_SENT = {
    REGISTERED_IN_PROGRESS,
    SUBMITTED_CONFIRMED,
}


def identify_portal(url: str) -> str:
    host = urlsplit(url or "").netloc.lower()
    if "linkedin.com" in host:
        return "linkedin"
    if "portaldetalentos.senior.com.br" in host or host.endswith(".senior.com.br"):
        return "senior"
    return "unknown"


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
