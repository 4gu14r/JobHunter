from __future__ import annotations

import re
import unicodedata
from typing import Any


PROFESSIONAL_PROFILE_FIELDS = (
    "education",
    "experience",
    "skills",
    "certifications",
    "languages",
    "professional_summaries",
    "target_roles",
    "projects",
    "salary_preferences",
)
VALID_DECISIONS = {"apply", "skip", "review"}
VALID_SENIORITY = {"trainee", "junior", "pleno", "senior", "unknown"}


def _normalize_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value or "")
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", normalized.casefold()).strip()


def _bounded_professional_value(value: Any, depth: int = 0) -> Any:
    """Keep only compact, serializable professional information for Gemini."""
    if depth > 4:
        return None
    if isinstance(value, str):
        return value.strip()[:1600]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    if isinstance(value, list):
        return [
            item
            for item in (
                _bounded_professional_value(entry, depth + 1)
                for entry in value[:30]
            )
            if item not in (None, "", [], {})
        ]
    if isinstance(value, dict):
        safe = {}
        for key, entry in list(value.items())[:40]:
            key_text = str(key)
            if any(token in key_text.casefold() for token in (
                "email", "phone", "address", "password", "token", "cpf", "birth",
            )):
                continue
            cleaned = _bounded_professional_value(entry, depth + 1)
            if cleaned not in (None, "", [], {}):
                safe[key_text[:100]] = cleaned
        return safe
    return str(value)[:500]


def professional_profile_for_assessment(profile: dict[str, Any] | None) -> dict[str, Any]:
    """Expose career history and skills without name, contact, address, or secrets."""
    if not isinstance(profile, dict):
        return {}
    result = {}
    for key in PROFESSIONAL_PROFILE_FIELDS:
        if key not in profile:
            continue
        value = _bounded_professional_value(profile[key])
        if value not in (None, "", [], {}):
            result[key] = value
    return result


def classify_position_seniority(position: str) -> str:
    """Classify only the vacancy title, never the ATS/vendor name or URL."""
    title = _normalize_text(position)
    if not title:
        return "unknown"

    senior_patterns = (
        r"\b(senior|sr\.?|staff|principal)\b",
        r"\b(tech|technical|team|engineering|developer|development|data)\s+lead\b",
        r"\blead\s+(developer|engineer|architect|data|software)\b",
    )
    if any(re.search(pattern, title) for pattern in senior_patterns):
        return "senior"

    if re.search(r"\b(pleno|mid[- ]level|mid level|intermediate)\b", title):
        return "pleno"
    if re.search(r"\b(junior|jr\.?)\b", title):
        return "junior"
    if re.search(r"\b(trainee|intern|estagiario|estagio)\b", title):
        return "trainee"
    return "unknown"


def normalize_fit_assessment(
    vacancy: dict[str, Any],
    candidate_profile: dict[str, Any] | None,
    raw_assessment: Any,
) -> dict[str, Any]:
    """Validate Gemini's fit decision and enforce the candidate's seniority ceiling.

    Candidate policy: only junior and pleno roles are automatically in scope. Trainee/intern
    and senior/lead/staff/principal roles are excluded. Ambiguous or low-confidence
    assessments are held out of the application queue rather than treated as approved.
    """
    safe_profile = professional_profile_for_assessment(candidate_profile)
    position = str(vacancy.get("position") or "")
    title_seniority = classify_position_seniority(position)

    if not safe_profile:
        raw = {}
        fallback_reason = "Perfil profissional indisponível para comparar a vaga."
    else:
        raw = raw_assessment if isinstance(raw_assessment, dict) else {}
        fallback_reason = "O Gemini não retornou uma avaliação de compatibilidade válida."

    decision = str(raw.get("decision") or "review").strip().casefold()
    if decision not in VALID_DECISIONS:
        decision = "review"

    seniority = _normalize_text(str(raw.get("seniority") or title_seniority or "unknown"))
    if seniority in {"mid", "mid-level", "mid level", "intermediate"}:
        seniority = "pleno"
    if seniority in {
        "senior", "sr", "sr.", "lead", "tech lead", "team lead", "staff",
        "principal", "principal engineer", "senior lead", "sênior",
    }:
        seniority = "senior"
    if seniority in {"intern", "internship", "estagio", "estagiario"}:
        seniority = "trainee"
    if seniority not in VALID_SENIORITY:
        seniority = title_seniority if title_seniority != "unknown" else "unknown"

    # The title itself is a hard exclusion. "Senior" as an ATS brand/domain is
    # irrelevant because only the extracted vacancy title is checked.
    seniority_blocked = title_seniority == "senior" or seniority == "senior"
    trainee_blocked = seniority == "trainee"
    if title_seniority == "senior":
        seniority = "senior"
    hard_level_block = seniority_blocked or trainee_blocked
    if hard_level_block:
        decision = "skip"

    try:
        score = max(0, min(100, int(raw.get("match_score", 0))))
    except (TypeError, ValueError):
        score = 0

    try:
        confidence = max(0.0, min(1.0, float(raw.get("confidence", 0.0))))
    except (TypeError, ValueError):
        confidence = 0.0

    if not hard_level_block and not safe_profile:
        decision = "review"
    elif not hard_level_block and seniority not in {"junior", "pleno"}:
        decision = "review"
    elif not hard_level_block and decision == "apply" and (score < 65 or confidence < 0.65):
        decision = "review"

    reasons = raw.get("reasons", [])
    if isinstance(reasons, str):
        reasons = [reasons]
    if not isinstance(reasons, list):
        reasons = []
    reasons = [str(item).strip()[:400] for item in reasons if str(item).strip()][:8]

    if title_seniority == "senior" or seniority == "senior":
        reasons.insert(0, "Vaga de nível sênior/lead fora do limite autorizado; não candidatar.")
    elif trainee_blocked:
        reasons.insert(0, "Vaga trainee/estágio fora dos níveis Júnior e Pleno aprovados; não candidatar.")
    elif not safe_profile:
        reasons.insert(0, fallback_reason)
    elif not raw:
        reasons.insert(0, fallback_reason)
    elif decision == "review" and score < 65:
        reasons.insert(0, "Compatibilidade insuficiente para aprovação automática.")

    def clean_items(name: str) -> list[str]:
        value = raw.get(name, [])
        if isinstance(value, str):
            value = [value]
        if not isinstance(value, list):
            return []
        return [str(item).strip()[:200] for item in value if str(item).strip()][:12]

    return {
        "decision": decision,
        "match_score": score,
        "confidence": round(confidence, 3),
        "seniority": seniority,
        "reasons": reasons[:8],
        "matched_skills": clean_items("matched_skills"),
        "missing_requirements": clean_items("missing_requirements"),
        "policy": "junior_pleno_only",
    }
