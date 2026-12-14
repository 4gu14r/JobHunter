# JobHunter — agente inteligente de candidaturas

O JobHunter recebe alertas de emprego pelo Gmail, analisa as oportunidades com Gemini,
abre o link original e utiliza um agente de navegação baseado em Browser Use para
compreender páginas, acompanhar redirecionamentos e conduzir o processo de candidatura.
Playwright fornece o navegador; a IA decide as ações observando a página a cada etapa.

O link original pode levar diretamente ao LinkedIn, ao site da empresa ou a qualquer
plataforma de recrutamento. LinkedIn não é uma etapa obrigatória.

## Estado atual do código

Já existem:
- integração Gmail e análise de vagas com Gemini;
- filas separadas de e-mails e candidaturas em SQLite;
- proteção contra processamento concorrente e reenvio de URLs com estados bloqueadores;
- agente genérico Browser Use com Gemini, perfil profissional, seleção de currículo e ferramentas de preservação de dados;
- navegação Playwright de inspeção e identificação de domínios conhecidos;
- regras de intervenção para CAPTCHA, autenticação e consentimentos legais.

A execução genérica do agente é conectada à fila pelo comando `--apply`.
Isso ainda não significa que todos os portais foram validados com sessões autenticadas.
Reconhecimento de domínio não equivale a um adaptador dedicado, e cada novo portal
precisa de testes reais ou fixtures representativas.

## Requisitos

- Ubuntu / WSL2 ou Linux;
- Python 3.12+;
- dependências de `requirements.txt` instaladas em um ambiente virtual;
- credenciais locais do Gmail OAuth;
- `.env` com `GOOGLE_API_KEY` ou `GEMINI_API_KEY` e, opcionalmente, `GEMINI_MODEL`;
- perfil profissional local em `data/profile/profile.json`;
- currículos em `data/resumes/`;
- sessão de navegador autenticada em `data/browser-profile/` quando o portal exigir login.

Credenciais, perfil pessoal, currículos, banco de dados e sessão do navegador não devem
ser commitados. Preserve os arquivos locais existentes.

## Executar análise sem candidatar

```bash
source .venv/bin/activate
python scripts/process_inbox.py --max-results 100
```

## Executar candidaturas automaticamente

```bash
source .venv/bin/activate
python scripts/process_inbox.py --apply --max-results 100 --application-limit 1
```

O uso de `--apply` é a opção explícita para permitir que o agente navegue e envie
candidaturas elegíveis da fila, uma por vez, sem exigir uma confirmação manual
adicional para cada e-mail. CAPTCHA, autenticação, informação pessoal obrigatória
desconhecida e consentimentos legais continuam interrompendo somente a candidatura
que exige intervenção.

Para monitoramento contínuo:

```bash
python scripts/process_inbox.py --watch --apply --max-results 100 --application-limit 1 --interval 300
```

Interromper o processo durante uma candidatura não provoca reenvio automático:
a execução interrompida passa para `needs_review` para verificação no portal.

Antes da primeira execução, crie seu arquivo local de ambiente:

```bash
cp .env.example .env
chmod 600 .env
```

Preencha as chaves Gemini apenas no arquivo `.env`, configure os arquivos OAuth
Gmail em `secrets/` e mantenha `JOBHUNTER_ALLOW_GEMINI=false` até terminar as
verificações. Depois de conferir o perfil e as credenciais localmente, altere
`JOBHUNTER_ALLOW_GEMINI=true` para permitir a análise com Gemini. Nenhum desses
arquivos deve ser enviado ao GitHub.

## Preparar o ambiente local sem expor credenciais

Após instalar as dependências e o Chromium:

```bash
python scripts/doctor.py
```

O diagnóstico é somente leitura: confirma presença e estrutura dos requisitos,
mas não mostra chaves, dados do perfil, cookies ou registros do banco. Ele não
faz login no Gmail nem valida a sessão do portal.

Para criar a sessão persistente do navegador, execute no WSL com ambiente gráfico
disponível:

```bash
python scripts/setup_browser_session.py
```

Faça login manualmente no LinkedIn e nos portais desejados. Conclua OTP/CAPTCHA
por conta própria. O perfil fica em `data/browser-profile/` e não deve ser
compartilhado ou commitado. O script fecha o navegador ao pressionar Enter; os
dados da sessão permanecem no diretório local.

Depois que as verificações locais estiverem prontas, uma execução de uma candidatura
por vez pode ser feita com `--apply`. Não habilite `--watch --apply` antes de
validar o comportamento com uma vaga elegível e não duplicada.

## Testes

```bash
python -m compileall -q app scripts main.py
python -m unittest discover -s tests -v
```

Os testes automatizados não substituem a validação com Gmail, perfil, sessão de
navegador e portais reais.

## Portais

Consulte [docs/PORTAIS.md](docs/PORTAIS.md) para a lista de domínios conhecidos
e o estado real de implementação. O agente universal tenta conduzir destinos
desconhecidos quando a página é acessível, mas não existe garantia de sucesso
em portais que ainda não foram validados.
