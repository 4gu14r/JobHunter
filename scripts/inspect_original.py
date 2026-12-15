"""Abre um link de vaga, segue redirecionamento e href externo, e não envia."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.browser.live_navigation import format_inspection, inspect_url


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Inspeciona o link original da vaga sem preencher nem enviar."
    )
    parser.add_argument("url", help="Link HTTPS encontrado no e-mail.")
    args = parser.parse_args()
    try:
        print(format_inspection(inspect_url(args.url)))
    except (ValueError, RuntimeError) as exc:
        print(f"ERRO: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"ERRO INESPERADO: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
