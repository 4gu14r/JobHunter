"""Escolhe o link original da vaga a partir do que o e-mail realmente contém."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

_URL = re.compile(r"https://[^\s<>\"']+", re.IGNORECASE)
_REJECT = re.compile(
    r"unsubscribe|descadastr|optout|privacy|privacidade|linkedin\.com/legal|"
    r"/feed/|tracking\.|click\.email|list-manage|mailchi|facebook\.com|instagram\.com|"
    r"twitter\.com|x\.com/|youtube\.com|wa\.me|whatsapp",
    re.IGNORECASE,
)
_PREFER = (
    "portaldetalentos.senior.com.br/vacancy",
    "/jobs/view/",
    "gupy.io",
    "infojobs.com",
    "catho.com",
    "vagas.com",
    "indeed.com",
    "solides.com",
    "myworkdayjobs.com",
    "greenhouse.io",
    "lever.co",
)


def _clean(url: str) -> str:
    return url.rstrip(".,);]>")


def urls_present(body: str, links: list[dict] | None) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for item in links or []:
        raw = _clean(str(item.get("url") or ""))
        if raw.startswith("https://") and raw not in seen:
            seen.add(raw)
            found.append(raw)
    for raw in _URL.findall(body or ""):
        url = _clean(raw)
        if url not in seen:
            seen.add(url)
            found.append(url)
    return found


def choose_application_url(
    suggested: str | None,
    links: list[dict] | None,
    body: str,
) -> str | None:
    """Usa a sugestão do Gemini só se ela aparecer no e-mail. Nunca inventa URL."""
    present = [url for url in urls_present(body, links) if not _REJECT.search(url)]
    if not present:
        return None

    suggested_clean = _clean(suggested.strip()) if isinstance(suggested, str) else ""
    if suggested_clean.startswith("https://") and suggested_clean in present:
        host = (urlsplit(suggested_clean).hostname or "").lower()
        if host and host != "localhost":
            return suggested_clean

    def rank(url: str) -> tuple[int, int]:
        lowered = url.lower()
        for index, marker in enumerate(_PREFER):
            if marker in lowered:
                return (0, index)
        return (1, len(url))

    return sorted(present, key=rank)[0]
