"""Universal ATS guidance and conservative routing for portal-specific edge cases.

The adapter does not submit forms itself. It gives the visual executor a stable
contract for preserving the original vacancy and handling generic ATS pages.
"""
from __future__ import annotations

from urllib.parse import urlsplit

from app.applications.platform_registry import identify_portal


def is_empregare_generic_landing(url: str) -> bool:
    """Return True for Empregare home/list/login routes, not vacancy detail pages."""
    try:
        parsed = urlsplit(url or "")
    except ValueError:
        return False
    if identify_portal(url) != "empregare":
        return False
    path = (parsed.path or "/").rstrip("/") or "/"
    return path in {
        "/",
        "/pt-br",
        "/pt-br/vagas",
        "/pt-br/entrar",
        "/pt-br/login",
    }


def is_empregare_vacancy_detail(url: str) -> bool:
    """A vacancy detail route must contain a path segment after /pt-br/vagas/."""
    try:
        parsed = urlsplit(url or "")
    except ValueError:
        return False
    if identify_portal(url) != "empregare":
        return False
    path = (parsed.path or "").rstrip("/")
    prefix = "/pt-br/vagas/"
    return path.startswith(prefix) and len(path[len(prefix):].split("/")) >= 1 and bool(
        path[len(prefix):].strip("/")
    )


class EmpregareAdapter:
    """Guardrails for Empregare's generic listing and authentication routes."""

    @staticmethod
    def guidance(original_url: str, vacancy: dict) -> str:
        company = str(vacancy.get("company") or "").strip()
        position = str(vacancy.get("position") or "").strip()
        location = str(vacancy.get("location") or "").strip()
        exact_terms = " ".join(part for part in (position, company, location) if part)

        if is_empregare_vacancy_detail(original_url):
            discovery_rule = (
                "O link original já aponta para uma rota de vaga do Empregare. "
                "Preserve e siga esse link; não volte para a lista geral."
            )
        elif is_empregare_generic_landing(original_url):
            if position and company:
                discovery_rule = (
                    "O link original caiu em uma página genérica do Empregare, não em uma vaga. "
                    f"Se for indispensável localizar a oportunidade, use somente a busca exata "
                    f"'{exact_terms}'. Não pesquise apenas a empresa, não abra resultados "
                    "parecidos e não escolha por ordem/recência. Confirme cargo e empresa e, "
                    "quando disponível, localidade. Se não houver um único resultado inequívoco, "
                    "pare com needs_intervention e preserve a URL original."
                )
            else:
                discovery_rule = (
                    "O link original caiu em uma página genérica do Empregare e faltam cargo "
                    "ou empresa para uma busca exata. Não pesquise vagas; pare com "
                    "needs_intervention e solicite o link direto da oportunidade."
                )
        else:
            discovery_rule = (
                "Se o redirecionamento chegar ao Empregare, não substitua o link da vaga "
                "por uma busca genérica nem por outra oportunidade."
            )

        return f"""
ADAPTADOR UNIVERSAL ATS:
- Trate o link original como identidade imutável desta oportunidade.
- Siga somente redirecionamentos e links pertencentes ao fluxo da mesma vaga.
- Identifique portal, empresa e cargo pela página real; domínio reconhecido não significa
  que exista adaptador dedicado.
- Use rótulos acessíveis, nomes visíveis e tipos dos campos; não dependa de IDs CSS
  presumidos nem de seletores memorizados de outra sessão.
- Faça uma interação por vez e observe a página novamente antes de decidir a próxima.
- Preencha apenas campos obrigatórios; preserve valores equivalentes já existentes,
  não reanexe currículo correto e não invente dados.
- Não marque aceite legal, privacidade ou consentimento; não envie duas vezes.
- Se a página deixar de corresponder à vaga, interrompa sem pesquisar outra.

REGRAS ESPECÍFICAS — EMPREGARE:
- Considere /pt-br/vagas, /pt-br/entrar, /pt-br/login e a página inicial como rotas
  genéricas/intermediárias, não como confirmação de que a vaga foi localizada.
- Primeiro localize e confirme a vaga; só depois prossiga para login/cadastro.
- {discovery_rule}
- No login, identifique o campo de e-mail pelo rótulo visível. Não tente manipular
  diretamente o seletor antigo #entUsuario. Se precisar corrigir um valor, selecione
  o conteúdo do campo visível e substitua-o uma única vez.
- Só acione 'Esqueci minha senha' quando a autenticação realmente indicar credencial
  inválida/indisponível. Depois do clique, confirme que a tela ou URL mudou para o
  fluxo de recuperação; se nada mudar, não repita o clique e reporte a pendência.
- Não considere clique em 'Entrar', 'Criar cadastro' ou 'Esqueci minha senha' como
  autenticação concluída. Exija evidência da tela seguinte.
""".strip()


def build_universal_ats_guidance(*, original_url: str, vacancy: dict) -> str:
    """Return the shared ATS contract plus Empregare-specific navigation guardrails."""
    portal = identify_portal(original_url)
    if portal == "empregare":
        return EmpregareAdapter.guidance(original_url, vacancy)

    generic = """
ADAPTADOR UNIVERSAL ATS:
- Preserve o link original e siga somente redirecionamentos ligados à mesma vaga.
- Identifique o portal real, a empresa e o cargo antes de preencher.
- Use rótulos visíveis e tipos de campo; não dependa de IDs CSS presumidos.
- Faça uma interação por vez e observe novamente a página antes de continuar.
- Preencha campos obrigatórios, preserve dados equivalentes e pule opcionais.
- Não reanexe currículo correto, não invente dados e não aceite declarações legais.
- Se a página perder a relação verificável com a vaga, pare; não faça busca genérica.
- Nunca envie duas vezes nem classifique um clique como confirmação.
""".strip()
    empregare = EmpregareAdapter.guidance("https://www.empregare.com", vacancy)
    return (
        generic
        + "\\n\\nSE O REDIRECIONAMENTO CHEGAR AO EMPREGARE, APLIQUE ESTAS REGRAS:\\n"
        + empregare
    )
