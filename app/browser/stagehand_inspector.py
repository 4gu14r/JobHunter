from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


PROJECT_ROOT = Path(__file__).resolve().parents[2]
STAGEHAND_ENV = PROJECT_ROOT / ".venv-stagehand"
STAGEHAND_PYTHON = STAGEHAND_ENV / "bin" / "python"
STAGEHAND_WORKER = PROJECT_ROOT / "scripts" / "stagehand_worker.py"


class VisibleField(BaseModel):
    label: str = ""
    field_type: str = ""
    required: bool = False
    name: str = ""
    placeholder: str = ""
    value_present: bool = False
    options: list[str] = Field(default_factory=list)


class PageFieldInventory(BaseModel):
    page_title: str = ""
    page_url: str = ""
    page_purpose: str = ""
    fields: list[VisibleField] = Field(default_factory=list)
    visible_validation_errors: list[str] = Field(default_factory=list)
    primary_actions: list[str] = Field(default_factory=list)


class StagehandInspector:
    """Inspeção somente de leitura via Stagehand, isolado do venv principal.

    Stagehand 4.x exige websockets 16.x, enquanto o Browser Use 1.0.9 do
    projeto mantém websockets 15.0.1. Por isso o SDK roda em .venv-stagehand
    separado e se conecta ao Chromium compartilhado por CDP.
    """

    def __init__(self) -> None:
        self.model = os.getenv(
            "JOBHUNTER_STAGEHAND_MODEL",
            "google/gemini-3.8-flash",
        )

    @staticmethod
    def _python() -> Path | None:
        configured = os.getenv("JOBHUNTER_STAGEHAND_PYTHON")
        candidate = Path(configured).expanduser() if configured else STAGEHAND_PYTHON
        return candidate if candidate.is_file() else None

    def _run_worker(self, *arguments: str, timeout: int = 90) -> dict[str, Any]:
        python = self._python()
        if python is None or not STAGEHAND_WORKER.is_file():
            return {
                "available": False,
                "reason": "Stagehand isolado não instalado; Browser Use seguirá normalmente.",
            }

        try:
            if arguments and arguments[0] == "inspect":
                # Compartilha o limitador do Gemini com Browser Use e Pensador.
                from app.ai.gemini_rate_limiter import acquire_request_slot_sync

                acquire_request_slot_sync()

            result = subprocess.run(
                [str(python), str(STAGEHAND_WORKER), *arguments],
                cwd=PROJECT_ROOT,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
                env=os.environ.copy(),
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            return {
                "available": False,
                "reason": f"Worker Stagehand indisponível ({type(error).__name__}).",
            }

        for line in reversed((result.stdout or "").splitlines()):
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict):
                if result.returncode == 0:
                    return payload
                return {
                    "available": False,
                    "reason": str(payload.get("error") or "Worker Stagehand falhou."),
                }

        return {
            "available": False,
            "reason": "Worker Stagehand não retornou JSON válido.",
        }

    def launch_browser(self, user_data_dir: Path) -> str | None:
        """Inicia Chromium pelo Stagehand e devolve o endpoint CDP."""
        result = self._run_worker(
            "launch",
            "--user-data-dir",
            str(user_data_dir),
            timeout=60,
        )
        cdp_url = result.get("cdp_url")
        return str(cdp_url) if result.get("available") and cdp_url else None

    def inspect_fields(self, cdp_url: str | None) -> dict[str, Any]:
        """Extrai inventário da página atual sem realizar ações de escrita."""
        if not cdp_url:
            return {
                "available": False,
                "reason": "Chromium iniciado diretamente pelo Browser Use; sem CDP Stagehand.",
            }
        return self._run_worker(
            "inspect",
            "--cdp-url",
            cdp_url,
            "--model",
            self.model,
            timeout=90,
        )
