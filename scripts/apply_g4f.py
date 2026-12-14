"""Executor histórico de uma candidatura de teste, desativado para novas execuções.

Este arquivo preserva o histórico técnico do piloto antigo. Não é um adaptador
genérico nem faz parte do fluxo oficial de produção. Novas candidaturas devem
usar scripts/process_inbox.py --apply e o BrowserUseAgent universal.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv
from browser_use import Agent, Browser
from playwright.async_api import async_playwright

from app.applications.data_preservation import format_month_for_control
from app.applications.browser_tools import create_application_tools
from app.applications.portal_status import (
    REGISTERED_IN_PROGRESS,
    SUBMITTED_CONFIRMED,
    classify_report,
    classify_senior_history,
    should_skip_new_application,
)
from app.database.repository import canonicalize_application_url

PROFILE_DIR = ROOT / "data" / "browser-profile"
WORKSPACE = ROOT / "data" / "application_workspace" / "g4f"
PROFILE_FILE = ROOT / "data" / "profile" / "profile.json"
RESUME = ROOT / "data" / "resumes" / "Curriculo_Joao_Victor_Administrativo.pdf"
DB = ROOT / "data" / "jobhunter.sqlite3"

URL = (
    "https://g4f.portaldetalentos.senior.com.br/"
    "vacancy/73d73f62-91e4-45ad-8d2e-0851826d96ea"
)
CANONICAL_URL = canonicalize_application_url(URL)
COMPANY = "G4F"
POSITION = "Assistente Técnico Administrativo"
DEFAULT_G4F_CLT_FALLBACK = 3500
MAX_FILE_SIZE = 1024 * 1024


def load_configuration() -> tuple[dict, str]:
    load_dotenv(ROOT / ".env")

    with PROFILE_FILE.open(encoding="utf-8") as file:
        profile = json.load(file)

    rules = profile["application_rules"]
    if not rules.get("automatic_submission_authorized"):
        raise RuntimeError("Envio automático não está autorizado no perfil.")
    if rules.get("final_submission_requires_user_approval"):
        raise RuntimeError("O perfil ainda exige aprovação final.")
    if not rules.get("free_applications_only"):
        raise RuntimeError("A regra de candidaturas gratuitas não está ativa.")

    api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("Chave do Gemini não encontrada.")
    os.environ["GOOGLE_API_KEY"] = api_key
    # The Google SDK warns when both aliases are present. The limiter below
    # reads GOOGLE_API_KEY, so keep only the selected key in this process.
    os.environ.pop("GEMINI_API_KEY", None)

    return profile, os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite")


def prepare_workspace(profile: dict) -> Path:
    if not RESUME.is_file():
        raise FileNotFoundError(f"Currículo não encontrado: {RESUME}")
    if RESUME.stat().st_size > MAX_FILE_SIZE:
        raise ValueError("Currículo ultrapassa o limite de 1 MB do portal.")

    WORKSPACE.mkdir(parents=True, exist_ok=True)
    resume_copy = WORKSPACE / RESUME.name
    shutil.copy2(RESUME, resume_copy)

    candidate = {
        "candidate": profile["candidate"],
        "professional_summaries": profile["professional_summaries"],
        "education": profile["education"],
        "experience": profile["experience"],
        "skills": profile["skills"],
        "target_roles": profile["target_roles"],
    }
    (WORKSPACE / "candidate_profile.json").write_text(
        json.dumps(candidate, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return resume_copy


def ensure_browser_closed() -> None:
    result = subprocess.run(
        ["ps", "-eo", "args="], capture_output=True, text=True, check=False
    )
    marker = f"--user-data-dir={PROFILE_DIR}"
    active = [
        line for line in result.stdout.splitlines()
        if marker in line and ("chrome" in line.lower() or "chromium" in line.lower())
    ]
    if active:
        raise RuntimeError(
            "O Chromium do JobHunter ainda está aberto. Feche essa janela "
            "antes de iniciar o Browser Use, para evitar conflito no perfil."
        )


def save_result(status: str, report: str, salary_expectation: float | None = None) -> None:
    DB.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB, timeout=30) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS application_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                company TEXT NOT NULL,
                position TEXT NOT NULL,
                application_url TEXT NOT NULL,
                status TEXT NOT NULL,
                resume_path TEXT,
                salary_expectation REAL,
                report TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            INSERT INTO application_runs (
                company, position, application_url, status,
                resume_path, salary_expectation, report, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                COMPANY,
                POSITION,
                CANONICAL_URL,
                status,
                str(RESUME),
                salary_expectation,
                report,
                datetime.now(timezone.utc).isoformat(),
            ),
        )

    output = ROOT / "data" / "applications" / "g4f_last_result.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(
            {
                "company": COMPANY,
                "position": POSITION,
                "application_url": CANONICAL_URL,
                "status": status,
                "report": report,
                "created_at": datetime.now(timezone.utc).isoformat(),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def latest_run_status(application_url: str) -> str | None:
    if not DB.exists():
        return None
    canonical_url = canonicalize_application_url(application_url)
    with sqlite3.connect(DB, timeout=30) as connection:
        rows = connection.execute(
            """
            SELECT application_url, status FROM application_runs
            ORDER BY id DESC
            """,
        ).fetchall()
    for stored_url, status in rows:
        if canonicalize_application_url(stored_url) == canonical_url:
            return status
    return None


def classify_result(report: str) -> str:
    return classify_report(report)


def build_task(profile: dict, resume_path: Path, salary_clt_fallback: int) -> str:
    salary_rules = profile["salary_preferences"]["reference_monthly"]
    candidate = {
        "candidate": profile["candidate"],
        "education": profile["education"],
        "experience": profile["experience"],
        "skills": profile["skills"],
        "professional_summaries": profile["professional_summaries"],
    }
    candidate_json = json.dumps(candidate, ensure_ascii=False, separators=(",", ":"))

    # Keep the date-format helper imported and exercised against the profile's
    # month precision. It deliberately returns None for controls requiring a day.
    date_examples = []
    for experience in profile.get("experience", []):
        start = experience.get("start")
        end = experience.get("end")
        if start:
            date_examples.append(
                f"{start}: mês/ano permitido; input type=month -> "
                f"{format_month_for_control(start, 'month')}"
            )
        if end:
            date_examples.append(
                f"{end}: mês/ano permitido; input type=month -> "
                f"{format_month_for_control(end, 'month')}"
            )
    date_examples_text = "\n".join(date_examples)

    return f"""
Você está operando o Browser Use para concluir UMA candidatura real já autorizada.
Use somente os controles/ferramentas de navegador que aparecem no seu conjunto de
ferramentas. Não invente nomes de ferramentas nem variáveis Python como `browser`.
Para navegar, use a ação de navegação oferecida pelo Browser Use.

VAGA
Empresa: {COMPANY}
Cargo: {POSITION}
URL permitida: {URL}
Regime: CLT
Local: Brasília/DF

ARQUIVO DE CURRÍCULO ESCOLHIDO
{resume_path}
Nome correto: {resume_path.name}
Limite do portal: 1 MB

PERFIL VERDADEIRO (fonte exclusiva para respostas sobre o candidato)
{candidate_json}

POLÍTICA OBRIGATÓRIA DE PRESERVAÇÃO — PRIORIDADE MÁXIMA
1. Antes de modificar qualquer campo, leia o valor que já está no portal.
2. Se o valor existente estiver correto ou for semanticamente equivalente ao perfil,
   MANTENHA-O. Não reescreva, não apague, não selecione novamente e não reformate.
3. Exemplos de equivalência que devem ser mantidos:
   - Estado `DF` = `Distrito Federal`.
   - `Brasília` = `BRASILIA`.
   - Telefone com ou sem espaços, parênteses, hífen ou prefixo +55,
     desde que os dígitos nacionais sejam os mesmos.
   - E-mail com diferença apenas de maiúsculas/minúsculas.
   - Pretensão `3.500`, `3500` e `R$ 3.500,00` representam o mesmo valor.
4. Para cada campo que já tenha valor, use a ferramenta `compare_existing_field`
   antes de decidir. Siga seu resultado: KEEP = não tocar; FILL = preencher;
   CORRECT = corrigir somente após confirmar o campo.
5. Para o currículo, use `decide_resume_attachment` com o nome observado e o nome
   escolhido. Siga o resultado; VERIFY FIRST significa preservar e não excluir.
6. Não altere valores pré-salvos só porque o rótulo ou formato visual é diferente.
6. Nunca limpe um formulário para preenchê-lo de novo.
7. Compare cada experiência e formação com os registros existentes. Mantenha registros
   correspondentes; adicione somente registros realmente ausentes; não duplique nem apague.

CURRÍCULO — REGRA ESPECIAL
1. Confira os anexos atualmente visíveis no formulário.
2. Se `Curriculo_Joao_Victor_Administrativo.pdf` já estiver anexado, mantenha-o.
   Não clique em excluir, não carregue novamente e não substitua.
3. Se houver qualquer currículo anexado com nome diferente, não o remova automaticamente.
   Primeiro tente verificar se o portal permite confirmar o arquivo. Se não for possível
   provar que está incorreto, preserve o anexo e relate a incerteza.
4. Somente se o campo estiver vazio, anexe o arquivo correto indicado acima.
5. Só substitua um arquivo quando estiver claramente comprovado que é outro currículo.
6. Após qualquer upload necessário, confirme o nome e o tamanho exibidos.

NORMALIZAÇÃO DE DADOS
- O perfil registra o estado como `DF`. `Distrito Federal` é exatamente equivalente.
- Preserve o endereço, bairro, cidade, telefone e e-mail quando já estiverem corretos.
- Não altere dados salvos em etapas anteriores.

PRETENSÃO SALARIAL
- Examine o anúncio e procure remuneração ou faixa salarial expressamente divulgada.
- Se houver valor único mensal, use-o; se houver faixa, selecione valor adequado dentro dela.
- Se não houver salário divulgado, use R$ {salary_clt_fallback} mensais para esta vaga CLT.
- A referência geral CLT júnior do perfil é R$ {salary_rules['junior_clt']}.
- Nunca reduza por desemprego.
- Se o campo já contiver o valor correto, mantenha-o.
- Informe no relatório: SALÁRIO DIVULGADO NA VAGA: [valor ou não divulgado]
  e VALOR PREENCHIDO: R$ [valor].

EXPERIÊNCIAS E DATAS
- Use somente empresa, cargo, período e atividades presentes no perfil ou no currículo.
- Não invente atividades para experiências cujo campo `activities` esteja vazio.
- Preserve experiências já preenchidas corretamente; não remova linhas existentes.
- As datas de origem do perfil têm precisão de MÊS/ANO, no formato YYYY-MM.
- Exemplos de conversão segura:
{date_examples_text}
- Para cada data, use a ferramenta `format_experience_date` passando o período do
  perfil, o tipo real do input e o placeholder. Siga a saída; STOP significa interromper
  sem inventar dia. Para input type=month, use YYYY-MM; para texto MM/AAAA, use MM/AAAA.
- Se um campo exigir dia/mês/ano completo e a única fonte disponível informar mês/ano,
  NÃO invente o dia. Não tente datas aleatórias nem repita submissões inválidas.
  Pare e relate exatamente qual experiência e qual campo precisam do dia.
- Após preencher uma data, confira o valor e a mensagem de validação antes de prosseguir.

PERGUNTAS PESSOAIS
- Não preencha campos de orientação sexual.
- Se uma informação pessoal não estiver disponível para uso e for obrigatória,
  interrompa e sinalize a necessidade de intervenção humana.
- Não infira deficiência, raça/cor, religião, estado civil, condição de veterano ou
  qualquer outra característica pessoal não fornecida.
- Se uma informação pessoal desconhecida for opcional, deixe sem seleção.
- Se for obrigatória para continuar, pare e solicite somente essa informação.
- Não marque declarações de consentimento para marketing/newsletter.
- Aceite apenas consentimento estritamente necessário ao processo seletivo.

ESTADO INICIAL DO NAVEGADOR
O executor pode ter retomado um rascunho existente ou iniciado uma nova candidatura.
Trabalhe na candidatura G4F que já estiver aberta, sem iniciar outra inscrição.
Se a tela estiver na etapa 3/3 com o termo legal, não volte às etapas anteriores:
o executor Python verificará a declaração autorizada e conduzirá a finalização.
NÃO navegue para /login, não feche abas e não clique novamente em Candidatar-se.

PROGRESSÃO OBRIGATÓRIA
1. Leia a etapa atual e os campos visíveis.
2. Verifique somente os campos obrigatórios da etapa atual.
3. Preserve os valores já corretos ou equivalentes. Não reescreva dados sem necessidade.
4. Preencha somente campos obrigatórios vazios ou comprovadamente incorretos.
5. Clique em Avançar uma vez quando os obrigatórios estiverem válidos.
6. Se não avançar, leia a mensagem de validação e corrija somente o obrigatório que
   efetivamente bloqueou a etapa. Não preencha opcionais para tentar destravar.
7. Confirme a mudança de etapa antes de prosseguir. Não repita cliques já confirmados.
8. Se uma informação obrigatória não existir no perfil/currículo, pare e informe qual.
9. Se aparecer CAPTCHA, cobrança ou autenticação humana, pare.
10. Na etapa final, não marque caixas nem clique em Concluir com o Browser Use. O executor Python trata exclusivamente a declaração legal específica da G4F que foi autorizada pelo candidato e verifica o registro final.

REGRAS PARA JAVASCRIPT
- Use preferencialmente as ações nativas do Browser Use.
- Não use coordenadas aproximadas para clicar em botões.
- Quando usar js(), envolva a expressão em uma IIFE para evitar declarações globais
  repetidas no REPL persistente.
- Não feche abas, não navegue para /login e não tente testar Favoritar.
- Não repita uma ação quando já houver evidência de que ela foi executada.

ENVIO E AUTORIZAÇÃO
O candidato autorizou o envio automático desta candidatura G4F e autorizou
expressamente a marcação da declaração específica: "Li e estou ciente com o
termo de uso e privacidade." O executor Python pode marcar somente essa caixa
neste portal. Não marque consentimentos de marketing, newsletter ou declarações
legais diferentes. Conclua uma única vez e confirme no histórico do Senior.

RELATÓRIO FINAL — DISTINGA OBSERVADO DE TENTADO
- Currículo já estava correto? Foi preservado ou precisou ser anexado/substituído?
- Campos pré-salvos mantidos e correções realmente necessárias.
- Salário divulgado e valor preenchido.
- Etapas concluídas e etapa atual.
- Datas: valores validados ou erro literal apresentado pelo portal.
- Perguntas obrigatórias sem informação confiável.
- Candidatura enviada? Qual texto/elemento visível prova o recebimento?
- CAPTCHA, pagamento ou autenticação exigindo intervenção?
Nunca declare envio confirmado sem evidência explícita do portal.
""".strip()


def is_final_consent_page(body: str) -> bool:
    """Identifica a etapa final 3/3 com a declaração legal da G4F."""
    return bool(
        re.search(r"^\s*3\s*/\s*3\s*$", body, re.I | re.M)
        and re.search(r"termo de uso e privacidade", body, re.I)
    )


def _is_success_message(body: str) -> bool:
    return bool(re.search(
        r"candidatura enviada com sucesso|inscri[cç][aã]o realizada com sucesso|"
        r"candidatura conclu[ií]da com sucesso|application submitted successfully|"
        r"inscri[cç][aã]o confirmada|sua candidatura foi recebida|"
        r"candidatura foi enviada|inscri[cç][aã]o enviada|"
        r"obrigad[oa].{0,120}(candidatura|inscri[cç][aã]o)",
        body,
        re.I | re.S,
    ))


async def _visible_exact_text(page, text: str):
    """Find exactly one visible clickable control by its rendered text."""
    wanted = " ".join(text.split()).casefold()
    selectors = (
        "button, [role='button']",
        "a, [tabindex], [onclick], [mat-button], [mat-raised-button]",
    )
    for selector in selectors:
        controls = page.locator(selector)
        matches = []
        for index in range(await controls.count()):
            item = controls.nth(index)
            try:
                if not await item.is_visible() or not await item.is_enabled():
                    continue
                label = " ".join((await item.inner_text()).split())
                if not label:
                    label = " ".join(((await item.get_attribute("aria-label")) or "").split())
                if label.casefold() == wanted:
                    matches.append(item)
            except Exception:
                continue
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1 and selector == selectors[0]:
            # Prefer a single native button if a wrapper and child both matched.
            native = []
            for item in matches:
                try:
                    tag = await item.evaluate("el => el.tagName.toLowerCase()")
                    if tag == "button":
                        native.append(item)
                except Exception:
                    pass
            if len(native) == 1:
                return native[0]
            return None
    # Final fallback: click the exact visible text node, allowing the event to bubble.
    text_locator = page.get_by_text(text, exact=True)
    visible = []
    for index in range(await text_locator.count()):
        item = text_locator.nth(index)
        try:
            if await item.is_visible():
                visible.append(item)
        except Exception:
            continue
    return visible[0] if len(visible) == 1 else None


async def _find_senior_page(context):
    """Prefer the open application modal/draft page over a plain vacancy tab."""
    senior_pages = []
    for candidate in context.pages:
        try:
            if "g4f.portaldetalentos.senior.com.br" not in candidate.url:
                continue
            body = await candidate.locator("body").inner_text(timeout=4000)
            if is_final_consent_page(body):
                return candidate, body
            stage = re.search(r"\bParte\s+([1-7])/7\b", body, re.I)
            senior_pages.append((int(stage.group(1)) if stage else 0, candidate, body))
        except Exception:
            continue
    if senior_pages:
        senior_pages.sort(key=lambda entry: entry[0], reverse=True)
        _, page, body = senior_pages[0]
        return page, body
    return None, ""


async def _click_text_once(page, label: str) -> bool:
    control = await _visible_exact_text(page, label)
    if control is None:
        return False
    await control.click(timeout=8000)
    await page.wait_for_timeout(1200)
    return True


async def open_application_form(browser: Browser) -> tuple[str, str]:
    """Resume the existing G4F draft first; start a new application only if none exists."""
    print("=== ABRINDO / RETOMANDO CANDIDATURA SENIOR ===")
    await browser.start()

    local_browser = getattr(browser, "_local", None)
    websocket_url = getattr(local_browser, "ws", None)
    if websocket_url:
        endpoint = urlsplit(websocket_url)
        if endpoint.scheme not in ("ws", "wss") or not endpoint.netloc:
            raise RuntimeError("Browser Use retornou um endereço WebSocket inválido.")
        scheme = "https" if endpoint.scheme == "wss" else "http"
        cdp_url = f"{scheme}://{endpoint.netloc}"
    else:
        cdp_url = getattr(browser, "cdp_url", None)
    if not cdp_url:
        raise RuntimeError("Não foi possível obter o endpoint CDP do Chromium.")

    base_url = URL.split("/vacancy/")[0]
    careers_url = f"{base_url}/careers"

    async with async_playwright() as playwright:
        connected = await playwright.chromium.connect_over_cdp(cdp_url)
        if not connected.contexts:
            raise RuntimeError("Chromium do Browser Use não possui contexto ativo.")
        context = connected.contexts[0]

        page, body = await _find_senior_page(context)
        if page is None:
            page = context.pages[-1] if context.pages else await context.new_page()

        # If a wizard or the legal final step is already open, preserve it.
        if is_final_consent_page(body):
            print("Rascunho/formulário já está na etapa final 3/3.")
            return page.url, body
        stage = re.search(r"\bParte\s+([1-7])/7\b", body, re.I)
        if stage:
            print(f"Formulário já aberto na etapa {stage.group(1)}/7; estado preservado.")
            return page.url, body

        # Go to the candidate dashboard to check for the existing G4F draft.
        if "/careers" not in page.url:
            await page.goto(careers_url, wait_until="domcontentloaded", timeout=45000)
            await page.wait_for_timeout(1500)
        body = await page.locator("body").inner_text(timeout=10000)

        if "Rascunhos" not in body and "Candidaturas" not in body:
            raise RuntimeError(
                "O portal Senior não apresentou a área de candidaturas. "
                "Verifique se a sessão está autenticada. Trecho: " + body[-1200:]
            )

        # Select the drafts tab when it is not already selected.
        if "Suas candidaturas em rascunho" not in body:
            clicked = await _click_text_once(page, "Rascunhos")
            if clicked:
                body = await page.locator("body").inner_text(timeout=10000)

        draft_exists = (
            "ASSISTENTE TECNICO ADMINIST" in body.upper()
            and ("Em andamento" in body or "Iniciou em" in body)
        )

        if draft_exists:
            print("Rascunho G4F existente encontrado. Não será criada outra candidatura.")
            if is_final_consent_page(body):
                return page.url, body
            if not await _click_text_once(page, "Continuar candidatura"):
                # It may already have opened as a dialog after a prior click.
                body = await page.locator("body").inner_text(timeout=10000)
                if is_final_consent_page(body):
                    return page.url, body
                raise RuntimeError(
                    "Rascunho encontrado, mas o controle Continuar candidatura não foi identificado. "
                    "Não iniciei outra candidatura."
                )

            await page.wait_for_timeout(1800)
            for candidate in context.pages:
                try:
                    candidate_body = await candidate.locator("body").inner_text(timeout=4000)
                except Exception:
                    continue
                candidate_stage = re.search(r"\bParte\s+([1-7])/7\b", candidate_body, re.I)
                if is_final_consent_page(candidate_body):
                    print("Rascunho retomado diretamente na etapa final 3/3.")
                    return candidate.url, candidate_body
                if candidate_stage:
                    print(f"Rascunho retomado na etapa {candidate_stage.group(1)}/7.")
                    return candidate.url, candidate_body
            raise RuntimeError(
                "Cliquei em Continuar candidatura, mas não confirmei a abertura do formulário. "
                "Nenhuma nova inscrição foi iniciada."
            )

        # Do not duplicate a G4F application already submitted today.
        if "Suas candidaturas em rascunho" in body or "Suas candidaturas" not in body:
            if await _click_text_once(page, "Candidatou-se"):
                body = await page.locator("body").inner_text(timeout=10000)
        today = datetime.now().astimezone().strftime("%d/%m/%Y")
        lines = body.splitlines()
        for index, line in enumerate(lines):
            if "ASSISTENTE TECNICO ADMINIST" in line.upper():
                block = "\n".join(lines[index:index + 6])
                if today in block and "Concluída" in block:
                    raise RuntimeError(
                        f"A candidatura G4F já consta como concluída em {today}. "
                        "Interrompi para evitar duplicidade."
                    )

        # No draft or same-day submission: start the pilot vacancy once.
        await page.goto(URL, wait_until="domcontentloaded", timeout=45000)
        await page.wait_for_timeout(1200)
        body = await page.locator("body").inner_text(timeout=10000)
        if is_final_consent_page(body):
            return page.url, body
        stage = re.search(r"\bParte\s+([1-7])/7\b", body, re.I)
        if stage:
            return page.url, body
        if _is_success_message(body):
            raise RuntimeError("O portal já apresenta confirmação de envio; não vou repetir a candidatura.")

        print("Vaga carregada. Localizando Candidatar-se...")
        click_result = await page.evaluate(r"""() => {
            const normalize = value => String(value || '')
                .normalize('NFD').replace(/[\u0300-\u036f]/g, '')
                .replace(/\s+/g, ' ').trim().toLowerCase();
            const visible = el => {
                const style = getComputedStyle(el);
                const rect = el.getBoundingClientRect();
                return style.display !== 'none' && style.visibility !== 'hidden'
                    && Number(style.opacity) !== 0 && rect.width > 0 && rect.height > 0;
            };
            const candidates = [...document.querySelectorAll('button, [role="button"], a')]
                .filter(el => {
                    const text = normalize(el.innerText || el.textContent);
                    const aria = normalize(el.getAttribute('aria-label'));
                    return (text === 'candidatar-se' || aria.startsWith('candidatar-se'))
                        && !el.disabled && el.getAttribute('aria-disabled') !== 'true'
                        && visible(el);
                });
            const native = candidates.filter(el => el.tagName === 'BUTTON');
            const pool = native.length ? native : candidates;
            if (pool.length !== 1) return {clicked:false, count:pool.length};
            pool[0].click();
            return {clicked:true, tag:pool[0].tagName};
        }""")
        if not click_result.get("clicked"):
            raise RuntimeError(
                f"Não identifiquei um único botão Candidatar-se: {click_result}. "
                "Nenhuma candidatura foi iniciada."
            )
        print("Candidatar-se acionado:", click_result)
        await page.wait_for_timeout(1800)

        for candidate in context.pages:
            try:
                candidate_body = await candidate.locator("body").inner_text(timeout=4000)
            except Exception:
                continue
            candidate_stage = re.search(r"\bParte\s+([1-7])/7\b", candidate_body, re.I)
            if is_final_consent_page(candidate_body):
                print("Portal abriu diretamente a etapa final 3/3.")
                return candidate.url, candidate_body
            if candidate_stage:
                print(f"Formulário novo aberto na etapa {candidate_stage.group(1)}/7.")
                return candidate.url, candidate_body
        body = await page.locator("body").inner_text(timeout=10000)
        raise RuntimeError(
            "O clique em Candidatar-se não produziu uma etapa reconhecível. "
            "Não chamarei o Gemini sem confirmar o formulário. Trecho: " + body[-1500:]
        )


async def human_consent_handoff(browser: Browser, report: str) -> str:
    """Finalize a declaração G4F autorizada e confirme a inscrição no histórico."""
    print("\n=== FINALIZAÇÃO AUTOMÁTICA DO RASCUNHO G4F ===")

    local = getattr(browser, "_local", None)
    ws = getattr(local, "ws", None)
    if ws:
        parsed = urlsplit(ws)
        endpoint = f"{'https' if parsed.scheme == 'wss' else 'http'}://{parsed.netloc}"
    else:
        endpoint = getattr(browser, "cdp_url", None)
    if not endpoint:
        return report + "\nNão foi possível recuperar a sessão CDP."

    async with async_playwright() as p:
        connected = await p.chromium.connect_over_cdp(endpoint)
        if not connected.contexts:
            return report + "\nNenhum contexto Chromium ativo."
        context = connected.contexts[0]
        page, body = await _find_senior_page(context)
        if page is None or not is_final_consent_page(body):
            return report + "\nA etapa final 3/3 com termo legal não está aberta."

        # This is the one exact G4F declaration the user authorized in this chat.
        checkbox = page.locator('input[type="checkbox"]')
        matching = []
        for index in range(await checkbox.count()):
            item = checkbox.nth(index)
            try:
                label = await item.evaluate(r"""el => {
                    const host = el.closest('mat-checkbox, label, [role="checkbox"]') || el;
                    return (el.labels?.[0]?.innerText || host.innerText ||
                        host.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim();
                }""")
                if re.fullmatch(
                    r"Li e estou ciente com o termo de uso e privacidade\.?",
                    label,
                    re.I,
                ):
                    matching.append(item)
            except Exception:
                continue

        if len(matching) != 1:
            return report + f"\nEsperava uma caixa legal G4F única; encontrei {len(matching)}."

        legal_checkbox = matching[0]
        if not await legal_checkbox.is_checked():
            await legal_checkbox.check(force=True, timeout=8000)
        if not await legal_checkbox.is_checked():
            return report + "\nO portal não confirmou a marcação do aceite G4F."
        print("Declaração legal G4F marcada e verificada.")

        # Click Concluir once. Use rendered text, not ARIA-role inference only.
        conclude = await _visible_exact_text(page, "Concluir")
        if conclude is None:
            return report + "\nNão localizei um único controle visível Concluir."
        if not await conclude.is_enabled():
            return report + "\nO controle Concluir está desabilitado."
        print("Acionando Concluir uma única vez...")
        await conclude.click(timeout=8000)
        await page.wait_for_timeout(2200)
        body = await page.locator("body").inner_text(timeout=10000)

        # Senior asks whether to save candidate data for future applications.
        # The optional saving is declined; it is not needed to submit this application.
        if "Deseja salvar seus dados?" in body:
            print("Janela opcional de salvamento detectada; escolhendo Não salvar.")
            no_save = await _visible_exact_text(page, "Não salvar")
            if no_save is None:
                return report + "\nO portal abriu 'Deseja salvar seus dados?', mas não localizei Não salvar."
            await no_save.click(timeout=8000)
            await page.wait_for_timeout(2500)
            body = await page.locator("body").inner_text(timeout=10000)

        if _is_success_message(body):
            return report + "\nCANDIDATURA ENVIADA COM SUCESSO — confirmação visível no portal:\n" + body[-2500:]

        # Confirm from the candidate's submitted-applications history.
        base_url = URL.split("/vacancy/")[0]
        await page.goto(f"{base_url}/careers", wait_until="domcontentloaded", timeout=45000)
        await page.wait_for_timeout(1500)
        body = await page.locator("body").inner_text(timeout=10000)
        if await page.get_by_text("Candidatou-se", exact=True).count() == 1:
            await page.get_by_text("Candidatou-se", exact=True).click()
            await page.wait_for_timeout(1500)
            body = await page.locator("body").inner_text(timeout=10000)

        today = datetime.now().astimezone().strftime("%d/%m/%Y")
        history_status = classify_senior_history(body, today=today)
        if history_status == REGISTERED_IN_PROGRESS:
            return report + (
                f"\nCANDIDATURA REGISTRADA NO HISTÓRICO DO SENIOR — "
                f"Assistente Técnico Administrativo / G4F em {today}. "
                f"Situação no portal: Em andamento.\n"
                + body[-1800:]
            )
        if history_status == SUBMITTED_CONFIRMED:
            return report + (
                f"\nCANDIDATURA REGISTRADA NO HISTÓRICO DO SENIOR — "
                f"Assistente Técnico Administrativo / G4F em {today}. "
                f"Situação no portal: Concluída.\n"
                + body[-1800:]
            )

        # If no submitted record exists, see whether the portal still retains a draft.
        if await page.get_by_text("Rascunhos", exact=True).count() == 1:
            await page.get_by_text("Rascunhos", exact=True).click()
            await page.wait_for_timeout(1200)
            draft_body = await page.locator("body").inner_text(timeout=10000)
            if "ASSISTENTE TECNICO ADMINIST" in draft_body.upper() and "Em andamento" in draft_body:
                return report + "\nO portal ainda mantém a candidatura G4F como rascunho Em andamento.\n" + draft_body[-1800:]

        return report + "\nEnvio acionado uma vez, mas o Senior não apresentou confirmação no histórico. Não repetirei o envio.\n" + body[-2500:]


async def main() -> int:
    prior = latest_run_status(CANONICAL_URL)
    if should_skip_new_application(prior):
        print(
            f"Candidatura G4F já registrada (status={prior}). "
            "Nenhuma nova candidatura será aberta."
        )
        return 0

    profile, model_name = load_configuration()
    resume_path = prepare_workspace(profile)
    ensure_browser_closed()

    salary_fallback = int(
        profile.get("salary_preferences", {})
        .get("vacancy_specific_fallbacks", {})
        .get("g4f_clt", DEFAULT_G4F_CLT_FALLBACK)
    )
    task = build_task(profile, resume_path, salary_fallback)

    browser = Browser('chromium', user_data_dir=str(PROFILE_DIR), headless=False, block_ip_addresses=True, allowed_domains=['g4f.portaldetalentos.senior.com.br'], keep_alive=True)

    # Deterministic preflight uses the same Browser Use-managed Chromium/CDP session.
    # If the form does not open, stop here without consuming Gemini calls.
    page_url, page_text = await open_application_form(browser)
    stage_match = re.search(r"\bParte\s+([1-7])/7\b", page_text, re.IGNORECASE)
    final_consent = is_final_consent_page(page_text)

    print(f"Página entregue ao fluxo de candidatura: {page_url}")

    if stage_match:
        print(f"Etapa confirmada antes do Gemini: {stage_match.group(1)}/7")
    elif final_consent:
        print("Etapa final confirmada: 3/3 — finalização G4F autorizada integrada ao executor.")
    else:
        raise RuntimeError(
            "O formulário foi aberto, mas a etapa não foi reconhecida. "
            "Execução interrompida por segurança."
        )

    if final_consent:
        print("Gemini não será chamado: o formulário já está na etapa final.")
        report = await human_consent_handoff(
            browser,
            "Formulário Senior já estava na etapa final 3/3. "
            "Aguardando leitura e aceite pessoal dos termos."
        )
    else:
        agent = Agent(
            task=task,
            llm=create_rate_limited_google_model(model_name),
            browser=browser,
            tools=create_application_tools(),
            workspace=str(WORKSPACE),
            judge=False,
            reasoning="low",
        )

        max_steps = int(os.getenv("JOBHUNTER_APPLY_MAX_STEPS", "35"))
        timeout = int(os.getenv("JOBHUNTER_APPLY_TIMEOUT", "600"))

        print(f"Agente: Browser Use + {model_name}")
        print(f"Vaga: {COMPANY} — {POSITION}")
        print(f"Currículo selecionado: {resume_path.name}")
        print("Política de preservação: ATIVA")
        print("Pré-abertura determinística: CONFIRMADA")
        print("Finalização específica G4F: integrada ao executor")
        print(f"Limite desta execução: {max_steps} passos / {timeout}s")
        print("Iniciando preenchimento com Gemini...")

        result = await agent.run(max_steps=max_steps, timeout=timeout)
        report = str(result.final_result() or "O agente não retornou relatório.")
        report = await human_consent_handoff(browser, report)

    status = classify_result(report)

    salary_match = re.search(
        r"VALOR PREENCHIDO:\s*R\$\s*([\d.,]+)", report, re.IGNORECASE
    )
    filled_salary = None
    if salary_match:
        raw = salary_match.group(1).replace(".", "").replace(",", ".")
        try:
            filled_salary = float(raw)
        except ValueError:
            pass

    save_result(status, report, filled_salary)
    print("\n========== RESULTADO DA CANDIDATURA ==========")
    print(f"STATUS: {status}")
    print(report)
    print("==============================================")
    return 0


if __name__ == "__main__":
    raise SystemExit(
        "Executor histórico desativado. "
        "Use scripts/process_inbox.py --apply para o fluxo genérico."
    )
