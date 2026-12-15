"""Pré-verificação de uma vaga. Não abre navegador e não envia candidatura."""

from __future__ import annotations

from app.applications.platform_registry import has_dedicated_apply, identify_portal
from app.applications.portal_status import is_g4f_vacancy
from app.applications.routing import decide_application
from app.database.repository import JobHunterRepository


def describe_next(repository: JobHunterRepository) -> dict | None:
    item = repository.next_pending_application()
    if item is None:
        return None
    url = item["application_url"]
    prior = repository.blocking_status_for_url(url, item["message_id"])
    decision = decide_application(url, prior_status=prior)
    portal = identify_portal(url)
    if prior:
        duplicate_state = prior
    elif is_g4f_vacancy(url):
        duplicate_state = "registrada em 06/12/2026"
    else:
        duplicate_state = "nenhuma"
    return {
        "message_id": item["message_id"],
        "company": item.get("company") or "Empresa não identificada",
        "position": item.get("position") or "Cargo não identificado",
        "application_url": url,
        "portal": portal,
        "dedicated_adapter": has_dedicated_apply(portal),
        "duplicate_state": duplicate_state,
        "action": decision["action"],
        "reason": decision["reason"],
        "will_open_browser": decision["action"] != "skip_duplicate",
        "will_submit": False,
    }


def format_preview(preview: dict | None) -> str:
    if preview is None:
        return "Nenhuma candidatura pendente na fila."
    submit = "não" if not preview["will_submit"] else "sim"
    browser = "sim, só depois de confirmação explícita" if preview["will_open_browser"] else "não"
    return "\n".join([
        "Pré-verificação — nenhum formulário será aberto por este comando.",
        f"E-mail: {preview['message_id']}",
        f"Empresa: {preview['company']}",
        f"Cargo: {preview['position']}",
        f"URL original: {preview['application_url']}",
        f"Portal: {preview['portal']}",
        f"Adaptador dedicado: {'sim' if preview['dedicated_adapter'] else 'não'}",
        f"Duplicidade: {preview['duplicate_state']}",
        f"Ação prevista: {preview['action']}",
        f"Motivo: {preview['reason']}",
        f"Abriria navegador se confirmada: {browser}",
        f"Enviaria candidatura agora: {submit}",
    ])
