from __future__ import annotations

import re
import unicodedata
from pathlib import Path


_STATE_ALIASES = {
    "df": "distrito federal",
    "distrito federal": "distrito federal",
    "df brasil": "distrito federal",
    "distrito federal df": "distrito federal",
}


def normalize_text(value: object) -> str:
    """Normalize user-visible text for conservative equality checks."""
    if value is None:
        return ""

    text = unicodedata.normalize("NFKD", str(value))
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = text.casefold().strip()
    text = re.sub(r"[^\w@.+-]+", " ", text, flags=re.UNICODE)
    return " ".join(text.split())


def _digits(value: object) -> str:
    return re.sub(r"\D", "", str(value or ""))


def _canonical_state(value: object) -> str:
    normalized = normalize_text(value)
    normalized = re.sub(r"\b(df)\b", "df", normalized)
    return _STATE_ALIASES.get(normalized, normalized)


def values_equivalent(field: str, current: object, expected: object) -> bool:
    """Return True when two values mean the same thing for a known field."""
    if current is None or expected is None:
        return current is expected

    field_name = normalize_text(field)

    if field_name in {"estado", "state", "uf", "unidade federativa"}:
        return _canonical_state(current) == _canonical_state(expected)

    if field_name in {"email", "e mail", "primary email", "e-mail"}:
        return str(current).strip().casefold() == str(expected).strip().casefold()

    if field_name in {"telefone", "telefone adicional", "phone", "celular", "mobile"}:
        current_digits = _digits(current)
        expected_digits = _digits(expected)
        if current_digits.startswith("55") and len(current_digits) in {12, 13}:
            current_digits = current_digits[2:]
        if expected_digits.startswith("55") and len(expected_digits) in {12, 13}:
            expected_digits = expected_digits[2:]
        return current_digits == expected_digits

    if field_name in {"curriculo", "currículo", "resume", "arquivo"}:
        return Path(str(current).strip()).name.casefold() == Path(
            str(expected).strip()
        ).name.casefold()

    if field_name in {"pretensao salarial", "pretensão salarial", "salary"}:
        def parse_amount(value: object) -> int | None:
            raw = re.sub(r"[^\d,.-]", "", str(value))
            if not raw:
                return None
            if "," in raw:
                raw = raw.replace(".", "").replace(",", ".")
            elif raw.count(".") == 1 and len(raw.rsplit(".", 1)[1]) == 3:
                raw = raw.replace(".", "")
            try:
                return round(float(raw) * 100)
            except ValueError:
                return None

        left = parse_amount(current)
        right = parse_amount(expected)
        return left is not None and left == right

    return normalize_text(current) == normalize_text(expected)


def decide_field_action(field: str, current: object, expected: object) -> str:
    """Return 'fill', 'keep', or 'correct' without mutating the page."""
    if current is None or not str(current).strip():
        return "fill"
    if values_equivalent(field, current, expected):
        return "keep"
    return "correct"



def decide_resume_action(existing_filename: object, selected_filename: object) -> str:
    """Conservatively decide whether an existing resume should be replaced."""
    existing = Path(str(existing_filename or "").strip()).name.casefold()
    selected = Path(str(selected_filename or "").strip()).name.casefold()

    if not existing:
        return "upload"
    if selected and existing == selected:
        return "keep"
    return "verify_before_replacing"

def format_month_for_control(
    year_month: str,
    control_type: str,
    placeholder: str = "",
) -> str | None:
    """Format YYYY-MM only when the target control does not require a day."""
    match = re.fullmatch(r"(\d{4})-(0[1-9]|1[0-2])", str(year_month).strip())
    if not match:
        return None

    year, month = match.groups()
    input_type = (control_type or "").strip().casefold()
    hint = normalize_text(placeholder).replace(" ", "")

    if input_type == "month":
        return f"{year}-{month}"

    if input_type == "text" and hint in {"mmyyyy", "mmaaaa", "mesano"}:
        return f"{month}/{year}"

    # A full date requires a day that is not present in the candidate profile.
    return None
