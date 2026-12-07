from __future__ import annotations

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

    return tools
