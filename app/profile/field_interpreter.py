from __future__ import annotations

import json
import re
import unicodedata
from typing import Any


_COMPOUND_GIVEN_NAMES = {
    "ana clara", "ana luiza", "ana paula", "joao pedro", "joao victor",
    "joao vitor", "maria clara", "maria eduarda", "maria fernanda",
    "maria julia", "maria luiza", "pedro henrique", "luiz felipe",
    "luiz henrique", "vitor hugo",
}

_STATE_ALIASES = {
    "df": "distrito federal",
    "distrito federal": "distrito federal",
    "go": "goias", "goias": "goias",
    "mg": "minas gerais", "minas gerais": "minas gerais",
    "sp": "sao paulo", "sao paulo": "sao paulo",
    "rj": "rio de janeiro", "rio de janeiro": "rio de janeiro",
    "es": "espirito santo", "espirito santo": "espirito santo",
    "pr": "parana", "parana": "parana",
    "sc": "santa catarina", "santa catarina": "santa catarina",
    "rs": "rio grande do sul", "rio grande do sul": "rio grande do sul",
    "ba": "bahia", "bahia": "bahia",
    "pe": "pernambuco", "pernambuco": "pernambuco",
    "ce": "ceara", "ceara": "ceara",
    "am": "amazonas", "amazonas": "amazonas",
    "pa": "para", "para": "para",
    "rn": "rio grande do norte", "rio grande do norte": "rio grande do norte",
    "pb": "paraiba", "paraiba": "paraiba",
    "al": "alagoas", "alagoas": "alagoas",
    "se": "sergipe", "sergipe": "sergipe",
    "pi": "piaui", "piaui": "piaui",
    "ma": "maranhao", "maranhao": "maranhao",
    "to": "tocantins", "tocantins": "tocantins",
    "ro": "rondonia", "rondonia": "rondonia",
    "rr": "roraima", "roraima": "roraima",
    "ac": "acre", "acre": "acre",
    "ap": "amapa", "amapa": "amapa",
    "mt": "mato grosso", "mato grosso": "mato grosso",
    "ms": "mato grosso do sul", "mato grosso do sul": "mato grosso do sul",
}


def normalize(value: object) -> str:
    source = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", str(value or ""))
    raw = unicodedata.normalize("NFKD", source)
    raw = "".join(ch for ch in raw if not unicodedata.combining(ch))
    raw = raw.casefold()
    raw = re.sub(r"[^a-z0-9]+", " ", raw)
    return " ".join(raw.split())


def _first(mapping: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = mapping.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def split_candidate_name(candidate: dict[str, Any]) -> dict[str, str]:
    """Resolve first/last/full names, preferring explicit profile fields."""
    full = _first(candidate, "full_name", "name", "nome_completo", "nome")
    first = _first(candidate, "first_name", "given_name", "primeiro_nome")
    last = _first(candidate, "last_name", "surname", "family_name", "sobrenome")

    if first and last:
        return {"first_name": first, "last_name": last, "full_name": full or f"{first} {last}".strip()}

    parts = full.split()
    if not first and parts:
        if len(parts) >= 2 and normalize(" ".join(parts[:2])) in _COMPOUND_GIVEN_NAMES:
            first = " ".join(parts[:2])
            remaining = parts[2:]
        else:
            first = parts[0]
            remaining = parts[1:]
    elif first and parts and normalize(" ".join(parts)).startswith(normalize(first)):
        remaining = parts[len(first.split()):]
    else:
        remaining = parts[1:] if parts else []

    if not last:
        last = " ".join(remaining).strip()

    if not full:
        full = " ".join(part for part in (first, last) if part)

    return {"first_name": first, "last_name": last, "full_name": full}


def resolve_profile_field(
    candidate: dict[str, Any],
    *,
    label: str = "",
    name: str = "",
    placeholder: str = "",
    autocomplete: str = "",
    nearby_context: str = "",
) -> dict[str, str]:
    """Map a form field to a canonical candidate-profile value without guessing."""
    names = split_candidate_name(candidate)
    location = candidate.get("location") or {}
    address = candidate.get("address_details") or {}

    values = {
        "email": _first(candidate, "primary_email", "email"),
        "first_name": names["first_name"],
        "last_name": names["last_name"],
        "full_name": names["full_name"],
        "phone": _first(candidate, "phone", "mobile", "telephone"),
        "address": _first(address, "address", "street") or _first(candidate, "full_address"),
        "complement": _first(address, "complement", "address_line2"),
        "neighborhood": (
            _first(address, "neighborhood")
            or _first(location, "neighborhood", "area")
        ),
        "city": _first(address, "city") or _first(location, "city"),
        "state": _first(address, "state") or _first(location, "state"),
        "postal_code": _first(address, "postal_code", "zip_code", "cep"),
        "country": _first(address, "country") or _first(location, "country"),
    }

    def classify(signal: str) -> str | None:
        normalized = normalize(signal)
        if not normalized:
            return None

        if any(token in normalized.split() for token in ("email", "username")) or normalized == "e mail":
            return "email"
        if any(token in normalized for token in ("phone", "telephone", "mobile", "celular", "telefone")) or normalized in {"tel", "tel national"}:
            return "phone"
        if any(token in normalized for token in ("address line 2", "address line2", "complement", "complemento")):
            return "complement"
        if any(token in normalized for token in ("neighborhood", "bairro", "district")):
            return "neighborhood"
        if any(token in normalized for token in ("address level2", "cidade", "city")):
            return "city"
        if "address level1" in normalized or "state" in normalized or normalized == "uf" or ("estado" in normalized and "civil" not in normalized):
            return "state"
        if any(token in normalized for token in ("country", "pais", "country name")):
            return "country"
        if any(token in normalized for token in ("postal code", "zip code", "postal", "cep")):
            return "postal_code"
        if any(token in normalized for token in ("street address", "address line 1", "address line1", "endereco", "logradouro")) or normalized == "address":
            return "address"
        if any(token in normalized for token in ("sobrenome", "ultimo nome", "last name", "family name", "surname")):
            return "last_name"
        if any(token in normalized for token in ("primeiro nome", "first name", "given name", "forename")):
            return "first_name"
        if any(token in normalized for token in ("nome completo", "full name", "your name", "candidate name")):
            return "full_name"
        if normalized in {"nome", "name"}:
            return "generic_name"
        return None

    signals = [label, name, placeholder, autocomplete]
    classified = [kind for signal in signals if (kind := classify(signal))]
    strong_kinds = {kind for kind in classified if kind != "generic_name"}

    # Explicit first/last/full-name or address signals must agree. A generic
    # "name" attribute is weaker than an explicit label/autocomplete.
    if len(strong_kinds) > 1:
        return {"field_type": "unknown", "value": "", "confidence": "none"}
    if strong_kinds:
        kind = next(iter(strong_kinds))
    elif "generic_name" in classified:
        kind = "full_name"
    elif nearby_context:
        nearby_kind = classify(nearby_context)
        if not nearby_kind:
            return {"field_type": "unknown", "value": "", "confidence": "none"}
        kind = "full_name" if nearby_kind == "generic_name" else nearby_kind
    else:
        return {"field_type": "unknown", "value": "", "confidence": "none"}
    value = values.get(kind, "")
    return {
        "field_type": kind,
        "value": value,
        "confidence": "high" if value else "none",
    }


def _state(value: object) -> str:
    normalized = normalize(value)
    return _STATE_ALIASES.get(normalized, normalized)


def _city_from_option_label(label: str, state: str, country: str = "Brasil") -> str:
    normalized = normalize(label)
    wanted_state = _state(state)
    if wanted_state:
        aliases = [
            alias for alias, canonical in _STATE_ALIASES.items()
            if canonical == wanted_state
        ]
        for alias in sorted(aliases, key=len, reverse=True):
            normalized = re.sub(
                rf"\b{re.escape(alias)}\b",
                " ",
                normalized,
            )
    wanted_country = normalize(country)
    if wanted_country in {"brasil", "brazil"}:
        normalized = re.sub(r"\b(?:brasil|brazil)\b", " ", normalized)
    return normalize(normalized)


def rank_location_options(
    *,
    city: str,
    state: str,
    country: str = "Brasil",
    options: list[dict[str, Any]] | list[str],
) -> dict[str, Any]:
    """Choose only an unambiguous exact city + state option; never fuzzy-match cities."""
    wanted_city = normalize(city)
    wanted_state = _state(state)
    wanted_country = normalize(country)
    ranked: list[dict[str, Any]] = []

    for option in options:
        if isinstance(option, str):
            label, value = option, option
            metadata = ""
        elif isinstance(option, dict):
            label = str(option.get("label") or option.get("text") or option.get("name") or "")
            value = str(option.get("value") or label)
            metadata = " ".join(str(option.get(k) or "") for k in ("city", "state", "country", "region"))
        else:
            continue

        combined = normalize(f"{label} {metadata}")
        city_match = bool(wanted_city and re.search(rf"(?<![a-z0-9]){re.escape(wanted_city)}(?![a-z0-9])", combined))
        # Reject a longer city such as Brasília de Minas when only Brasília is requested.
        option_city = _city_from_option_label(label, state, country)
        metadata_tokens = metadata.split()
        metadata_city = normalize(metadata_tokens[0] if metadata_tokens else "")
        exact_city = option_city == wanted_city or metadata_city == wanted_city
        state_match = bool(wanted_state and (wanted_state in combined or any(_state(token) == wanted_state for token in combined.split())))
        has_country = any(token in combined for token in ("brasil", "brazil", "portugal", "argentina", "chile", "uruguai"))
        if wanted_country in {"brasil", "brazil"}:
            country_match = not has_country or "brasil" in combined or "brazil" in combined
        else:
            country_match = not has_country or wanted_country in combined
        score = (4 if exact_city else 0) + (4 if state_match else 0) + (1 if country_match else 0)
        ranked.append({
            "label": label, "value": value, "score": score,
            "exact_city": exact_city, "state_match": state_match,
            "country_match": country_match, "city_match": city_match,
        })

    matches = [item for item in ranked if item["exact_city"] and item["state_match"] and item["country_match"]]
    if len(matches) == 1:
        chosen = matches[0]
        return {"status": "matched", "value": chosen["value"], "label": chosen["label"], "reason": "Cidade e estado correspondem exatamente ao perfil.", "options": ranked}
    if len(matches) > 1:
        return {"status": "ambiguous", "value": "", "reason": "Mais de uma opção corresponde à cidade e ao estado; não selecionar automaticamente.", "options": ranked}
    return {"status": "not_found", "value": "", "reason": "Nenhuma opção corresponde exatamente à cidade e ao estado do perfil.", "options": ranked}


def rank_city_options(
    *,
    city: str,
    state: str,
    options: list[dict[str, Any]] | list[str],
) -> dict[str, Any]:
    """Choose a unique exact city option; reject an explicitly mismatching state."""
    wanted_city = normalize(city)
    wanted_state = _state(state)
    ranked: list[dict[str, Any]] = []

    for option in options:
        if isinstance(option, str):
            label, value = option, option
            metadata_city = ""
            metadata_state = ""
        elif isinstance(option, dict):
            label = str(option.get("label") or option.get("text") or option.get("name") or "")
            value = str(option.get("value") or label)
            metadata_city = str(option.get("city") or "")
            metadata_state = str(option.get("state") or option.get("uf") or "")
        else:
            continue

        option_city = normalize(metadata_city) if metadata_city else _city_from_option_label(label, state)
        normalized_label = normalize(label)
        state_aliases = [
            alias for alias, canonical in _STATE_ALIASES.items()
            if canonical == wanted_state
        ]
        label_has_wanted_state = any(
            re.search(rf"\b{re.escape(alias)}\b", normalized_label)
            for alias in state_aliases
        )
        option_state = metadata_state or (state if label_has_wanted_state else "")
        exact_city = bool(wanted_city and option_city == wanted_city)
        state_match = _state(option_state) == wanted_state if option_state else None
        ranked.append({
            "label": label,
            "value": value,
            "exact_city": exact_city,
            "state_match": state_match,
        })

    state_matches = [
        item for item in ranked
        if item["exact_city"] and item["state_match"] is True
    ]
    unspecified_state_matches = [
        item for item in ranked
        if item["exact_city"] and item["state_match"] is None
    ]
    matches = state_matches or unspecified_state_matches
    if len(matches) == 1:
        chosen = matches[0]
        return {
            "status": "matched",
            "value": chosen["value"],
            "label": chosen["label"],
            "reason": "Cidade corresponde exatamente ao perfil e nenhum estado divergente foi encontrado.",
            "options": ranked,
        }
    if len(matches) > 1:
        return {
            "status": "ambiguous",
            "value": "",
            "reason": "Mais de uma opção corresponde à cidade; não selecionar automaticamente.",
            "options": ranked,
        }
    return {
        "status": "not_found",
        "value": "",
        "reason": "Nenhuma opção corresponde exatamente à cidade do perfil.",
        "options": ranked,
    }


def rank_state_options(
    *,
    state: str,
    options: list[dict[str, Any]] | list[str],
) -> dict[str, Any]:
    """Choose only a unique exact state/UF option for a separate state field."""
    wanted_state = _state(state)
    ranked: list[dict[str, Any]] = []

    for option in options:
        if isinstance(option, str):
            label, value = option, option
            metadata_state = ""
        elif isinstance(option, dict):
            label = str(option.get("label") or option.get("text") or option.get("name") or "")
            value = str(option.get("value") or label)
            metadata_state = str(option.get("state") or option.get("uf") or "")
        else:
            continue

        pieces = [piece.strip() for piece in re.split(r"[()/,;-]", label) if piece.strip()]
        pieces.extend([value.strip(), metadata_state.strip()])
        exact_match = any(_state(piece) == wanted_state for piece in pieces)
        ranked.append({
            "label": label,
            "value": value,
            "exact_state": exact_match,
        })

    matches = [item for item in ranked if item["exact_state"]]
    if len(matches) == 1:
        chosen = matches[0]
        return {
            "status": "matched",
            "value": chosen["value"],
            "label": chosen["label"],
            "reason": "Estado/UF corresponde exatamente ao perfil.",
            "options": ranked,
        }
    if len(matches) > 1:
        return {
            "status": "ambiguous",
            "value": "",
            "reason": "Mais de uma opção corresponde ao estado do perfil.",
            "options": ranked,
        }
    return {
        "status": "not_found",
        "value": "",
        "reason": "Nenhuma opção corresponde exatamente ao estado do perfil.",
        "options": ranked,
    }


def parse_options_json(raw: str) -> list[dict[str, Any]] | list[str]:
    data = json.loads(raw)
    if not isinstance(data, list):
        raise ValueError("As opções precisam ser uma lista JSON.")
    return data
