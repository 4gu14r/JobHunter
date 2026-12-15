"""Portais citados na documentação. Reconhecer não significa candidatura automática."""

from __future__ import annotations

from urllib.parse import urlsplit

# Domínios conhecidos para identificação e observabilidade.
# Reconhecer um portal não significa possuir um adaptador dedicado.
KNOWN_PORTALS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("linkedin", ("linkedin.com",)),
    ("empregare", ("empregare.com",)),
    ("senior", ("portaldetalentos.senior.com.br", "senior.com.br")),
    ("gupy", ("gupy.io",)),
    ("infojobs", ("infojobs.com.br", "infojobs.com")),
    ("catho", ("catho.com.br",)),
    ("vagas", ("vagas.com.br",)),
    ("indeed", ("indeed.com",)),
    ("solides", ("solides.com.br", "solides.com")),
    ("workday", ("myworkdayjobs.com", "workday.com")),
    ("greenhouse", ("greenhouse.io",)),
    ("lever", ("lever.co",)),
)

# Nenhum adaptador específico está ligado ao fluxo de candidatura ainda.
# As oportunidades são conduzidas pelo agente universal Browser Use.
DEDICATED_APPLY = frozenset()


def identify_portal(url: str) -> str:
    host = (urlsplit(url or "").hostname or "").lower().rstrip(".")
    if not host:
        return "unknown"
    for name, markers in KNOWN_PORTALS:
        if any(host == marker or host.endswith("." + marker) or host.endswith(marker) for marker in markers):
            return name
    return "unknown"


def has_dedicated_apply(portal: str) -> bool:
    return portal in DEDICATED_APPLY
