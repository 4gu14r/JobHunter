from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.email.gmail import GmailConnector
from app.ai.vacancy_analyzer import VacancyAnalyzer


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Analisa uma mensagem do Gmail usando Gemini."
    )
    parser.add_argument("message_id", help="ID da mensagem no Gmail")
    parser.add_argument(
        "--autorizar-envio-conteudo",
        action="store_true",
        help="Autoriza enviar o conteúdo dessa mensagem ao Gemini.",
    )

    args = parser.parse_args()

    if not args.autorizar_envio_conteudo:
        parser.error(
            "Para enviar o conteúdo ao Gemini, informe "
            "--autorizar-envio-conteudo."
        )

    gmail = GmailConnector()
    analyzer = VacancyAnalyzer()

    print("Obtendo mensagem do Gmail...")
    message = gmail.get_message_content(args.message_id)

    if not message["body"]:
        raise RuntimeError("A mensagem não possui corpo textual disponível.")

    print(f"Assunto: {message['subject']}")
    print(f"Remetente: {message['sender']}")
    print(f"Caracteres extraídos: {len(message['body'])}")

    print("\nEnviando conteúdo ao Gemini para análise...")

    result = analyzer.analyze_email(
        subject=message["subject"],
        sender=message["sender"],
        body=message["body"],
    )

    print("\n===== RESULTADO DA ANÁLISE =====")
    print(json.dumps(result, indent=4, ensure_ascii=False))


if __name__ == "__main__":
    main()
