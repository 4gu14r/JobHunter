from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.browser.playwright_inspector import inspect_application_url


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Inspeciona uma vaga usando Playwright, sem Gemini."
    )
    parser.add_argument("url", help="URL HTTPS original da vaga.")
    parser.add_argument(
        "--login-manual",
        action="store_true",
        help="Aguarda autenticação manual antes de inspecionar a vaga.",
    )
    args = parser.parse_args()

    try:
        print("Iniciando inspeção independente do Gemini...")
        print(inspect_application_url(args.url, args.login_manual))
        return 0
    except Exception as exc:
        print(
            f"ERRO: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
