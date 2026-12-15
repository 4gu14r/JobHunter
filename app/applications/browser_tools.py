from __future__ import annotations

import json
import re
from email.utils import parseaddr
from urllib.parse import urlsplit
from app.email.gmail import GmailConnector

from browser_use import Tools

from app.profile.profile_store import load_profile
from app.profile.field_interpreter import parse_options_json, rank_city_options, rank_location_options, rank_state_options, resolve_profile_field

from app.applications.data_preservation import (
    decide_field_action,
    decide_resume_action,
    format_month_for_control,
    values_equivalent,
)


_MULTIPART_SUFFIXES = {
    "com.br", "net.br", "org.br", "gov.br", "edu.br",
    "co.uk", "org.uk", "ac.uk",
    "com.au", "net.au", "org.au",
    "co.nz", "co.jp",
}


def _sender_domain_candidates(domain: str) -> list[str]:
    labels = domain.split(".")
    candidates = [domain]
    if len(labels) < 2:
        return candidates
    suffix = ".".join(labels[-2:])
    root = ".".join(labels[-3:]) if suffix in _MULTIPART_SUFFIXES and len(labels) >= 3 else suffix
    if root not in candidates:
        candidates.append(root)
    return candidates


def create_application_tools() -> Tools:
    """Create deterministic Browser Use tools for conservative form handling."""
    tools = Tools()

    @tools.action(
        "Compare an existing portal field with the candidate profile before changing it. "
        "Returns KEEP, FILL or CORRECT. Always call this before editing a populated field."
    )
    def compare_existing_field(field: str, portal_value: str, profile_value: str) -> str:
        decision = decide_field_action(field, portal_value, profile_value)
        if decision == "keep":
            return "KEEP: existing portal value is equivalent. Do not modify it."
        if decision == "fill":
            return "FILL: the portal field is empty; enter the profile value."
        return (
            "CORRECT: the existing value differs from the candidate profile. "
            "Replace it only after confirming the field identity."
        )

    @tools.action(
        "Verify a value read back from the live Chromium form against the expected "
        "candidate profile value. Returns VALID or MISMATCH; call after filling "
        "first name, surname, full name, email, phone and other profile fields."
    )
    def verify_candidate_profile_field(
        field_label: str,
        actual_value: str,
        field_name: str = "",
        placeholder: str = "",
        autocomplete: str = "",
        nearby_context: str = "",
    ) -> str:
        profile = load_profile()
        candidate = profile.get("candidate") or {}
        expected = resolve_profile_field(
            candidate,
            label=field_label,
            name=field_name,
            placeholder=placeholder,
            autocomplete=autocomplete,
            nearby_context=nearby_context,
        )
        if expected["field_type"] == "unknown" or not expected["value"]:
            return (
                "UNKNOWN: não foi possível determinar um valor canônico no perfil. "
                "Não avance nem invente; use a ferramenta de comparação apropriada."
            )
        if values_equivalent(field_label, actual_value, expected["value"]):
            return "VALID: o valor real do Chromium corresponde ao perfil."
        return (
            "MISMATCH: o valor real do Chromium diverge do perfil. "
            "Corrija o campo antes de continuar."
        )

    @tools.action(
        "Decide whether the currently attached resume should be kept or uploaded. "
        "Never remove an existing attachment unless its content is verified as incorrect."
    )
    def decide_resume_attachment(
        existing_filename: str,
        selected_resume_filename: str,
    ) -> str:
        decision = decide_resume_action(existing_filename, selected_resume_filename)
        if decision == "keep":
            return "KEEP: correct resume is already attached. Do not remove or upload again."
        if decision == "upload":
            return "UPLOAD: no resume is attached; upload the selected resume."
        return (
            "VERIFY FIRST: a different filename is attached. Do not delete it or upload "
            "a duplicate until you can confirm that the existing file is incorrect. "
            "If its content cannot be verified, preserve it and report the uncertainty."
        )

    @tools.action(
        "Format a candidate experience period stored as YYYY-MM for the actual HTML input. "
        "Returns STOP when the portal requires a day that the profile does not contain."
    )
    def format_experience_date(
        profile_period: str,
        input_type: str,
        placeholder: str = "",
    ) -> str:
        formatted = format_month_for_control(profile_period, input_type, placeholder)
        if formatted is None:
            return (
                "STOP: profile contains only month/year, but this field's format "
                "requires more precision. Do not invent a day."
            )
        return formatted


    @tools.action(
        "Verify the currently selected combined city/region option against the "
        "candidate's city and state. Pass the visible selected option label, not "
        "the hidden numeric value. Returns VALID only for an exact match."
    )
    def verify_candidate_location(actual_option_label: str) -> str:
        profile = load_profile()
        candidate = profile.get("candidate") or {}
        location = candidate.get("location") or {}
        address = candidate.get("address_details") or {}
        city = address.get("city") or location.get("city") or ""
        state = address.get("state") or location.get("state") or ""
        country = address.get("country") or location.get("country") or "Brasil"
        result = rank_location_options(
            city=str(city),
            state=str(state),
            country=str(country),
            options=[actual_option_label],
        )
        if result["status"] == "matched":
            return "VALID: cidade e estado selecionados correspondem ao perfil."
        return "MISMATCH: a opção selecionada não corresponde exatamente ao perfil."

    @tools.action(
        "Match a city-only dropdown against the candidate's exact city. Use this "
        "when city and state are separate fields. Every visible option must be "
        "passed as JSON; never fuzzy-match similar city names."
    )
    def match_candidate_city_options(options_json: str) -> str:
        profile = load_profile()
        candidate = profile.get("candidate") or {}
        location = candidate.get("location") or {}
        address = candidate.get("address_details") or {}
        city = address.get("city") or location.get("city") or ""
        state = address.get("state") or location.get("state") or ""
        if not city:
            return json.dumps({
                "status": "profile_incomplete",
                "value": "",
                "reason": "Cidade não está definida no perfil."
            }, ensure_ascii=False)
        options = parse_options_json(options_json)
        result = rank_city_options(city=str(city), state=str(state), options=options)
        return json.dumps(result, ensure_ascii=False)

    @tools.action(
        "Match a separate state/UF dropdown against the candidate's state in the profile. "
        "Pass every visible option as a JSON array. Only a unique exact state/UF match "
        "can be selected; never guess."
    )
    def match_candidate_state_options(options_json: str) -> str:
        profile = load_profile()
        candidate = profile.get("candidate") or {}
        location = candidate.get("location") or {}
        address = candidate.get("address_details") or {}
        state = address.get("state") or location.get("state") or ""
        if not state:
            return json.dumps({
                "status": "profile_incomplete",
                "value": "",
                "reason": "Estado não está definido no perfil."
            }, ensure_ascii=False)
        options = parse_options_json(options_json)
        result = rank_state_options(state=str(state), options=options)
        return json.dumps(result, ensure_ascii=False)

    @tools.action(
        "Verify the selected city-only dropdown label against the candidate's "
        "exact city and state. Pass the visible label, not the hidden value."
    )
    def verify_candidate_city(actual_option_label: str) -> str:
        profile = load_profile()
        candidate = profile.get("candidate") or {}
        location = candidate.get("location") or {}
        address = candidate.get("address_details") or {}
        city = address.get("city") or location.get("city") or ""
        state = address.get("state") or location.get("state") or ""
        result = rank_city_options(
            city=str(city),
            state=str(state),
            options=[actual_option_label],
        )
        if result["status"] == "matched":
            return "VALID: cidade selecionada corresponde ao perfil."
        return "MISMATCH: cidade selecionada não corresponde exatamente ao perfil."

    @tools.action(
        "Verify a selected state/UF value against the candidate profile. Pass the "
        "visible selected label or abbreviation. Returns VALID only for an exact match."
    )
    def verify_candidate_state(actual_option_label: str) -> str:
        profile = load_profile()
        candidate = profile.get("candidate") or {}
        location = candidate.get("location") or {}
        address = candidate.get("address_details") or {}
        state = address.get("state") or location.get("state") or ""
        result = rank_state_options(
            state=str(state),
            options=[actual_option_label],
        )
        if result["status"] == "matched":
            return "VALID: estado/UF selecionado corresponde ao perfil."
        return "MISMATCH: o estado/UF selecionado não corresponde ao perfil."

    @tools.action(
        "Search the candidate's Gmail using its existing read-only OAuth permission. "
        "Return only a recent verification code from the requested sender domain. "
        "Never return the complete email body."
    )
    def find_email_verification_code(
        sender_domain: str,
        subject_hint: str = "",
    ) -> str:
        domain = (sender_domain or "").lower().strip().lstrip("@")

        if not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", domain):
            return "Domínio do remetente inválido."

        candidates = _sender_domain_candidates(domain)

        connector = GmailConnector()
        inspected = set()

        patterns = [
            re.compile(
                r"(?:verification\s+code|security\s+code|password\s+reset\s+code|reset\s+code|recovery\s+code|c[oó]digo\s+de\s+(?:redefini[cç][aã]o|recupera[cç][aã]o)|otp|one[- ]time\s+"
                r"(?:code|password)|login\s+code|passcode|"
                r"c[oó]digo(?:\s+de\s+(?:verifica[cç][aã]o|acesso|seguran[cç]a))?)"
                r"\D{0,35}([A-Z0-9]{4,8})",
                re.IGNORECASE,
            ),
            re.compile(
                r"(?:your|seu|seus)\s+(?:verification\s+)?(?:code|c[oó]digo)"
                r"\D{0,25}([0-9]{4,8})",
                re.IGNORECASE,
            ),
        ]

        for query_domain in candidates:
            try:
                messages = connector.list_message_ids(
                    query=f"newer_than:1d from:{query_domain}",
                    max_results=20,
                )
            except Exception:
                continue

            for item in messages:
                message_id = item.get("id")
                if not message_id or message_id in inspected:
                    continue

                inspected.add(message_id)

                try:
                    message = connector.get_message_content(message_id)
                except Exception:
                    continue

                sender_address = parseaddr(message.get("sender", ""))[1]
                sender_host = (
                    sender_address.rsplit("@", 1)[-1].lower()
                    if "@" in sender_address else ""
                )

                matches_domain = any(
                    sender_host == candidate
                    or sender_host.endswith("." + candidate)
                    or candidate.endswith("." + sender_host)
                    for candidate in candidates
                )

                if not matches_domain:
                    continue

                subject = message.get("subject", "")
                if subject_hint and subject_hint.casefold() not in (
                    subject + " " + message.get("body", "")
                ).casefold():
                    continue

                body = message.get("body", "")
                searchable_text = subject + "\n" + body

                for pattern in patterns:
                    match = pattern.search(searchable_text)
                    if match:
                        return (
                            f"Código de verificação encontrado no Gmail "
                            f"({sender_host}): {match.group(1)}"
                        )

        return (
            "Nenhum código de verificação recente foi encontrado para "
            f"o domínio informado ({domain})."
        )


    @tools.action(
        "Resolve a form field against the real candidate profile. Always use this "
        "before filling name, surname, email, city, state or address fields. "
        "Returns a JSON decision; never guess when field_type is unknown."
    )
    def resolve_candidate_profile_field(
        field_label: str = "",
        field_name: str = "",
        placeholder: str = "",
        autocomplete: str = "",
        nearby_context: str = "",
    ) -> str:
        profile = load_profile()
        candidate = profile.get("candidate") or {}
        result = resolve_profile_field(
            candidate,
            label=field_label,
            name=field_name,
            placeholder=placeholder,
            autocomplete=autocomplete,
            nearby_context=nearby_context,
        )
        return json.dumps(result, ensure_ascii=False)

    @tools.action(
        "Compare all available location dropdown options against the candidate's "
        "city AND state in the profile. Pass the visible options as a JSON array. "
        "Only a unique exact city+state match can be selected; never choose a "
        "similar city such as Brasília de Minas for Brasília/DF."
    )
    def match_candidate_location(options_json: str) -> str:
        profile = load_profile()
        candidate = profile.get("candidate") or {}
        location = candidate.get("location") or {}
        address = candidate.get("address_details") or {}
        city = address.get("city") or location.get("city") or ""
        state = address.get("state") or location.get("state") or ""
        country = address.get("country") or location.get("country") or "Brasil"
        if not city or not state:
            return json.dumps({
                "status": "profile_incomplete",
                "value": "",
                "reason": "Cidade ou estado não está definido no perfil."
            }, ensure_ascii=False)
        options = parse_options_json(options_json)
        result = rank_location_options(
            city=str(city), state=str(state), country=str(country), options=options
        )
        return json.dumps(result, ensure_ascii=False)

    @tools.action(
        "Search Gmail for a recent account verification or password-reset email "
        "and return only a single HTTPS confirmation/reset link. Search is limited to the verified sender "
        "domain and a verification-related subject/body. Never return arbitrary links."
    )
    def find_email_verification_link(
        sender_domain: str,
        subject_hint: str = "",
    ) -> str:
        domain = (sender_domain or "").lower().strip().lstrip("@")
        if not re.fullmatch(r"[a-z0-9.-]+\\.[a-z]{2,}", domain):
            return "Domínio do remetente inválido."

        connector = GmailConnector()
        sender_domains = _sender_domain_candidates(domain)

        messages = []
        for sender_domain in sender_domains:
            try:
                messages.extend(
                    connector.list_message_ids(
                        query=f"newer_than:1d from:{sender_domain}",
                        max_results=20,
                    )
                )
            except Exception:
                continue
        if not messages:
            return f"Nenhum e-mail recente encontrado para {domain}."

        candidates = []
        seen_messages = set()
        for item in messages:
            message_id = item.get("id")
            if not message_id or message_id in seen_messages:
                continue
            seen_messages.add(message_id)
            try:
                message = connector.get_message_content(message_id)
            except Exception:
                continue

            sender_address = parseaddr(message.get("sender", ""))[1]
            sender_host = sender_address.rsplit("@", 1)[-1].lower() if "@" in sender_address else ""
            if not any(
                sender_host == candidate_domain
                or sender_host.endswith("." + candidate_domain)
                or candidate_domain.endswith("." + sender_host)
                for candidate_domain in sender_domains
            ):
                continue

            subject = str(message.get("subject") or "")
            body = str(message.get("body") or "")
            context = (subject + " " + body).casefold()
            if subject_hint and subject_hint.casefold() not in context:
                continue
            if not re.search(r"verif|confirm|activate|ativ|cadastro|account|conta|valid|reset|recover|redefin|recuper|password|senha", context):
                continue

            message_links = []
            for link in message.get("links", []):
                url = str(link.get("url") or "").strip()
                if not url.startswith("https://"):
                    continue
                link_host = (urlsplit(url).hostname or "").lower()
                if not (
                    any(
                        link_host == sender_domain
                        or link_host.endswith("." + sender_domain)
                        or sender_domain.endswith("." + link_host)
                        for sender_domain in sender_domains
                    )
                    or link_host == domain
                    or link_host.endswith("." + domain)
                    or domain.endswith("." + link_host)
                ):
                    continue
                message_links.append(link)
            explicit_links = [
                link for link in message_links
                if re.search(
                    r"verif|confirm|activate|ativ|valid|account|conta|reset|recover|password|senha|redefin|recuper",
                    (str(link.get("text") or "") + " " + str(link.get("url") or "")).casefold(),
                )
            ]
            # If the message itself is clearly a verification email and has exactly
            # one HTTPS link, that single link is the only safe candidate even when
            # its tracking URL has no readable confirmation words.
            selected_links = explicit_links or (message_links if len(message_links) == 1 else [])
            for link in selected_links:
                url = str(link.get("url") or "").strip()
                candidates.append((message.get("date", ""), sender_host, url))

        unique = list(dict.fromkeys(item[2] for item in candidates))
        if len(unique) == 1:
            return f"Link de verificação encontrado ({domain}): {unique[0]}"
        if len(unique) > 1:
            return f"Foram encontrados {len(unique)} links de verificação possíveis. Não vou escolher um link ambíguo."
        return f"Nenhum link de verificação recente e inequívoco encontrado para {domain}."

    return tools
