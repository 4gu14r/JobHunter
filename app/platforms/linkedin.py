"""Leitura do anúncio do LinkedIn e do link de candidatura externa.

Não faz login e não envia candidatura. Só interpreta URL e HTML já obtidos.
"""

from __future__ import annotations

import re
from urllib.parse import urljoin

from app.applications.portal_status import identify_portal

_JOB_ID = re.compile(r"/jobs/view/(\d+)")
_HREF = re.compile(r"""href=["']([^"'#]+)["']""", re.IGNORECASE)
_EXTERNAL_LABEL = re.compile(
    r"candidatura externa|apply on company website|inscreva-se no site da empresa",
    re.IGNORECASE,
)


def linkedin_job_id(url: str) -> str | None:
    match = _JOB_ID.search(url or "")
    return match.group(1) if match else None


def extract_external_apply_url(html: str, page_url: str) -> str | None:
    """Primeiro link absoluto que não é do próprio LinkedIn, perto de um rótulo externo.

    Se não houver rótulo, devolve o primeiro href de portal conhecido (Senior etc.).
    """
    if not html:
        return None
    hrefs = [urljoin(page_url, raw) for raw in _HREF.findall(html)]
    external = [href for href in hrefs if identify_portal(href) not in {"linkedin", "unknown"}]
    if not external:
        external = [
            href
            for href in hrefs
            if "linkedin.com" not in href.lower() and href.startswith("http")
        ]
    if not external:
        return None
    if _EXTERNAL_LABEL.search(html):
        return external[0]
    known = [href for href in external if identify_portal(href) == "senior"]
    return known[0] if known else None
