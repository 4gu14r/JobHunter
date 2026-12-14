from __future__ import annotations

"""Read-only local preflight for JobHunter.

The doctor never prints secret values, reads browser cookies, connects to Gmail,
starts a browser, creates directories, or modifies the SQLite database.
"""

import argparse
import importlib.util
import json
import os
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Check:
    label: str
    state: str
    detail: str


def _module_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ModuleNotFoundError, ValueError):
        return False


def _read_env_file(path: Path) -> dict[str, str]:
    """Read only key/value configuration; callers must never print values."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("'").strip('"')
        if key:
            values[key] = value
    return values


def _json_object(path: Path) -> dict | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _profile_is_valid(profile: dict | None) -> tuple[bool, str]:
    if profile is None:
        return False, "arquivo ausente ou JSON inválido"
    required = ("candidate", "education", "experience", "skills", "resumes")
    missing = [key for key in required if key not in profile]
    if missing:
        return False, "estrutura incompleta"
    if not isinstance(profile.get("candidate"), dict):
        return False, "seção do candidato inválida"
    if not isinstance(profile.get("resumes"), dict):
        return False, "configuração de currículos inválida"
    return True, "estrutura básica válida"


def _database_check(path: Path) -> tuple[str, str]:
    if not path.is_file():
        return "INFO", "banco ainda não criado; será inicializado pelo aplicativo"

    safe_path = quote(path.as_posix(), safe="/:")
    try:
        connection = sqlite3.connect(f"file:{safe_path}?mode=ro", uri=True)
        try:
            rows = connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
            tables = {row[0] for row in rows}
        finally:
            connection.close()
    except sqlite3.Error:
        return "FAIL", "arquivo existe, mas não pôde ser lido em modo somente leitura"

    expected = {"email_queue", "processed_emails", "application_queue"}
    missing = expected - tables
    if missing:
        return "WARN", "esquema incompleto; execute uma migração/initialização controlada"
    return "OK", "SQLite legível em modo somente leitura; tabelas principais presentes (nenhum dado exibido)"


def collect_checks(root: Path = ROOT) -> list[Check]:
    checks: list[Check] = []

    checks.append(Check(
        "Python",
        "OK" if sys.version_info >= (3, 12) else "FAIL",
        f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
    ))

    for module, label in (
        ("dotenv", "python-dotenv"),
        ("google.genai", "Google GenAI SDK"),
        ("googleapiclient.discovery", "Google API Client"),
        ("google_auth_oauthlib.flow", "Google OAuth"),
        ("browser_use", "Browser Use"),
        ("pydantic_ai.models.google", "Pydantic AI Google provider"),
        ("playwright", "Playwright"),
    ):
        available = _module_available(module)
        checks.append(Check(label, "OK" if available else "FAIL",
                            "instalado" if available else "não instalado"))

    env_path = root / ".env"
    env_values = _read_env_file(env_path)
    # Process environment takes precedence over the local .env file.
    api_key_present = any(
        bool(os.environ.get(key) or env_values.get(key))
        for key in ("GOOGLE_API_KEY", "GEMINI_API_KEY")
    )
    checks.append(Check(
        "Chave Gemini",
        "OK" if api_key_present else "FAIL",
        "configurada (valor oculto)" if api_key_present else "não encontrada no ambiente/.env",
    ))

    allow_gemini = (
        os.environ.get("JOBHUNTER_ALLOW_GEMINI")
        or env_values.get("JOBHUNTER_ALLOW_GEMINI", "")
    ).strip().lower() == "true"
    checks.append(Check(
        "Execução Gemini habilitada",
        "OK" if allow_gemini else "WARN",
        "habilitada" if allow_gemini else "desabilitada; defina JOBHUNTER_ALLOW_GEMINI=true para executar",
    ))

    oauth_config = root / "secrets" / "gmail_oauth_client.json"
    oauth_data = _json_object(oauth_config) if oauth_config.is_file() else None
    oauth_valid = bool(
        oauth_data
        and (isinstance(oauth_data.get("installed"), dict)
             or isinstance(oauth_data.get("web"), dict))
    )
    checks.append(Check(
        "Cliente OAuth Gmail",
        "OK" if oauth_valid else "FAIL",
        "arquivo JSON válido (conteúdo oculto)" if oauth_valid else "ausente ou inválido em secrets/",
    ))

    token_path = root / "secrets" / "gmail_token.json"
    token_data = _json_object(token_path) if token_path.is_file() else None
    token_valid = bool(
        token_data
        and (token_data.get("refresh_token") or token_data.get("token"))
        and token_data.get("client_id")
    )
    checks.append(Check(
        "Sessão OAuth Gmail",
        "OK" if token_valid else "WARN",
        "token local encontrado (validade não testada)" if token_valid
        else "token não encontrado/válido; login OAuth será necessário",
    ))

    profile_path = root / "data" / "profile" / "profile.json"
    profile_data = _json_object(profile_path) if profile_path.is_file() else None
    profile_valid, profile_detail = _profile_is_valid(profile_data)
    checks.append(Check(
        "Perfil profissional",
        "OK" if profile_valid else "FAIL",
        profile_detail,
    ))

    resumes_dir = root / "data" / "resumes"
    administrative_resume = resumes_dir / "Curriculo_Joao_Victor_Administrativo.pdf"
    technical_resume = resumes_dir / "Curriculo_Joao_Victor_Tecnico.pdf"
    existing_resumes = sum(path.is_file() for path in (
        administrative_resume, technical_resume
    ))
    checks.append(Check(
        "Currículos locais",
        "OK" if existing_resumes else "FAIL",
        f"{existing_resumes}/2 currículos padrão encontrados (nomes e conteúdo ocultos)",
    ))

    headless_value = (
        os.environ.get("JOBHUNTER_HEADLESS")
        or env_values.get("JOBHUNTER_HEADLESS", "true")
    ).strip().lower()
    headless_enabled = headless_value not in {"0", "false", "no", "off"}
    checks.append(Check(
        "Modo do navegador",
        "INFO",
        "headless (adequado ao worker)" if headless_enabled
        else "visível (adequado ao login manual/teste assistido)",
    ))

    browser_profile = root / "data" / "browser-profile"
    checks.append(Check(
        "Perfil do navegador",
        "OK" if browser_profile.is_dir() else "INFO",
        "diretório local presente; autenticação não foi inspecionada"
        if browser_profile.is_dir()
        else "será criado ao iniciar o navegador; sessão do portal ainda precisa de login",
    ))

    chromium_path = None
    if _module_available("playwright"):
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as playwright:
                chromium_path = Path(playwright.chromium.executable_path)
        except Exception:
            chromium_path = None
    chromium_ready = bool(chromium_path and chromium_path.is_file())
    checks.append(Check(
        "Chromium do Playwright",
        "OK" if chromium_ready else "FAIL",
        "executável instalado" if chromium_ready else "não encontrado; execute python -m playwright install chromium",
    ))

    database_state, database_detail = _database_check(
        root / "data" / "jobhunter.sqlite3"
    )
    checks.append(Check("Banco SQLite", database_state, database_detail))

    return checks


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Verificação local somente leitura do ambiente JobHunter."
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="retorna código diferente de zero também para avisos",
    )
    args = parser.parse_args()

    print("JOBHUNTER — DIAGNÓSTICO LOCAL (SOMENTE LEITURA)")
    print(f"Diretório do projeto: {ROOT}")
    print("Nenhuma chave, informação pessoal, cookie ou registro de vaga será exibido.\n")

    checks = collect_checks()
    for check in checks:
        print(f"[{check.state:4}] {check.label}: {check.detail}")

    failures = sum(check.state == "FAIL" for check in checks)
    warnings = sum(check.state == "WARN" for check in checks)
    print(f"\nResumo: {len(checks)} verificações | {failures} bloqueios | {warnings} avisos")

    if failures or (args.strict and warnings):
        print("Resultado: ambiente ainda não está pronto para execução completa.")
        return 1

    print("Resultado: pré-requisitos locais verificados. A autenticação real do portal ainda exige teste.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
