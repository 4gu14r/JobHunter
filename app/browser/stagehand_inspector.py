from __future__ import annotations

import json
import logging
import os
import selectors
import subprocess
import sys
import time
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


class StagehandStartupError(RuntimeError):
    """Stagehand/Chromium was installed but the persistent browser failed to start."""


class StagehandInspector:
    """Inspeção somente de leitura via Stagehand, isolado do venv principal.

    Stagehand 4.x exige websockets 16.x, enquanto o Browser Use 1.0.9 do
    projeto mantém websockets 15.0.1. Por isso o SDK roda em .venv-stagehand
    separado e se conecta ao Chromium compartilhado por CDP.

    O worker permanece vivo durante a candidatura. Como browser.disconnect()
    mantém um Chromium local lançado pelo Stagehand aberto, o encerramento
    reconecta ao CDP e chama browser.close() antes de finalizar o worker.
    """

    def __init__(self) -> None:
        self.model = os.getenv(
            "JOBHUNTER_STAGEHAND_MODEL",
            "google/gemini-3.8-flash",
        )
        self._browser_worker: subprocess.Popen[str] | None = None
        self._cdp_url: str | None = None

    @staticmethod
    def _python() -> Path | None:
        configured = os.getenv("JOBHUNTER_STAGEHAND_PYTHON")
        candidate = Path(configured).expanduser() if configured else STAGEHAND_PYTHON
        return candidate if candidate.is_file() else None

    @staticmethod
    def _stop_process(process: subprocess.Popen[str]) -> None:
        try:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
        except OSError:
            try:
                process.kill()
                process.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                pass
        finally:
            if process.stdout is not None:
                try:
                    process.stdout.close()
                except OSError:
                    pass

    def close_browser_worker(self) -> None:
        """Fecha o Chromium via CDP e só depois encerra o processo Stagehand."""
        process = self._browser_worker
        cdp_url = self._cdp_url
        self._browser_worker = None
        self._cdp_url = None

        if process is not None and cdp_url:
            python = self._python()
            if python is not None and STAGEHAND_WORKER.is_file():
                try:
                    result = subprocess.run(
                        [
                            str(python),
                            str(STAGEHAND_WORKER),
                            "close",
                            "--cdp-url",
                            cdp_url,
                        ],
                        cwd=PROJECT_ROOT,
                        capture_output=True,
                        text=True,
                        timeout=30,
                        check=False,
                        env=os.environ.copy(),
                    )
                    if result.returncode != 0:
                        detail = (result.stderr or result.stdout or "").strip()
                        logging.warning(
                            "Stagehand não confirmou o fechamento do Chromium via CDP "
                            "(código %s): %s",
                            result.returncode,
                            detail[-1200:],
                        )
                except (OSError, subprocess.TimeoutExpired) as error:
                    logging.warning(
                        "Não foi possível solicitar o fechamento explícito do Chromium: %s",
                        type(error).__name__,
                    )

        if process is not None:
            self._stop_process(process)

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
        """Inicia Chromium e mantém seu processo proprietário vivo durante a sessão."""
        self.close_browser_worker()
        python = self._python()
        if python is None or not STAGEHAND_WORKER.is_file():
            return None

        process: subprocess.Popen[str] | None = None
        try:
            process = subprocess.Popen(
                [
                    str(python),
                    str(STAGEHAND_WORKER),
                    "launch",
                    "--user-data-dir",
                    str(user_data_dir),
                    "--keep-process",
                ],
                cwd=PROJECT_ROOT,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                env=os.environ.copy(),
            )
            if process.stdout is None:
                raise RuntimeError("Não foi possível ler a resposta do worker Stagehand.")

            deadline = time.monotonic() + 60
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                while time.monotonic() < deadline:
                    if process.poll() is not None and not selector.select(timeout=0):
                        raise RuntimeError("Worker Stagehand encerrou antes de devolver o CDP.")

                    events = selector.select(timeout=max(0.0, deadline - time.monotonic()))
                    if not events:
                        raise TimeoutError("Tempo esgotado ao iniciar o Chromium pelo Stagehand.")

                    line = process.stdout.readline()
                    if not line:
                        raise RuntimeError("Worker Stagehand encerrou sem devolver um resultado.")

                    try:
                        payload = json.loads(line)
                    except json.JSONDecodeError:
                        continue

                    if not isinstance(payload, dict):
                        continue
                    if not payload.get("available"):
                        reason = payload.get("error") or "Worker Stagehand falhou."
                        raise RuntimeError(str(reason))

                    cdp_url = payload.get("cdp_url")
                    if not cdp_url:
                        raise RuntimeError("Stagehand não retornou endpoint CDP.")

                    if process.poll() is not None:
                        raise RuntimeError("Worker Stagehand encerrou logo após iniciar o Chromium.")

                    self._browser_worker = process
                    self._cdp_url = str(cdp_url)
                    process = None
                    return str(cdp_url)

            raise TimeoutError("Tempo esgotado ao iniciar o Chromium pelo Stagehand.")
        except (OSError, RuntimeError, TimeoutError, ValueError) as error:
            raise StagehandStartupError(
                f"Falha ao iniciar Chromium pelo Stagehand: {type(error).__name__}: {error}"
            ) from error
        finally:
            if process is not None:
                self._stop_process(process)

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
