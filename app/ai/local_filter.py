from __future__ import annotations

import re


_FORWARD_PREFIX = re.compile(r"^(?:(?:enc|fw|fwd|re)\s*:\s*)+", re.IGNORECASE)
_JOB_TITLE_START = (
    r"(?:pessoa\s+)?(?:analista|developer|software\s+developer|"
    r"software\s+engineer|engineer|desenvolvedor(?:a)?|engenheiro(?:a)?|"
    r"programador(?:a)?|assistente|auxiliar|estagi[aá]rio|intern|"
    r"t[eé]cnico|product\s+manager|data\s+scientist|data\s+analyst|designer)"
)


def normalize_forwarded_subject(subject: str) -> str:
    """Remove prefixos de encaminhamento sem alterar o título original."""
    return _FORWARD_PREFIX.sub("", str(subject or "").strip()).strip()


def detect_specific_job_alert(subject: str, sender: str = "") -> dict[str, str] | None:
    """
    Detecta alertas com uma vaga/título individual identificável.
    Newsletter genérica sem cargo e empresa não é promovida a oportunidade.
    """
    value = normalize_forwarded_subject(subject)
    if not value:
        return None

    patterns = (
        re.compile(
            r"^you may be a fit for\s+(?P<company>.+?)['’]s\s+"
            r"(?P<position>.+?)\s+role\b",
            re.IGNORECASE,
        ),
        re.compile(
            r"^(?P<position>.+?)\s+(?:job\s+)?at\s+"
            r"(?P<company>.+?)(?:\s*[-–|]\s*(?:actively recruiting|"
            r"recruiting now|apply now).*)?$",
            re.IGNORECASE,
        ),
        re.compile(
            rf"^(?P<company>.+?)\s+(?P<position>{_JOB_TITLE_START}\b.+)$",
            re.IGNORECASE,
        ),
    )

    for pattern in patterns:
        match = pattern.match(value)
        if not match:
            continue
        company = re.sub(r"\s+", " ", match.group("company")).strip(" -–|")
        position = re.sub(r"\s+", " ", match.group("position")).strip(" -–|")
        if company and position:
            return {"company": company, "position": position}

    return None


def classify_professional_notification(subject: str, sender: str = "") -> str | None:
    """
    Identifica apenas notificações profissionais claras que o usuário pediu
    para limpar da Caixa de Entrada, sem tratá-las como vagas.
    """
    value = normalize_forwarded_subject(subject).casefold()
    if re.search(r"\byou have\s+\d+\s+new invitations?\b", value):
        return "Convite de conexão do LinkedIn"
    if any(phrase in value for phrase in (
        "invited you to connect",
        "invitation to connect",
        "convidou você para se conectar",
        "convidou voce para se conectar",
    )):
        return "Convite de conexão profissional"
    return None


def classify_email(subject: str, sender: str) -> str | None:
    """
    Retorna um motivo somente quando o assunto indica claramente uma mensagem
    não profissional. Alertas específicos de vaga e convites profissionais
    seguem para seus classificadores próprios.
    """
    subject_text = normalize_forwarded_subject(subject).lower()
    sender_text = sender.lower()

    if detect_specific_job_alert(subject, sender):
        return None
    if classify_professional_notification(subject, sender):
        return None

    # Alertas do LinkedIn não são descartados por um filtro superficial.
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
            r"\bpassagens?\s+a[eé]reas?\b",
            r"\bpromo[çc][ãa]o\b.*\b(passagens?|viagens?|voos?)\b",
            r"\bflight deals?\b",
            r"\btravel deals?\b",
        ],
    }

    for category, expressions in patterns.items():
        if any(re.search(pattern, subject_text) for pattern in expressions):
            return category

    return None
