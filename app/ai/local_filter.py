from __future__ import annotations

import re


def classify_email(subject: str, sender: str) -> str | None:
    """
    Retorna um motivo somente quando o assunto indica
    claramente uma mensagem que não é uma vaga.
    """

    subject_text = subject.lower()
    sender_text = sender.lower()

    # Alertas do LinkedIn são sempre preservados.
    if "linkedin" in sender_text or "linkedin" in subject_text:
        return None

    patterns = {
        "Segurança ou autenticação": [
            r"\bsecurity alert\b",
            r"\bpassword reset\b",
            r"\breset your password\b",
            r"\bverification code\b",
            r"\bone[- ]time password\b",
            r"\bnew sign[- ]in\b",
            r"\blogin attempt\b",
        ],
        "Compra ou transação": [
            r"\border confirmation\b",
            r"\bshipping confirmation\b",
            r"\bpayment receipt\b",
            r"\binvoice\b",
            r"\bnota fiscal\b",
            r"\bpedido confirmado\b",
            r"\bseu pedido foi enviado\b",
        ],
        "Marketing explícito": [
            r"\bpromotional offer\b",
            r"\bspecial offer\b",
            r"\bdiscount code\b",
            r"\bblack friday\b",
            r"\boferta exclusiva\b",
            r"\bcupom de desconto\b",
        ],
    }

    for category, expressions in patterns.items():
        if any(re.search(pattern, subject_text) for pattern in expressions):
            return category

    return None
