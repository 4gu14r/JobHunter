from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from browser_use import Agent, Browser, ChatGoogle

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
if not api_key:
    raise SystemExit("ERRO: chave do Google/Gemini não encontrada no .env")

os.environ["GOOGLE_API_KEY"] = api_key

model = os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite")

browser = Browser(
    "chromium",
    user_data_dir=str(ROOT / "data" / "browser-profile"),
)

agent = Agent(
    task=(
        "Acesse somente https://example.com. "
        "Leia o título da página e o cabeçalho principal. "
        "Não clique em links, não preencha formulários, "
        "não baixe arquivos e não navegue para outros sites. "
        "Informe o título e o cabeçalho encontrados."
    ),
    llm=ChatGoogle(model=model),
    browser=browser,
)

print(f"Modelo Gemini: {model}")
print("Iniciando teste de navegação...")

result = agent.run_sync()

print("\n=== RESULTADO DO BROWSER USE ===")
print(result.final_result())
