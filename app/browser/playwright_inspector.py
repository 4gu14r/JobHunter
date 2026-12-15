from __future__ import annotations

import asyncio
import ipaddress
from pathlib import Path
from urllib.parse import urlsplit

from browser_use import Browser
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[2]
PROFILE_DIR = ROOT / "data" / "browser-profile"


def validate_url(url: str) -> str:
    if not isinstance(url, str) or not url.strip():
        raise ValueError("Link vazio.")

    url = url.strip()
    parsed = urlsplit(url)

    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise ValueError("Somente links HTTPS válidos são aceitos.")

    if parsed.username or parsed.password:
        raise ValueError("Links com credenciais não são aceitos.")

    host = parsed.hostname.lower().rstrip(".")

    if host == "localhost" or host.endswith(
        (".localhost", ".local", ".internal")
    ):
        raise ValueError("Endereço local ou interno não permitido.")

    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None

    if address is not None:
        if not address.is_global:
            raise ValueError("Endereço IP privado ou reservado.")
        raise ValueError("Links por endereço IP não são aceitos.")

    return url


async def _inspect(url: str, wait_for_login: bool = False) -> str:
    browser = Browser(
        "chromium",
        user_data_dir=str(PROFILE_DIR),
        block_ip_addresses=True,
        headless=False,
        keep_alive=True,
    )

    await browser.start()

    local_browser = getattr(browser, "_local", None)
    websocket_url = getattr(local_browser, "ws", None)

    if websocket_url:
        endpoint = urlsplit(websocket_url)

        if endpoint.scheme not in ("ws", "wss") or not endpoint.netloc:
            raise RuntimeError("Endpoint WebSocket do Chromium inválido.")

        scheme = "https" if endpoint.scheme == "wss" else "http"
        cdp_url = f"{scheme}://{endpoint.netloc}"
    else:
        cdp_url = getattr(browser, "cdp_url", None)

    if not cdp_url:
        raise RuntimeError("Não foi possível obter o endpoint CDP do Chromium.")

    async with async_playwright() as playwright:
        connected = await playwright.chromium.connect_over_cdp(cdp_url)

        try:
            if not connected.contexts:
                raise RuntimeError("Chromium não possui contexto ativo.")

            context = connected.contexts[0]
            page = await context.new_page()

            try:
                print(f"Abrindo: {url}")

                response = await page.goto(
                    url,
                    wait_until="domcontentloaded",
                    timeout=60000,
                )

                await page.wait_for_timeout(2500)

                if wait_for_login:
                    print(
                        "\\nSe o LinkedIn solicitar autenticação, "
                        "faça login manualmente na janela do navegador.\\n"
                        "Quando terminar e a página estiver carregada, "
                        "volte ao terminal e pressione Enter.",
                        flush=True,
                    )
                    await asyncio.to_thread(input)

                    print("Reabrindo a vaga após a autenticação...")
                    await page.goto(
                        url,
                        wait_until="domcontentloaded",
                        timeout=60000,
                    )
                    await page.wait_for_timeout(4000)

                title = await page.title()
                final_url = page.url

                try:
                    body = await page.locator("body").inner_text(timeout=10000)
                except Exception:
                    body = ""

                controls = await page.locator(
                    "a, button, input, select, textarea"
                ).evaluate_all("""
                    elements => elements
                        .filter(el => {
                            const style = getComputedStyle(el);
                            const rect = el.getBoundingClientRect();
                            return style.display !== 'none'
                                && style.visibility !== 'hidden'
                                && rect.width > 0
                                && rect.height > 0;
                        })
                        .slice(0, 100)
                        .map(el => ({
                            tag: el.tagName.toLowerCase(),
                            type: el.getAttribute('type') || '',
                            text: (
                                el.innerText
                                || el.getAttribute('aria-label')
                                || el.getAttribute('placeholder')
                                || el.getAttribute('title')
                                || ''
                            ).trim().slice(0, 180),
                            href: el.tagName === 'A' ? el.href : null
                        }))
                """)

                lines = [
                    "========== INSPEÇÃO PLAYWRIGHT ==========",
                    f"URL original: {url}",
                    f"URL final: {final_url}",
                    f"Domínio final: {urlsplit(final_url).hostname or 'indisponível'}",
                    f"Título: {title or 'indisponível'}",
                    (
                        f"HTTP: {response.status}"
                        if response is not None
                        else "HTTP: sem resposta direta"
                    ),
                    "",
                    "========== TEXTO VISÍVEL ==========",
                    (body[:14000] if body else "Nenhum texto visível extraído."),
                    "",
                    "========== ELEMENTOS VISÍVEIS ==========",
                ]

                for item in controls:
                    description = (
                        f"[{item['tag']}]"
                        f" tipo={item['type'] or '-'}"
                        f" texto={item['text'] or '-'}"
                    )

                    if item["href"]:
                        description += f" href={item['href']}"

                    lines.append(description)

                lines.extend([
                    "",
                    "========== LIMITES DA INSPEÇÃO ==========",
                    "Nenhum botão ou link foi clicado.",
                    "Nenhum formulário foi preenchido.",
                    "Nenhum arquivo foi anexado.",
                    "Nenhuma candidatura foi enviada.",
                    "Nenhum estado da fila foi alterado.",
                ])

                return "\n".join(lines)

            finally:
                await page.close()

        finally:
            await connected.close()


def inspect_application_url(
    url: str,
    wait_for_login: bool = False,
) -> str:
    safe_url = validate_url(url)
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    return asyncio.run(_inspect(safe_url, wait_for_login))
