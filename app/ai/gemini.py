from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from google import genai

from app.ai.gemini_rate_limiter import call_with_retry_sync, is_retryable_error


class GeminiTemporaryError(RuntimeError):
    """Temporary Gemini 429/503 after the shared limiter exhausted its retries."""



BASE_DIR = Path(__file__).resolve().parents[2]
load_dotenv(BASE_DIR / ".env")


class GeminiClient:
    def __init__(self) -> None:
        api_key = os.getenv("GEMINI_API_KEY")
        self.model = os.getenv(
            "GEMINI_MODEL",
            "gemini-3.1-flash-lite",
        )

        if not api_key:
            raise RuntimeError(
                "GEMINI_API_KEY não encontrada. Verifique o arquivo .env."
            )

        self.client = genai.Client(api_key=api_key)

    def generate_text(self, prompt: str) -> str:
        if not prompt.strip():
            raise ValueError("O prompt não pode estar vazio.")

        try:
            response = call_with_retry_sync(
                lambda: self.client.models.generate_content(
                    model=self.model,
                    contents=prompt,
                )
            )
        except Exception as error:
            if is_retryable_error(error):
                raise GeminiTemporaryError(
                    f"Gemini temporariamente indisponível após as retentativas controladas: {error}"
                ) from error
            raise

        if not response.text:
            raise RuntimeError("O Gemini retornou uma resposta vazia.")

        return response.text.strip()
