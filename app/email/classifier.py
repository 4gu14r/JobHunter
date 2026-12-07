from __future__ import annotations

import re
from typing import Any


JOB_KEYWORDS = [
    "vaga",
    "vagas",
    "oportunidade de emprego",
    "oportunidade profissional",
    "processo seletivo",
    "recrutamento",
    "seleção",
    "selecao",
    "candidatura",
    "candidatar",
    "assistente administrativo",
    "auxiliar administrativo",
    "assistente financeiro",
    "auxiliar financeiro",
    "estágio",
    "estagio",
    "trainee",
    "emprego",
]

JOB_PLATFORMS = [
    "gupy",
    "infojobs",
    "catho",
    "vagas.com",
    "linkedin",
    "indeed",
    "solides",
    "workday",
    "greenhouse",
    "lever",
]


def classify_message(message: dict[str, Any]) -> dict[str, Any]:
    subject = message.get("subject", "").lower()
    sender = message.get("sender", "").lower()

    normalized_subject = re.sub(r"\s+", " ", subject)

    keyword_matches = [
        keyword for keyword in JOB_KEYWORDS
        if keyword in normalized_subject
    ]

    platform_matches = [
        platform for platform in JOB_PLATFORMS
        if platform in sender
    ]

    if keyword_matches:
        classification = "POSSIVEL_VAGA"
    elif platform_matches:
        classification = "MENSAGEM_DE_PLATAFORMA"
    else:
        classification = "NAO_IDENTIFICADO"

    return {
        **message,
        "classification": classification,
        "matched_keywords": keyword_matches,
        "matched_platforms": platform_matches,
    }
