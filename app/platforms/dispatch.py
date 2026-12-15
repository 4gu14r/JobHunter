"""Encaminha o anúncio do LinkedIn para o adaptador do destino real.

Não abre navegador. Easy Apply permanece no LinkedIn. Candidatura externa
usa o href encontrado na página, não um palpite de portal.
"""

from __future__ import annotations

from app.applications.platform_registry import has_dedicated_apply, identify_portal
from app.applications.routing import linkedin_apply_mode
from app.platforms.linkedin import extract_external_apply_url


def route_linkedin_page(page_url: str, html: str) -> dict[str, str]:
    mode = linkedin_apply_mode(html)
    if mode == "easy_apply":
        return {
            "mode": "easy_apply",
            "source_url": page_url,
            "destination_url": page_url,
            "destination_portal": "linkedin",
            "adapter": "linkedin_easy_apply",
            "ready_to_submit": "false",
            "detail": "Easy Apply identificado. O preenchimento exige a sessão autenticada do LinkedIn e não é feito aqui.",
        }
    if mode != "external":
        return {
            "mode": "unknown",
            "source_url": page_url,
            "destination_url": "",
            "destination_portal": "linkedin",
            "adapter": "none",
            "ready_to_submit": "false",
            "detail": "Tipo de candidatura não identificado. Não há envio.",
        }

    destination = extract_external_apply_url(html, page_url) or ""
    portal = identify_portal(destination) if destination else "unknown"
    if portal == "senior" and has_dedicated_apply("senior"):
        adapter = "senior"
        detail = "Destino Senior. O envio usa o executor Senior e só depois da pré-verificação confirmada. A G4F já registrada não é reenviada."
    elif portal == "unknown" or not destination:
        adapter = "none"
        detail = "Candidatura externa sem URL de destino confiável. Não presumir portal."
    else:
        adapter = "dynamic"
        detail = f"Destino {portal} sem adaptador de envio. Não preencher neste passo."
    return {
        "mode": "external",
        "source_url": page_url,
        "destination_url": destination,
        "destination_portal": portal,
        "adapter": adapter,
        "ready_to_submit": "false",
        "detail": detail,
    }
