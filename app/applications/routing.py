"""Decide o próximo passo de uma vaga sem abrir o navegador."""

from __future__ import annotations

import re

from app.applications.platform_registry import identify_portal
from app.applications.portal_status import should_skip_new_application

_EASY = re.compile(r"easy apply|candidatura simplificada", re.IGNORECASE)
_EXTERNAL = re.compile(
    r"candidatura externa|apply on company website|inscreva-se no site da empresa",
    re.IGNORECASE,
)
_BLOCKING = {
    "registered_in_progress",
    "submitted_confirmed",
    "processing",
    "in_progress",
    "needs_review",
    "draft_saved",
    "needs_intervention",
    "uncertain",
}


def linkedin_apply_mode(html: str) -> str:
    text = html or ""
    if _EXTERNAL.search(text):
        return "external"
    if _EASY.search(text):
        return "easy_apply"
    return "unknown"


def decide_application(
    url: str,
    *,
    prior_status: str | None = None,
    page_html: str | None = None,
) -> dict[str, str]:
    """Retorna orientação de roteamento; o agente universal executa a candidatura.

    O destino é determinado pela URL real. Nenhuma empresa ou vaga específica
    é codificada aqui. Estados anteriores de candidatura impedem reenvio.
    """
    portal = identify_portal(url)

    if should_skip_new_application(prior_status) or prior_status in _BLOCKING:
        return {
            "action": "skip_duplicate",
            "portal": portal,
            "status": prior_status or "registered_in_progress",
            "reason": "Já existe candidatura ou execução para esta oportunidade. Não reenviar.",
        }

    if portal == "linkedin":
        mode = linkedin_apply_mode(page_html or "")
        if mode == "external":
            return {
                "action": "linkedin_external",
                "portal": "linkedin",
                "status": "pending",
                "reason": "Anúncio LinkedIn com candidatura externa. O agente seguirá o destino real.",
            }
        if mode == "easy_apply":
            return {
                "action": "linkedin_easy_apply",
                "portal": "linkedin",
                "status": "pending",
                "reason": "Anúncio LinkedIn com Easy Apply. O agente conduzirá as etapas no LinkedIn.",
            }
        return {
            "action": "linkedin_inspect",
            "portal": "linkedin",
            "status": "pending",
            "reason": "Tipo de candidatura ainda não identificado; o agente observará a página.",
        }

    return {
        "action": "dynamic_navigation",
        "portal": portal,
        "status": "pending",
        "reason": (
            f"Destino identificado como {portal}; usar o agente universal de navegação "
            "para compreender e conduzir o fluxo disponível."
        ),
    }
