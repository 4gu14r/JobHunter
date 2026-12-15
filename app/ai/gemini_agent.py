from __future__ import annotations

import json
import platform
from pathlib import Path

from google.genai import types

from app.ai.gemini import GeminiClient
from app.ai.gemini_rate_limiter import acquire_request_slot_sync


BASE_DIR = Path(__file__).resolve().parents[2]


class GeminiAgent:
    """Agente Gemini com execução manual e controlada de ferramentas."""

    def __init__(self) -> None:
        self.gemini = GeminiClient()
        self.last_tool_calls = 0

    def run(self, prompt: str, max_tool_rounds: int = 2) -> str:
        self.last_tool_calls = 0

        def consultar_status_jobhunter() -> str:
            """Consulta informações locais e não sensíveis do JobHunter."""

            self.last_tool_calls += 1

            status = {
                "python": platform.python_version(),
                "modelo_gemini": self.gemini.model,
                "banco_sqlite_existe": (
                    BASE_DIR / "data" / "jobhunter.sqlite3"
                ).is_file(),
                "conector_gmail_existe": (
                    BASE_DIR / "app" / "email" / "gmail.py"
                ).is_file(),
                "agente_browser_use_existe": (
                    BASE_DIR / "app" / "browser" / "browser_use_agent.py"
                ).is_file(),
                "perfil_navegador_existe": (
                    BASE_DIR / "data" / "browser-profile"
                ).is_dir(),
            }

            return json.dumps(status, ensure_ascii=False)

        config = types.GenerateContentConfig(
            tools=[consultar_status_jobhunter],
            automatic_function_calling=(
                types.AutomaticFunctionCallingConfig(disable=True)
            ),
        )

        conversation = [
            types.Content(
                role="user",
                parts=[types.Part.from_text(text=prompt)],
            )
        ]

        for round_number in range(max_tool_rounds + 1):
            # Toda chamada à API passa pelo limitador compartilhado.
            acquire_request_slot_sync()

            response = self.gemini.client.models.generate_content(
                model=self.gemini.model,
                contents=conversation,
                config=config,
            )

            function_calls = response.function_calls or []

            if not function_calls:
                answer = response.text
                if not answer:
                    raise RuntimeError(
                        "O Gemini retornou uma resposta vazia."
                    )
                return answer.strip()

            if round_number >= max_tool_rounds:
                raise RuntimeError(
                    "O Gemini excedeu o limite de etapas de ferramentas."
                )

            candidates = response.candidates or []
            if not candidates or not candidates[0].content:
                raise RuntimeError(
                    "O Gemini solicitou uma ferramenta sem retornar "
                    "o conteúdo da chamada."
                )

            # Preserva a mensagem do modelo que contém a solicitação da ferramenta.
            conversation.append(candidates[0].content)

            function_response_parts = []

            for call in function_calls:
                if call.name != "consultar_status_jobhunter":
                    raise RuntimeError(
                        f"Ferramenta não autorizada: {call.name}"
                    )

                result = consultar_status_jobhunter()

                function_response_parts.append(
                    types.Part.from_function_response(
                        name=call.name,
                        response={"result": result},
                    )
                )

            conversation.append(
                types.Content(
                    role="tool",
                    parts=function_response_parts,
                )
            )

        raise RuntimeError("O fluxo do Gemini terminou inesperadamente.")
