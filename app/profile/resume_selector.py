from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESUMES_DIR = ROOT / "data" / "resumes"

RESUMES = {
    "administrativo": (
        RESUMES_DIR / "Curriculo_Joao_Victor_Administrativo.pdf"
    ),
    "tecnico": (
        RESUMES_DIR / "Curriculo_Joao_Victor_Tecnico.pdf"
    ),
}

ADMIN_KEYWORDS = {
    "assistente tecnico administrativo": 12,
    "assistente administrativo": 12,
    "auxiliar administrativo": 12,
    "analista administrativo": 10,
    "assistente financeiro": 9,
    "auxiliar financeiro": 9,
    "apoio administrativo": 8,
    "apoio operacional": 7,
    "rotinas administrativas": 6,
    "departamento pessoal": 5,
    "assistente de cadastro": 5,
    "contas a pagar": 5,
    "contas a receber": 5,
    "recepcionista": 4,
    "administrativo": 3,
    "planilhas": 2,
    "documentos": 2,
}

TECH_KEYWORDS = {
    "software engineer": 12,
    "engenheiro de software": 12,
    "desenvolvedor": 12,
    "programador": 12,
    "full stack": 12,
    "web developer": 12,
    "analista de sistemas": 10,
    "analista de dados": 10,
    "analista dados": 10,
    "analista bi": 9,
    "business intelligence": 9,
    "cientista de dados": 10,
    "suporte tecnico": 8,
    "help desk": 8,
    "service desk": 8,
    "devops": 10,
    "infraestrutura": 7,
    "power bi": 6,
    "banco de dados": 6,
    "python": 5,
    "java": 5,
    "php": 5,
    "sql": 5,
    ".net": 5,
    "linux": 4,
    "programacao": 5,
    "tecnologia da informacao": 8,
    "qa": 5,
}


@dataclass
class ResumeDecision:
    category: str | None
    path: str | None
    administrative_score: int
    technical_score: int
    requires_review: bool
    reason: str

    def to_dict(self) -> dict:
        return asdict(self)


def normalize(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "")
    value = "".join(
        character for character in value
        if not unicodedata.combining(character)
    )
    return re.sub(r"\s+", " ", value.lower()).strip()


def keyword_score(text: str, keywords: dict[str, int]) -> int:
    normalized = normalize(text)
    score = 0

    for keyword, weight in keywords.items():
        pattern = r"(?<!\w)" + re.escape(normalize(keyword)) + r"(?!\w)"
        if re.search(pattern, normalized):
            score += weight

    return score


def select_resume(
    position: str,
    description: str = "",
    requirements: str = "",
    max_bytes: int | None = None,
) -> ResumeDecision:
    title = position or ""
    context = f"{description} {requirements}"

    admin_score = (
        keyword_score(title, ADMIN_KEYWORDS) * 2
        + keyword_score(context, ADMIN_KEYWORDS)
    )

    tech_score = (
        keyword_score(title, TECH_KEYWORDS) * 2
        + keyword_score(context, TECH_KEYWORDS)
    )

    difference = abs(admin_score - tech_score)

    if max(admin_score, tech_score) < 5 or difference < 3:
        return ResumeDecision(
            category=None,
            path=None,
            administrative_score=admin_score,
            technical_score=tech_score,
            requires_review=True,
            reason="Classificação ambígua. É necessária revisão manual.",
        )

    category = (
        "administrativo"
        if admin_score > tech_score
        else "tecnico"
    )

    resume_path = RESUMES[category]

    if not resume_path.is_file():
        return ResumeDecision(
            category=category,
            path=None,
            administrative_score=admin_score,
            technical_score=tech_score,
            requires_review=True,
            reason=f"Arquivo não encontrado: {resume_path}",
        )

    size = resume_path.stat().st_size

    if max_bytes is not None and size > max_bytes:
        return ResumeDecision(
            category=category,
            path=str(resume_path),
            administrative_score=admin_score,
            technical_score=tech_score,
            requires_review=True,
            reason=(
                f"Currículo excede o limite permitido: "
                f"{size} bytes; limite: {max_bytes} bytes."
            ),
        )

    return ResumeDecision(
        category=category,
        path=str(resume_path),
        administrative_score=admin_score,
        technical_score=tech_score,
        requires_review=False,
        reason=f"Selecionado por compatibilidade com a vaga: {category}.",
    )
