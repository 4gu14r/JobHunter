from __future__ import annotations

"""Open a persistent local browser profile for the candidate to authenticate manually."""

import argparse
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

from app.browser.browser_use_agent import validate_application_url

ROOT = Path(__file__).resolve().parents[1]
PROFILE_DIR = ROOT / "data" / "browser-profile"
DEFAULT_LOGIN_URL = "https://www.linkedin.com/login"


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Abre um Chromium local com perfil persistente para login manual. "
            "Não lê, exporta ou mostra cookies e credenciais."
        )
    )
    parser.add_argument(
        "--url",
        default=DEFAULT_LOGIN_URL,
        help="página HTTPS inicial; por padrão, login do LinkedIn",
    )
    args = parser.parse_args()

    try:
        safe_url = validate_application_url(args.url)
    except ValueError as error:
        parser.error(str(error))

    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(PROFILE_DIR, 0o700)
    except OSError:
        pass

    print("JOBHUNTER — CONFIGURAÇÃO MANUAL DA SESSÃO DO NAVEGADOR")
    print("O navegador será aberto usando um perfil local persistente.")
    print("Faça login manualmente nos portais desejados e conclua OTP/CAPTCHA por conta própria.")
    print("Não compartilhe arquivos dessa pasta: ela contém sessões autenticadas.")
    print("Ao terminar, volte a este terminal e pressione Enter para fechar o navegador.\n")

    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR),
            headless=False,
            accept_downloads=False,
        )
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.goto(safe_url, wait_until="domcontentloaded", timeout=60_000)
            input("Depois de concluir seus logins manuais, pressione Enter aqui...")
        finally:
            context.close()

    print("Sessão local fechada e salva. O JobHunter poderá reutilizar esse perfil.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
