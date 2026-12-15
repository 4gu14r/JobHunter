"""Abre o link original, segue um href externo e para antes de qualquer envio.

Não clica em botão, não preenche campo e não marca declaração.
A vaga G4F já registrada não é aberta de novo.
"""

from __future__ import annotations

import re
from urllib.parse import urljoin

from app.applications.platform_registry import identify_portal
from app.applications.portal_status import (
    G4F_SKIP_REASON,
    REGISTERED_IN_PROGRESS,
    UNCONFIRMED,
    classify_senior_history,
    is_g4f_vacancy,
)
from app.platforms.dispatch import route_linkedin_page


def html_to_text(html: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", html or "")
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</(p|div|li|tr|h\d)>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def senior_status_from_html(html: str) -> str:
    text = html_to_text(html)
    for day in re.findall(r"\d{2}/\d{2}/\d{4}", text):
        found = classify_senior_history(text, today=day)
        if found != UNCONFIRMED:
            return found
    return ""


def _same_url(left: str, right: str) -> bool:
    return left.split("#", 1)[0].rstrip("/") == right.split("#", 1)[0].rstrip("/")


def observe_page(*, start_url: str, final_url: str, title: str, html: str) -> dict:
    """Lê a página já carregada. Não navega."""
    portal = identify_portal(final_url)
    result = {
        "start_url": start_url,
        "final_url": final_url,
        "title": title or "",
        "portal": portal,
        "redirected": not _same_url(start_url, final_url),
        "submitted": False,
        "clicked": False,
        "followed_external": False,
        "adapter": "none",
        "destination_url": "",
        "destination_portal": portal,
        "action": "read_only",
        "portal_status": "",
        "detail": "Página lida. Nenhum clique e nenhum envio.",
    }
    if is_g4f_vacancy(final_url) or is_g4f_vacancy(start_url):
        found = senior_status_from_html(html)
        result.update({
            "portal": "senior",
            "adapter": "senior",
            "destination_portal": "senior",
            "action": "skip_duplicate",
            "portal_status": found or REGISTERED_IN_PROGRESS,
            "detail": G4F_SKIP_REASON,
        })
        return result

    if portal == "linkedin":
        routed = route_linkedin_page(final_url, html)
        result.update({
            "adapter": routed["adapter"],
            "destination_url": routed["destination_url"],
            "destination_portal": routed["destination_portal"],
            "detail": routed["detail"],
            "action": {
                "easy_apply": "linkedin_easy_apply",
                "external": "linkedin_external",
            }.get(routed["mode"], "linkedin_inspect"),
        })
        return result

    if portal == "senior":
        result.update({
            "adapter": "senior",
            "action": "senior_read",
            "portal_status": senior_status_from_html(html),
            "detail": "Página Senior lida. Formulário não preenchido.",
        })
        return result

    result["action"] = "dynamic_read"
    result["detail"] = "Destino sem adaptador dedicado. Página lida, sem envio."
    return result


def _may_follow(destination: str) -> bool:
    if not destination.startswith("https://"):
        return False
    if is_g4f_vacancy(destination):
        return False
    if identify_portal(destination) == "linkedin":
        return False
    return True


def _goto_get_following_redirects(page, url: str, *, max_redirects: int = 5) -> None:
    """Navigate with GET and follow Location headers when the browser does not."""
    current_url = url
    for _ in range(max_redirects + 1):
        response = page.goto(current_url, wait_until="domcontentloaded", timeout=30000)
        if response is None or not 300 <= response.status < 400:
            return

        location = response.headers.get("location", "").strip()
        if not location:
            return
        next_url = urljoin(current_url, location)
        if next_url == current_url:
            return
        current_url = next_url


def _failed(start_url: str, error: Exception) -> dict:
    return {
        "start_url": start_url,
        "final_url": "",
        "title": "",
        "portal": "unknown",
        "redirected": False,
        "submitted": False,
        "clicked": False,
        "followed_external": False,
        "adapter": "none",
        "destination_url": "",
        "destination_portal": "unknown",
        "action": "navigation_failed",
        "portal_status": "",
        "detail": f"A página não abriu: {type(error).__name__}: {error}",
    }


def inspect_in_page(page, start_url: str) -> dict:
    """Usa uma página Playwright já criada. Só GET. Não clica."""
    start_url = (start_url or "").strip()
    if not start_url.startswith("https://"):
        raise ValueError("Somente links HTTPS são aceitos.")

    try:
        _goto_get_following_redirects(page, start_url)
    except Exception as error:
        return _failed(start_url, error)

    observed = observe_page(
        start_url=start_url,
        final_url=page.url,
        title=page.title(),
        html=page.content(),
    )
    destination = observed.get("destination_url") or ""
    if is_g4f_vacancy(destination):
        observed.update({
            "action": "skip_duplicate",
            "adapter": "senior",
            "destination_portal": "senior",
            "followed_external": False,
            "submitted": False,
            "clicked": False,
            "detail": G4F_SKIP_REASON,
        })
        return observed

    if observed["action"] == "skip_duplicate" or not _may_follow(destination):
        observed["submitted"] = False
        observed["clicked"] = False
        return observed

    try:
        _goto_get_following_redirects(page, destination)
    except Exception as error:
        observed["followed_external"] = False
        observed["submitted"] = False
        observed["detail"] = f"Destino externo não abriu: {type(error).__name__}: {error}"
        return observed

    landed = observe_page(
        start_url=destination,
        final_url=page.url,
        title=page.title(),
        html=page.content(),
    )
    observed.update({
        "followed_external": True,
        "landed_url": page.url,
        "landed_portal": landed["portal"],
        "landed_title": page.title(),
        "landed_status": landed.get("portal_status") or "",
        "submitted": False,
        "clicked": False,
    })
    if is_g4f_vacancy(page.url) or landed["action"] == "skip_duplicate":
        observed["action"] = "skip_duplicate"
        observed["detail"] = G4F_SKIP_REASON
    return observed


def inspect_url(url: str) -> dict:
    from playwright.sync_api import sync_playwright

    from app.browser.browser_use_agent import validate_application_url

    safe_url = validate_application_url(url)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page()
        try:
            return inspect_in_page(page, safe_url)
        finally:
            browser.close()


def format_inspection(result: dict) -> str:
    lines = [
        "Inspeção ao vivo — nenhum formulário foi preenchido e nenhuma candidatura foi enviada.",
        f"URL inicial: {result.get('start_url', '')}",
        f"URL final: {result.get('final_url', '')}",
        f"Título: {result.get('title') or '(sem título)'}",
        f"Redirecionou: {'sim' if result.get('redirected') else 'não'}",
        f"Portal: {result.get('portal', 'unknown')}",
        f"Ação: {result.get('action', '')}",
        f"Adaptador: {result.get('adapter', 'none')}",
        f"Destino externo: {result.get('destination_url') or '(nenhum)'}",
        f"Portal do destino: {result.get('destination_portal', '')}",
        f"Seguiu o destino: {'sim' if result.get('followed_external') else 'não'}",
        f"Clicou: {'sim' if result.get('clicked') else 'não'}",
        f"Enviou: {'sim' if result.get('submitted') else 'não'}",
        f"Detalhe: {result.get('detail', '')}",
    ]
    if result.get("landed_url"):
        lines.extend([
            f"URL de chegada: {result['landed_url']}",
            f"Portal de chegada: {result.get('landed_portal', '')}",
            f"Título de chegada: {result.get('landed_title') or '(sem título)'}",
        ])
    if result.get("portal_status"):
        lines.append(f"Estado lido no portal: {result['portal_status']}")
    if result.get("landed_status"):
        lines.append(f"Estado na chegada: {result['landed_status']}")
    return "\n".join(lines)
