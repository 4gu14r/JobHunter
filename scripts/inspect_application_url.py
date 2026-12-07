from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.browser.browser_use_agent import BrowserUseAgent


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Inspeciona páginas externas de candidatura."
    )
    parser.add_argument("url", help="Endereço HTTPS da candidatura.")
    parser.add_argument(
        "--open-application",
        action="store_true",
        help="Abre o fluxo inicial pelo botão Candidatar-se.",
    )
    args = parser.parse_args()

    try:
        agent = BrowserUseAgent()

        print(f"Agente: Browser Use + {agent.model}")

        if args.open_application:
            print("Tentando abrir o fluxo inicial da candidatura...")
        else:
            print("Inspecionando a página...")

        report = agent.inspect_application_page(
            args.url,
            open_application=args.open_application,
        )

        print("\n========== RELATÓRIO DA PÁGINA ==========\n")
        print(report)
        print("\n=========================================")
        return 0

    except (ValueError, RuntimeError) as exc:
        print(f"ERRO: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(
            f"ERRO INESPERADO: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
