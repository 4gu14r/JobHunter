from __future__ import annotations

import re
from email.utils import parseaddr
from app.email.gmail import GmailConnector

from browser_use import Tools

from app.applications.data_preservation import (
    decide_field_action,
    decide_resume_action,
    format_month_for_control,
)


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

        labels = domain.split(".")
        candidates = [domain]

        for size in (2, 3):
            if len(labels) >= size:
                candidate = ".".join(labels[-size:])
                if candidate not in candidates:
                    candidates.append(candidate)

        connector = GmailConnector()
        inspected = set()

        patterns = [
            re.compile(
                r"(?:verification\s+code|security\s+code|one[- ]time\s+"
                r"(?:code|password)|login\s+code|passcode|"
                r"c[oó]digo(?:\s+de\s+(?:verifica[cç][aã]o|acesso|seguran[cç]a))?)"
                r"\D{0,35}([A-Z0-9]{4,8})",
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

                for pattern in patterns:
                    match = pattern.search(body)
                    if match:
                        return (
                            f"Código de verificação encontrado no Gmail "
                            f"({sender_host}): {match.group(1)}"
                        )

        return (
            "Nenhum código de verificação recente foi encontrado para "
            f"o domínio informado ({domain})."
        )

    return tools
