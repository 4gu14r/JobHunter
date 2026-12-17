"""Decide o próximo passo de uma vaga sem abrir o navegador."""

from __future__ import annotations

import re

from app.applications.platform_registry import identify_portal
from app.applications.portal_status import (
    G4F_SKIP_REASON,
    REGISTERED_IN_PROGRESS,
    is_g4f_vacancy,
    should_skip_new_application,
)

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
    "vacancy_closed",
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
    """Plano de uma vaga. Não envia candidatura.

    `registered_in_progress` e `submitted_confirmed` impedem novo envio.
    LinkedIn externo não é tratado como Senior até o href de destino existir.
    """
    if is_g4f_vacancy(url):
        return {
            "action": "skip_duplicate",
            "portal": "senior",
            "status": REGISTERED_IN_PROGRESS,
            "reason": G4F_SKIP_REASON,
        }

    portal = identify_portal(url)
    if should_skip_new_application(prior_status) or prior_status in _BLOCKING:
        return {
            "action": "skip_duplicate",
            "portal": portal,
            "status": prior_status or "registered_in_progress",
            "reason": "Já existe candidatura ou execução para esta URL. Não reenviar.",
        }

    if portal == "linkedin":
        mode = linkedin_apply_mode(page_html or "")
        if mode == "external":
            return {
                "action": "linkedin_external",
                "portal": "linkedin",
                "status": "pending",
                "reason": "Anúncio LinkedIn com candidatura externa. Abrir o destino real, sem presumir o portal.",
            }
        if mode == "easy_apply":
            return {
                "action": "linkedin_easy_apply",
                "portal": "linkedin",
                "status": "pending",
                "reason": "Anúncio LinkedIn com Easy Apply. Preencher no próprio LinkedIn.",
            }
        return {
            "action": "linkedin_inspect",
            "portal": "linkedin",
            "status": "pending",
            "reason": "Anúncio LinkedIn sem tipo de candidatura identificado. Inspecionar a página antes de preencher.",
        }

    if portal == "senior":
        return {
            "action": "senior_form",
            "portal": "senior",
            "status": "pending",
            "reason": "Portal Senior. Retomar rascunho se existir; não criar segunda candidatura.",
        }

    if portal == "unknown":
        return {
            "action": "dynamic_navigation",
            "portal": "unknown",
            "status": "pending",
            "reason": "Portal sem adaptador específico. Seguir o link original e os redirecionamentos.",
        }

    return {
        "action": "portal_adapter",
        "portal": portal,
        "status": "pending",
        "reason": f"Destino reconhecido ({portal}) ainda sem envio automático dedicado. Navegação dinâmica com as mesmas regras.",
    }
