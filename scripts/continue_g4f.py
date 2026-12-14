"""Wrapper histórico desativado do piloto específico.

Não é um adaptador de produção. Use scripts/process_inbox.py --apply para
candidaturas genéricas conduzidas pelo agente Browser Use + Gemini.
"""

from __future__ import annotations


if __name__ == "__main__":
    raise SystemExit(
        "Este executor específico foi desativado. "
        "Use scripts/process_inbox.py --apply."
    )
