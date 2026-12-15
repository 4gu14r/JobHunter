# JobHunter

Agente local de candidaturas: recebe alertas pelo Gmail, analisa oportunidades com Gemini, abre o link original, navega pelo portal real, prepara e envia candidaturas e registra os resultados no SQLite.

O objetivo é executar o fluxo no Ubuntu/WSL sem depender do ChatGPT permanecer aberto.

## Arquitetura atual

1. **Gmail** recebe os alertas de vagas. Alertas do Outlook podem ser encaminhados para essa caixa.
2. **Gemini / VacancyAnalyzer** identifica oportunidades, extrai o link original e os dados da vaga.
3. **SQLite** mantém a fila, deduplica oportunidades e registra eventos/resultados.
4. **Gemini Pensador** observa os relatórios do navegador e o inventário estruturado de campos; consulta o perfil e escolhe a próxima ação e as respostas adequadas.
5. **Stagehand** inspeciona a página atual em modo somente leitura, extraindo campos, tipos, obrigatoriedade, opções e erros.
6. **Browser Use** executa a navegação e as interações no Chromium local. Stagehand e Browser Use compartilham a sessão por CDP.
7. O resultado observado no portal é registrado no SQLite. Um clique em “Enviar” não é tratado sozinho como confirmação.

O link recebido no alerta é sempre o início do fluxo. O destino pode ser LinkedIn, Senior, Gupy, Workday, Empregare ou outro portal; LinkedIn não é obrigatório.

## Regras de autonomia

- A única intervenção humana permitida é CAPTCHA ou desafio explícito de verificação humana. O navegador permanece aberto e a execução retoma na mesma sessão após a resolução.
- Termos obrigatórios e declarações já autorizadas são tratados automaticamente. Marketing, publicidade e compartilhamentos opcionais permanecem desmarcados.
- Login, cadastro, tentativas de autenticação, recuperação de senha e códigos/links de verificação disponíveis no Gmail são tratados pelo fluxo automático e pelo cofre local.
- O agente usa o perfil, currículos e competências documentadas. Para perguntas abertas sem experiência direta, prioriza respostas profissionais e conservadoras baseadas em competências transferíveis. Não cria fatos estruturados como empresas, cargos, períodos, certificações ou resultados.
- Ausência de informação ou falha técnica não chama o usuário: a candidatura afetada é registrada como falha e a fila continua.
- O sistema não repete um envio final cujo resultado ficou ambíguo; primeiro precisa verificar o estado no portal para evitar candidatura duplicada.

## Requisitos locais

- Ubuntu / WSL2.
- Python 3.12 ou superior.
- Chromium instalado pelo Playwright.
- Chave Gemini configurada no arquivo .env.
- OAuth Gmail conectado com as permissões exigidas pelo conector.
- Perfil local em data/profile/profile.json.
- Currículos em data/resumes/.
- Cofre de credenciais local, quando houver credenciais de portais.

Dados pessoais, currículos, credenciais, banco de dados, tokens OAuth, .env e sessão do navegador ficam no ambiente local e não devem ser commitados.

## Atualizar e instalar

Na raiz do repositório:

~~~bash
cd ~/projects/JobHunter
git status --short
git fetch origin
git switch main
git pull --ff-only origin main

source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium
python scripts/setup_stagehand.py
~~~

Stagehand é instalado em .venv-stagehand, separado do ambiente principal. Essa separação é intencional: o Browser Use 1.0.9 utiliza websockets 15.0.1, enquanto Stagehand 4.x exige uma versão mais nova. Não instale requirements-stagehand.txt no .venv principal.

O Stagehand local usa Gemini, sem exigir Browserbase ou navegador em nuvem. O modelo pode ser configurado com JOBHUNTER_STAGEHAND_MODEL; o padrão atual é google/gemini-3.8-flash.

## Configuração necessária

O arquivo .env deve conter a chave Gemini e a autorização explícita do worker:

~~~dotenv
GEMINI_API_KEY=...
JOBHUNTER_ALLOW_GEMINI=true
~~~

Também é aceito GOOGLE_API_KEY. Não publique nem envie essas chaves pelo chat.

O perfil deve estar em data/profile/profile.json, com as seções de candidato, formação, experiência, habilidades e currículos. O seletor escolhe o currículo mais adequado à vaga. Para configurar senhas candidatas dos portais no cofre criptografado, execute:

~~~bash
python scripts/configure_portal_credentials.py
~~~

As senhas são digitadas com entrada oculta e permanecem no cofre local. Não as coloque no .env, no Git ou em mensagens.

## Testes automatizados

~~~bash
python -m compileall -q app scripts main.py
python -m unittest discover -s tests -v
~~~

A suíte atual valida contratos, decisões do Pensador, interpretação de campos, credenciais, fila, regras ATS e inspeção estruturada Stagehand. Os testes automatizados não substituem a validação real com o perfil persistente e os portais autenticados.

## Executar o processamento de vagas

Para processar alertas e atualizar a fila sem iniciar candidaturas:

~~~bash
python scripts/process_inbox.py
~~~

Para consultar o histórico e padrões de falha:

~~~bash
python scripts/process_inbox.py --show-application-logs
python scripts/process_inbox.py --show-failure-insights
~~~

Para autorizar a execução automática das candidaturas elegíveis, uma por ciclo:

~~~bash
python scripts/process_inbox.py --apply --application-limit 1
~~~

O limite padrão é uma candidatura por ciclo. Para monitoramento contínuo, o worker oferece --watch e --interval; o timer systemd do usuário também pode executar o processamento periodicamente.

**Antes do primeiro teste real após uma atualização**, confira o histórico SQLite e o estado da vaga no portal. Não repita a vaga G4F/Senior de Assistente Técnico Administrativo se ela ainda aparecer na área de candidaturas; o histórico anterior indicou status “Em andamento”.

## Estado da implementação

A cadeia principal e o adaptador Empregare estão integrados em main:

- Pensador independente e diagnóstico persistente.
- Replanejamento do Browser Use por ciclos.
- Perfil profissional, interpretação/validação de campos, cofre de credenciais e verificação Gmail.
- Stagehand como inspetor somente de leitura conectado à sessão Chromium local.
- Decisões tipadas do Gemini para cada campo observado.
- Regras universais ATS e guardrails específicos para Empregare.

**Ainda falta a validação final no WSL/Chromium real**: instalar o ambiente isolado Stagehand, verificar a sessão/CDP, conferir Gmail, perfil e cofre local e executar uma candidatura controlada em uma vaga que ainda não esteja registrada. Senior continua sendo o primeiro piloto operacional; depois devem ser validados LinkedIn e os demais portais. O CI verde não significa que todos os portais reais já foram testados.
