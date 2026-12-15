# JobHunter — Objetivo, regras e continuidade

**Última atualização:** 15/12/2026  
**Finalidade:** preservar o objetivo e o ponto exato de continuidade do projeto entre sessões.

## 1. Objetivo principal

Construir um agente de candidaturas de ponta a ponta, executado localmente no Ubuntu/WSL, sem depender de o ChatGPT permanecer aberto.

O fluxo desejado é:

1. Receber alertas de vagas no Gmail (alertas do Outlook podem ser encaminhados para o Gmail).
2. Identificar e extrair uma ou mais vagas de cada e-mail, seus links e informações.
3. Usar Gemini para analisar cada vaga, comparar com o perfil/CV e decidir se é uma oportunidade compatível.
4. Registrar e controlar cada oportunidade individualmente no SQLite, evitando duplicidades.
5. Abrir o link original da oportunidade recebido no e-mail, validar que corresponde à vaga e verificar se continua disponível.
6. Seguir o caminho real indicado pelo link. O destino pode ser LinkedIn, portal da empresa ou ATS (Senior, Gupy, Workday, Empregare etc.); LinkedIn não é uma etapa obrigatória.
7. Usar o adaptador do portal para preencher os campos, preservar dados existentes e concluir a candidatura.
8. Verificar o resultado no portal e registrar o estado verdadeiro no SQLite.
9. Continuar com a próxima vaga da fila, sem refazer candidaturas já concluídas ou perder as demais por causa de uma pendência isolada.

**Não é apenas um leitor de e-mails, classificador de vagas ou robô de formulários. É um agente de candidaturas ponta a ponta.**

## 2. Princípio de simplicidade

- Priorizar o objetivo principal e terminar pelo menos um portal funcional antes de expandir.
- Não inventar arquitetura, ferramentas, funcionalidades complementares ou refatorações sem necessidade direta para o fluxo.
- Evitar scripts temporários descartáveis como solução final. Investigações temporárias podem ser usadas para diagnóstico, mas a correção aprovada deve ser incorporada aos arquivos permanentes do projeto.
- Antes de alterar arquivos, inspecionar o código real atual. Criar backup. Fazer uma alteração pequena e verificável. Compilar/testar. Não substituir blocos por busca textual frágil sem conferir as correspondências.
- Não mandar o usuário repetir informações já disponíveis nem pedir verificações triviais desnecessárias. Fornecer comandos completos, prontos para copiar e colar no Ubuntu/WSL.
- Não afirmar que uma candidatura foi enviada apenas porque um botão foi clicado. Confirmar pelo estado do portal.

## 3. Autonomia do agente ao responder formulários

O agente deve ser inteligente e autônomo para responder perguntas rotineiras de candidatura, inclusive perguntas abertas comuns de recrutamento, por exemplo:

- “Como você adquiriu essa experiência?”
- “Descreva sua experiência com determinada atividade.”
- “Como você utiliza essa ferramenta no dia a dia?”
- “Por que tem interesse nesta oportunidade?”

### Regra de atuação

1. Primeiro, consultar o perfil, os currículos e o contexto já disponível.
2. Para perguntas abertas e rotineiras, redigir uma resposta curta, profissional, convincente e adaptada à vaga, sem interromper o usuário por detalhes ausentes.
3. Usar primeiro o perfil e os currículos. Quando não houver experiência direta, formular uma resposta com competências transferíveis, atividades relacionadas documentadas, interesse na função ou disposição para aprender, sem declarar uma experiência inexistente.
4. Não inventar empresas, cargos, períodos, formação, certificações, ferramentas dominadas, projetos, resultados, números, métricas, responsabilidades ou dados pessoais factuais.
5. Não solicitar esclarecimentos ao usuário por campos ausentes. Em campos abertos, usar uma formulação neutra e honesta que não afirme fatos desconhecidos. Em campos factuais estruturados (datas, empresas, cargos, anos de experiência e certificações), deixar em branco quando possível e seguir preenchendo os demais campos.
6. A ausência de um dado nunca gera intervenção humana. Se o portal impedir o envio por exigir um fato sem fonte, registrar falha apenas naquela candidatura e continuar a fila. A única pausa humana permitida continua sendo CAPTCHA/verificação humana.

**A autonomia desejada é autonomia para formular e decidir com bom senso usando informações verdadeiras — não autorização para fabricar qualificações ou fatos pessoais.**

## 4. Dados, currículo e preenchimento

- Priorizar o currículo mais adequado à vaga.
- Preservar campos já preenchidos corretamente com dados equivalentes ao perfil.
- Não reanexar currículo se o arquivo correto já estiver anexado.
- Preencher campos obrigatórios e pular opcionais sempre que possível.
- Não mudar formatos/dados equivalentes sem necessidade.
- Para salário, usar primeiro a remuneração/faixa expressamente informada no anúncio. Se não houver salário, estimar valor justo com base no mercado, responsabilidades, senioridade e modalidade; referências iniciais definidas: R$ 3.000/mês para júnior CLT e R$ 5.000/mês para júnior PJ. Não reduzir a pretensão por desemprego.
- Não inferir atributos pessoais sensíveis.

## 5. Única intervenção humana permitida

A única situação em que o JobHunter deve pausar e solicitar ação do usuário é CAPTCHA ou desafio explícito de verificação humana.

- O usuário autorizou previamente aceitar termos obrigatórios de uso, privacidade e consentimentos necessários à candidatura, sem pedir confirmação novamente.
- Também autorizou declarações que apenas confirmem a veracidade dos dados já existentes no perfil e no currículo.
- Não aceitar marketing, publicidade, compartilhamento opcional de dados ou comunicações promocionais.
- Preencher informações pessoais com os dados existentes no perfil e documentos autorizados. Não fabricar fatos pessoais, vínculos empregatícios, datas ou qualificações.
- Não pedir ao usuário dados ausentes. Para respostas abertas, produzir uma resposta profissional e conservadora com base no que está documentado; para campos factuais estruturados sem fonte, deixar em branco quando possível.
- Se o portal exigir um fato estruturado inexistente e não permitir prosseguir sem ele, registrar falha somente daquela candidatura e continuar a fila. Isso nunca deve abrir uma solicitação ao usuário.
- Falhas de autenticação, provedores externos não autorizados, opções de formulário ambíguas e incerteza técnica devem ser registradas como falha/bloqueio da candidatura, nunca como solicitação de intervenção ao usuário.
- CAPTCHA deve pausar a mesma sessão do navegador e permitir retomada após a resolução manual.

## 6. Controle de estado e duplicidade

Cada vaga/candidatura deve ter identidade e estado próprios no SQLite. O sistema precisa distinguir, pelo menos:

- e-mail novo / e-mail processado;
- oportunidade extraída;
- oportunidade avaliada / compatível / descartada / duplicada;
- aguardando candidatura;
- candidatura em execução;
- rascunho existente;
- candidatura registrada no portal (ex.: “Em andamento” na aba de candidaturas enviadas);
- candidatura concluída pelo portal;
- pendente de intervenção;
- falha técnica;
- resultado não confirmado.

Antes de iniciar candidatura, consultar se já existe candidatura ou rascunho para a mesma vaga. Se houver rascunho, retomar em vez de iniciar outra. Não repetir um clique de envio após resultado ambíguo; primeiro consultar o histórico do portal.

## 7. Plano e ordem de portais

A ordem originalmente pretendida era testar o **LinkedIn primeiro** e depois os demais portais. O desenvolvimento avançou no Senior e esse portal tornou-se o piloto atual. Portanto, ordem operacional acordada:

1. Concluir e validar o piloto Senior já em andamento.
2. Em seguida, implementar/testar LinkedIn conforme o plano original.
3. Depois expandir para os outros portais, recuperando a lista original e definindo a sequência com base nela.

Portais mencionados/identificados no classificador do projeto incluem LinkedIn, Gupy, InfoJobs, Catho, Vagas.com, Indeed, Sólides, Workday e Greenhouse/Lever. Essa lista de classificação não deve ser tratada como a lista canônica completa nem como ordem original sem confirmação.

## 8. Estado conhecido em 06/12/2026

### Ambiente e projeto

- Projeto local: `~/projects/JobHunter` no Ubuntu/WSL.
- Ambiente virtual: `.venv`.
- Primeiro commit local: `e26cdc4 feat: establish JobHunter Senior pilot`.
- Branch: `main`.
- A pasta duplicada `JobHunter/` foi movida para `backups/legacy-copy-...` para preservar a cópia antiga. O executor oficial é `scripts/apply_g4f.py`.
- O usuário prefere trabalhar somente com comandos Ubuntu/WSL.

### Gmail/Gemini/fila

- Conexão Gmail e análise via Gemini existem.
- O processamento de e-mails e a gravação de resultados no SQLite existem.
- Ainda falta conectar esse processamento à fila central de candidaturas e aos adaptadores, formando o fluxo completo e automático.

### Piloto Senior — G4F

- Vaga: G4F — Assistente Técnico Administrativo.
- URL: `https://g4f.portaldetalentos.senior.com.br/vacancy/73d73f62-91e4-45ad-8d2e-0851826d96ea`.
- O rascunho foi iniciado em 06/12/2026.
- O executor foi atualizado para encontrar e retomar o rascunho existente, em vez de criar uma candidatura duplicada.
- O executor reconheceu a etapa 3/3, marcou a declaração específica autorizada, acionou Concluir uma vez e escolheu “Não salvar” na janela opcional de salvamento.
- Depois disso, a vaga apareceu na aba `Candidatou-se` em 06/12/2026 com status **“Em andamento”**, não mais em `Rascunhos`.
- Isso é evidência de que o portal registrou a candidatura/submissão inicial. Ainda não se deve dizer que a seleção foi concluída; “Em andamento” é o estado do processo no portal.
- O executor, porém, reportou `finished_without_submission_confirmation`, pois seu verificador não reconheceu o cartão de candidatura como confirmação. A correção do classificador/verificador foi tentada, mas um comando de patch falhou porque não encontrou o trecho exato; portanto, confirmar no arquivo local antes de afirmar que essa correção foi instalada.
- Na execução bem-sucedida de retomada, o log mostrou:
  - `Rascunho G4F existente encontrado. Não será criada outra candidatura.`
  - `Rascunho retomado diretamente na etapa final 3/3.`
  - `Declaração legal G4F marcada e verificada.`
  - `Acionando Concluir uma única vez...`
  - `Janela opcional de salvamento detectada; escolhendo Não salvar.`
  - página `Candidaturas` mostrando Assistente Técnico Administrativo / G4F / `Candidatou-se em 06/12/2026` / `Em andamento`.

## 9. Etapa 5 concluída e transição para candidaturas — 15/12/2026

- A triagem de perfil está concluída para as oportunidades atuais. Apenas decisões `apply` entram na fila de execução; `review`, `skip` e vagas sem link não são enviadas ao navegador.
- O piloto G4F/Senior já está registrado no histórico legado como **Em andamento** desde 06/12/2026. Não iniciar outra candidatura para a mesma empresa e cargo.
- O executor geral `BrowserUseAgent.apply_to_vacancy` integra navegação dinâmica, autenticação, OTP pelo Gmail, preenchimento e confirmação no portal.
- A ligação entre a fila central e esse executor é feita por `process_pending_applications`. O comando exclusivo para executar a fila existente é `--apply-pending`; ele não consulta Gmail nem reanalisa oportunidades.
- Antes de abrir o navegador, verificar URL canônica e os históricos legados. Vagas já registradas precisam ser bloqueadas mesmo quando o alerta usa um link do LinkedIn e o registro anterior contém o link final do ATS.
- Execuções interrompidas são movidas para `needs_review`; resultados ambíguos, falhas e rascunhos não são reenviados automaticamente.
- A única pausa humana autorizada é CAPTCHA/verificação humana. Em terminal interativo, o executor mantém a mesma sessão e aguarda a resolução; a fila não avança para outra vaga enquanto essa intervenção estiver pendente.
- A confirmação deve ser baseada no estado real do portal: `submitted_confirmed` ou `registered_in_progress`. Clique em Enviar/Concluir, isoladamente, nunca é confirmação.

### Primeiro lote operacional

Depois de sincronizar a branch `develop`, executar os testes e configurar o cofre local, a fila atual pode ser processada sem reabrir o Gmail:

```bash
python scripts/process_inbox.py --apply-pending --application-limit 6
```

O limite controla o número máximo de registros consumidos nesta rodada. Duplicidades são bloqueadas e falhas isoladas não impedem as próximas vagas; CAPTCHA pausa a fila. O comando não altera o monitoramento automático do Gmail e não deve ser incluído no timer periódico.

## 10. Como retomar em uma nova sessão

Ao abrir uma nova conversa, anexar este arquivo e dizer:

> “Vamos continuar o JobHunter a partir deste documento. Leia o estado e siga os próximos passos, mantendo o objetivo simples: receber o e-mail, abrir o link original da vaga, seguir o destino real até o ATS/portal, preparar a candidatura e registrar o resultado. O LinkedIn é um destino possível, não uma etapa obrigatória. Não crie soluções temporárias como substituto das correções permanentes.”


## REGRA DE NAVEGAÇÃO DINÂMICA — DEFINIÇÃO OFICIAL

O ponto inicial do JobHunter é sempre a oportunidade recebida por e-mail.

O agente deve extrair e abrir o link original da oportunidade. Não deve presumir que o LinkedIn será uma etapa obrigatória ou intermediária.

O link pode direcionar diretamente ao LinkedIn, ao site da empresa, a um ATS como Senior, Gupy, Workday, InfoJobs ou a outro portal.

O Browser Use e o Gemini devem interpretar a navegação real, acompanhar redirecionamentos, identificar o destino e conduzir a candidatura.

Adaptadores específicos devem ser utilizados quando disponíveis. Para portais ainda não suportados, o agente deve utilizar sua capacidade geral de navegação e interpretação, respeitando as regras de preenchimento, segurança e confirmação.

O fluxo oficial é:

Gmail -> extração do link -> análise Gemini -> abertura do link original ->
navegação dinâmica -> identificação do portal -> candidatura ->
confirmação -> registro SQLite.

O LinkedIn é um dos possíveis destinos e uma prioridade de implementação,
mas nunca uma etapa obrigatória para todas as vagas.

Manter o desenvolvimento simples, focado na conclusão de uma candidatura
real por vez, sem criar etapas artificiais ou arquitetura desnecessária.


## Autenticação autônoma e retomada de CAPTCHA

- O usuário autorizou cadastro, login e redefinição de senha nos portais
  de candidatura, usando os dados do perfil.
- Credenciais devem ser armazenadas no cofre local criptografado
  `data/security/credential_vault.bin`.
- Credenciais devem ser fornecidas ao Browser Use como segredos vinculados
  ao domínio real de autenticação. Não incluir senhas em prompts ou logs.
- Códigos de verificação por e-mail podem ser localizados pelo Gmail
  com o escopo OAuth de leitura já existente.
- CAPTCHA e desafios humanos devem pausar a execução, manter o navegador
  aberto e retomar a mesma candidatura depois da confirmação do usuário.
- Aceitar termos obrigatórios e declarações de veracidade baseadas nos dados já existentes no perfil, conforme autorização expressa do usuário. Não aceitar marketing opcional.
- Não interromper por login, cadastro ou OTP por e-mail que possam ser
  resolvidos autonomamente.

---

## Atualização de planejamento — 14/12/2026

O plano de evolução prioriza execução local e custo recorrente zero:
- Browser Use, Chromium, Playwright e SQLite locais.
- Gemini somente na cota gratuita, sem faturamento ou fallback pago.
- Cofre de credenciais desbloqueado uma vez por execução.
- Normalização local de nomes e localidades.
- Classificação de formulários e detecção de vagas encerradas.
- Ciclo observar, classificar, planejar, executar e verificar.
- Testes sem candidaturas reais ou duplicadas.

As alterações locais existentes devem ser preservadas. Cadastro, login e recuperação de senha estão autorizados com credenciais próprias. Códigos e links de verificação devem ser tratados pelo Gmail. A única intervenção humana permitida é CAPTCHA/verificação humana; aceites obrigatórios estão autorizados. Dados factuais ausentes nunca devem ser inventados: bloqueie somente a candidatura afetada e continue a fila.


## Histórico persistente de candidaturas e diagnóstico — 15/12/2026

A tabela `application_queue` mantém o estado atual da candidatura. O histórico de eventos fica separado na tabela `application_logs`, sem sobrescrever tentativas anteriores.

Cada evento registra, quando aplicável:
- mensagem de origem, empresa e cargo;
- domínio do link/portal identificado;
- número da tentativa, etapa e horário;
- resultado e código padronizado do motivo;
- resumo/evidência técnica com dados sensíveis removidos;
- próxima ação recomendada para investigação.

Eventos esperados incluem oportunidade enfileirada, tentativa iniciada, candidatura confirmada/registrada, falha, intervenção humana, duplicidade bloqueada e execução interrompida. Os códigos de motivo permitem agrupar problemas recorrentes, como vaga encerrada, OTP, CAPTCHA, domínio não autorizado, cofre bloqueado, ferramenta de navegador indisponível, erro de automação e indisponibilidade da API.

Comandos para consultar o histórico:
- `python scripts/process_inbox.py --show-application-logs`
- `python scripts/process_inbox.py --show-failure-insights`
- É possível limitar a saída com `--log-limit 50`.

Os logs não devem armazenar senhas, códigos OTP, tokens, cookies, chaves de API, e-mails ou telefones. O relatório completo da execução permanece no campo de estado já existente; a nova tabela grava apenas resumos e evidências sanitizadas.
O histórico detalhado começa na primeira execução com esta versão. Tentativas anteriores não podem ser reconstruídas integralmente porque os eventos não eram persistidos; quando existir, o último relatório antigo continua disponível no registro atual da fila.

O aprendizado nesta etapa é diagnóstico e cumulativo: identificar causas repetidas, relacioná-las ao portal/etapa e sugerir a próxima correção. Isso não autoriza o agente a alterar o próprio código, inventar soluções ou repetir automaticamente uma candidatura que falhou. Antes de nova tentativa, deve-se aplicar uma correção verificável e confirmar que a causa anterior foi resolvida. Estados `needs_intervention` e `needs_review` não são devolvidos automaticamente à fila pendente.


## Limpeza automática e classificação de e-mails — 15/12/2026

O estado "é uma vaga?" é independente da classificação de destino do e-mail. O SQLite mantém `is_job_opportunity` para a oportunidade e `email_category` para o tipo de mensagem:

- `job_opportunity`: contém uma vaga específica, com empresa/cargo identificáveis. Alertas do LinkedIn em formato de newsletter também entram aqui quando anunciam uma oportunidade individual.
- `professional_notification`: convite ou notificação profissional clara, sem representar uma vaga. Pode ir para a Lixeira sem criar oportunidade nem candidatura.
- `unrelated`: promoção, viagem, compra, marketing ou mensagem pessoal. Deve permanecer fora da Lixeira.
- `unknown`: classificação insuficiente; preservar na Caixa de Entrada.

Somente `job_opportunity` e `professional_notification` são elegíveis à Lixeira. A exclusão nunca é permanente.

- A mensagem só é movida depois de `repository.complete(...)` concluir a gravação, ou depois de a categoria profissional ser persistida separadamente.
- Promoções de passagens, newsletters genéricas sem conteúdo profissional claro e mensagens pessoais não são movidas.
- Alertas de vaga com cargo individual no assunto, inclusive encaminhamentos com prefixo `ENC:`, são reconhecidos antes de aceitar uma classificação genérica de newsletter do Gemini.
- Convites do tipo "You have 1 new invitation" são salvos como `professional_notification`, com `is_job_opportunity = 0`; nunca entram na fila de candidatura.
- O comando `--repair-processed-email-trash` move somente vagas e notificações profissionais explicitamente classificadas. Mensagens sem vaga antigas continuam elegíveis à restauração somente quando não forem notificações profissionais.
- O comando `--repair-professional-email-triage` reanalisa apenas alertas específicos previamente descartados e falhas temporárias 429/503 cujo assunto identifica uma vaga. Não reconsulta nem reanalisa toda a Caixa de Entrada.
- Falha na Lixeira mantém o estado pendente, sem reexecutar a análise. Falha de análise não move a mensagem.
- O OAuth usa `gmail.modify`; a Lixeira do Gmail permite recuperação durante o prazo normal do serviço. Nunca usar exclusão permanente.

## Controle de requisições Gemini — 15/12/2026

- O limitador global já existente é compartilhado entre processos e mantém intervalo mínimo de 7,5 segundos entre requisições, com estado/lock em `data/rate_limits/`.
- O worker também mantém seu intervalo local de 5 segundos; o limitador global prevalece quando exige espera maior.
- `GeminiClient.generate_text` agora usa `call_with_retry_sync`, em vez de apenas reservar um horário e fazer uma única chamada. Assim, a triagem também usa o limitador e as retentativas que já existiam para os demais clientes.
- HTTP 429 respeita o tempo de espera informado pelo provedor; HTTP 503 usa backoff progressivo de 15, 30 e 60 segundos. O mecanismo faz no máximo 3 retentativas internas (4 chamadas no total), todas passando novamente pelo limitador global.
- Quando as retentativas controladas se esgotam, o worker marca a mensagem como falha temporária e não inicia outro ciclo de 5 tentativas, evitando rajadas duplicadas.
- A recuperação direcionada seleciona somente mensagens com assunto reconhecível como vaga. Promoções e mensagens pessoais que também tenham tido uma falha de API não são reabertas por esse comando.

## Proteção contra duplicidade entre executores — 15/12/2026

O Senior piloto legado grava o resultado em `application_runs`, enquanto o fluxo Gmail → Browser Use mantém o estado em `application_queue`. Esses históricos precisam ser consultados em conjunto:

- Ao concluir a análise de um novo e-mail, a URL canônica é comparada com registros existentes em `application_runs` e `application_progress`, quando essas tabelas possuem os campos necessários.
- Antes de iniciar uma linha pendente, o worker também consulta esses históricos legados. Uma vaga já registrada por outro executor é bloqueada, mesmo que a linha central tenha sido criada antes da correção.
- O bloqueio registra o motivo no histórico de eventos e não aciona o navegador.
- O objetivo é impedir uma segunda inscrição para a candidatura G4F já registrada no Senior e proteger outros portais integrados anteriormente por executores próprios.

## Requisitos aprovados para a próxima evolução integrada

Estes itens fazem parte do escopo desejado, mas não devem ser considerados implementados apenas por estarem documentados:

1. Perfil público e nome de exibição: usar “João Vitor Aguiar” como nome preferencial. Manter dados legais completos apenas quando um campo exigir nome legal, sem expor o nome completo em logs, prompts ou páginas públicas desnecessariamente.
2. Interpretação de nomes: mapear nome próprio composto e sobrenomes corretamente; não dividir automaticamente no primeiro espaço. Para o perfil informado, primeiro nome “João Vitor” e sobrenomes “Aguiar” (nome de exibição reduzido), sem inventar um sobrenome legal ausente.
3. Agente pensador separado do executor: observar contexto, manter a URL original da vaga, planejar a próxima ação, reconhecer redirecionamentos e páginas intermediárias, verificar o objetivo da navegação e entregar ações concretas ao executor. Evitar buscas genéricas quando já existe URL de oportunidade.
4. Empregare e demais ATS: permanecer na vaga identificada pelo link recebido; não desviar para pesquisa de vagas. Se perder a referência, interromper com diagnóstico em vez de iniciar uma busca aleatória.
5. Vagas encerradas: verificar disponibilidade antes de preencher; registrar expiração/encerramento e impedir repetição automática até haver evidência de reabertura.
6. Contas de portais: permitir uma lista local de endereços de e-mail autorizados para identificar qual conta do usuário pode estar associada ao portal. Usar apenas fluxos oficiais de login/recuperação. Não testar listas de senhas, não fazer força bruta e não armazenar senhas em arquivos de texto; usar o cofre local criptografado. A única intervenção manual permitida é CAPTCHA.
7. Diagnóstico e aprendizado: relacionar falhas por portal, etapa, seletor, agente e versão; consultar histórico antes de novas tentativas; aplicar regras seguras e recomendações verificáveis. Não autoalterar código nem repetir submissões ambíguas.
8. Fluxo de candidatura: Gmail → link original → análise → navegação dinâmica → ATS → validação da vaga → formulário → verificação da confirmação → SQLite. Uma candidatura registrada, uma vaga encerrada, uma intervenção e uma falha técnica são estados distintos.
9. Dados pessoais: preservar valores equivalentes, não reanexar currículo existente, preencher apenas campos necessários e não inventar dados.
10. Gemini: respeitar a cota gratuita, controlar concorrência e chamadas, tratar 429 com espera indicada e não repetir requisições já concluídas.
11. Testes: validar com mocks, snapshots e ambientes de teste; não enviar candidaturas reais ou duplicadas para testar.


## Agente pensador independente — implementação inicial

O módulo `app/ai/thinking_agent.py` separa planejamento e execução:

- `ThinkingAgent` usa o cliente Gemini já existente e o limitador compartilhado de chamadas.
- O retorno é validado por um modelo Pydantic estrito; somente ações enumeradas são aceitas.
- O plano mantém a URL original byte a byte e limita a quantidade máxima de navegações.
- Na descoberta, o plano só pode autorizar abrir a URL original.
- Depois da descoberta, o pensador decide entre continuar na mesma candidatura, parar por vaga encerrada, solicitar intervenção exclusivamente por CAPTCHA ou encerrar por incerteza sem interromper o usuário.
- Para classificar vaga encerrada ou intervenção humana, exige evidência literal presente no relatório do executor.
- Resposta inválida, URL alterada, ação desconhecida ou falta de evidência resulta em modo seguro, sem busca alternativa.
- O pensador não recebe ferramentas de navegador e não produz código, seletores ou comandos executáveis. O Browser Use continua sendo o executor.
- O pensador recebe os padrões agregados de falhas já registrados no SQLite (`portal_host`, `reason_code`, ocorrências e próxima ação) como contexto diagnóstico limitado; não altera o código nem repete automaticamente candidaturas.

A integração inicial acontece em `BrowserUseAgent.apply_to_vacancy`: o pensador autoriza a abertura do link original e reavalia o relatório da descoberta antes de permitir a etapa de autenticação/preenchimento. Esta é a primeira camada do ciclo pensador → executor; ainda não representa planejamento independente após cada clique ou cada campo do formulário.

Testes unitários do contrato e das decisões do pensador ficam em `tests/test_thinking_agent.py`. Eles usam Gemini simulado e não abrem navegador nem enviam candidaturas.


## Atualização — replanejamento contínuo do Pensador

- O executor agora limita cada ciclo do Browser Use a uma unidade curta de execução (`max_steps=2`), pede ao Pensador uma nova decisão e só então adiciona a próxima tarefa à mesma sessão do navegador.
- O estágio `after_executor_step` exige uma próxima interação objetiva antes de autorizar a continuação. Se o Gemini falhar, a resposta não trouxer o próximo passo ou houver incerteza, a execução para de forma segura.
- CAPTCHA continua pausando a mesma sessão para resolução manual; após a intervenção, o executor retoma sem reiniciar a candidatura.
- O limite de ciclos e o timeout total continuam configuráveis pelas variáveis já existentes.
- Esta alteração ainda precisa de execução dos testes no WSL e validação no Chromium. O ciclo curto instrui uma interação por rodada, mas a validação deve confirmar que o modelo não agrupa múltiplas ações dentro de uma única célula Python.


## 16. Pensador integrado ao navegador e interpretação do perfil

**Implementação em andamento na branch `feature/intelligent-profile-browser-agent` (dependente da base da PR #6).**

### Perfil como fonte de verdade
- `app/profile/field_interpreter.py` interpreta campos semânticos usando rótulo, atributo `name`, placeholder, autocomplete e contexto vizinho.
- Nome completo é separado em primeiro nome e sobrenome. Campos explícitos do perfil têm prioridade; nomes compostos conhecidos, como João Vitor, são preservados.
- `resolve_candidate_profile_field` é uma ferramenta do Browser Use. Campos desconhecidos não recebem valor por aproximação.
- `match_candidate_location` compara cidade e estado simultaneamente com todas as opções do dropdown. Só retorna `matched` para correspondência única e exata. Brasília/DF não deve corresponder a Brasília de Minas/MG.
- `match_candidate_city_options` trata cidade em dropdown separado, com comparação exata e rejeição de cidade parecida ou UF explicitamente divergente.
- `match_candidate_state_options` trata formulários que exibem Estado/UF em um dropdown separado, aceitando somente uma correspondência única exata (por exemplo, DF/Distrito Federal).
- Após preencher nome, sobrenome, e-mail e outros campos de perfil, o executor deve ler novamente o valor no Chromium e chamar `verify_candidate_profile_field`.
- Após selecionar região combinada, deve chamar `verify_candidate_location`; para Cidade isolada, `verify_candidate_city`; para Estado/UF separado, `verify_candidate_state`. Só avançar quando o validador retornar `VALID`.

### Stagehand + Browser Use + Gemini
- Stagehand Python SDK 4.5.0 é integrado como inspetor somente de leitura, conectado por CDP ao mesmo Chromium local persistente.
- Stagehand extrai título, URL, propósito da página, campos visíveis, tipo, obrigatoriedade, valor existente, opções, erros de validação e ações principais. Não clica, não preenche e não envia.
- Browser Use continua sendo o executor de navegação e interação. O Chromium é iniciado pelo Stagehand local em um worker persistente (subprocesso Popen), que permanece vivo durante toda a candidatura porque encerrar o processo proprietário também encerra o Chromium local, mesmo com keep_alive=True. O Browser Use se conecta ao endpoint CDP; ao terminar, o Browser Use fecha o navegador e o StagehandInspector encerra o worker; não há Browserbase nem navegador pago.
- O Stagehand usa Gemini via chave já existente (GOOGLE_API_KEY ou GEMINI_API_KEY), com modelo configurável por JOBHUNTER_STAGEHAND_MODEL (padrão google/gemini-3.8-flash). O Pensador continua usando Gemini pelo ThinkingAgent e recebe o inventário estruturado junto ao relatório do Browser Use.
- Stagehand 4.x exige websockets 16.x, incompatível com o pin websockets 15.0.1 usado pelo Browser Use 1.0.9. Por isso, Stagehand roda em ambiente isolado .venv-stagehand; nunca instalar seus requisitos no .venv principal.
- O Stagehand usa `keep_alive=True` para entregar o Chromium ao Browser Use por CDP. Ao final da candidatura, o encerramento deve reconectar ao CDP e chamar `browser.close()`; `browser.disconnect()` sozinho mantém o Chromium local aberto e bloqueia o próximo uso do mesmo perfil.
- Se o Chromium falhar ao iniciar, o worker pausa o lote e preserva as próximas vagas pendentes, sem abrir janelas vazias nem repetir chamadas do Pensador.
- A inspeção é consultiva: se Stagehand falhar, o Browser Use continua com a observação própria e o Pensador não deve tratar a falha de inspeção como intervenção humana.
- A integração persistente foi mesclada na `develop` pela PR #15 e passou no CI (112 testes). A execução real ainda precisa ser validada no WSL com Stagehand, Browser Use 1.0.9 e Chromium antes de habilitar candidaturas pelo fluxo geral. O teste unitário não substitui essa validação real.
- Instalação isolada: python scripts/setup_stagehand.py. O pacote stagehand==4.5.0 está fixado em requirements-stagehand.txt; o ambiente principal permanece inalterado. Sem o ambiente isolado, Browser Use mantém o fallback Chromium próprio.

### Pensador + Browser Use
- O Pensador recebe a identidade/localidade canônica, o perfil profissional e a observação da página após cada ciclo curto do Browser Use.
- O plano tipado inclui field_decisions por campo observado: rótulo, ação (fill/preserve/skip_optional/leave_blank), resposta, justificativa, chaves de origem do perfil e confiança. O Browser Use recebe essas decisões na próxima rodada e confere novamente o rótulo antes de executar.
- A decisão de continuar exige uma próxima interação concreta em `next_step`; se ela estiver vazia, o Pensador interrompe com segurança.
- O relatório do executor deve descrever URL atual, título, etapa, ação executada, resultado, campos/opções relevantes e erros de validação.
- Browser Use 1.0.9 executa células Python persistentes. `max_steps=2` reserva uma célula de execução e a entrega final; o prompt limita cada ciclo a uma ação que altere a página. Isso não equivale a callback garantido depois de cada clique individual. Não afirmar controle por clique que a API não fornece.

### Gmail e autenticação
- O candidato autorizou expressamente a leitura do Gmail para códigos e links de verificação de contas de portais.
- `find_email_verification_code` pesquisa mensagens recentes do remetente esperado e retorna somente um código provável, sem corpo completo.
- `find_email_verification_link` retorna apenas um link HTTPS único de verificação ou redefinição de senha cujo remetente corresponde ao domínio informado; o destino também precisa pertencer à mesma família de domínio. Links ambíguos/genéricos ou redirecionadores externos não são abertos automaticamente.
- O executor pode inserir o código no fluxo do mesmo portal ou abrir o link inequívoco e verificar o resultado no Chromium. Não pedir ao candidato para copiar o código se ele estiver no Gmail.
- `app/email/gmail.py` usa escopo `gmail.modify`; se o token local ainda tiver apenas `gmail.readonly`, o OAuth solicitará nova autorização. Não apagar e-mails nem responder mensagens para cumprir a verificação.

### Credenciais dos portais
- `CredentialVault` armazena credenciais em arquivo local criptografado (Fernet/Scrypt), com permissões restritas.
- `scripts/configure_portal_credentials.py` reutiliza o e-mail já salvo no perfil e solicita até duas senhas pelo terminal com entrada oculta. Só pergunta o e-mail se estiver ausente no perfil. Na primeira execução, gera automaticamente uma chave-mestra local aleatória; se já existir um cofre sem chave local, pede a senha-mestra atual. As senhas dos portais não devem ser enviadas pelo chat, registradas em logs ou commitadas.
- Comando após atualizar o projeto: `python scripts/configure_portal_credentials.py`.
- Para o timer systemd funcionar sem terminal, o script grava a senha-mestra em `data/security/vault_master.key` com permissões `0600` e adiciona apenas o caminho ao `.env`. Isso permite execução autônoma pelo mesmo usuário WSL; quem controla essa conta local também pode ler a chave. O diretório `data/` e `.env` estão ignorados pelo Git.
- O executor tenta a credencial salva do portal e até quatro e-mails disponíveis no perfil/cofre, combinados sem repetição com até duas senhas candidatas configuradas. Se a conta existir e as senhas falharem, tenta recuperação uma vez para o e-mail; só cria cadastro quando o portal confirmar que o endereço não possui conta. A credencial efetivamente aceita é salva no cofre por domínio.
- Códigos de e-mail podem ser usados automaticamente; CAPTCHA/verificação humana é a única causa de intervenção. Aceites obrigatórios estão autorizados; fatos pessoais obrigatórios ausentes bloqueiam apenas a candidatura afetada, sem perguntar ao usuário.

### Testes adicionados
- `tests/test_profile_field_interpreter.py`: nome composto, separação primeiro nome/sobrenome, campo desconhecido e desambiguação Brasília/DF.
- `tests/test_credential_vault_candidates.py`: armazenamento criptografado e limite de duas senhas.
- Executar `python -m unittest discover -s tests -v` e validar Chromium real antes de integrar/mesclar. Não considerar a implementação validada apenas por abrir a PR.


## Atualização — adaptador universal ATS e Empregare

- `app/applications/universal_ats_adapter.py` centraliza instruções universais e guardrails do Empregare.
- `platform_registry.py` reconhece `empregare.com` e só aceita host igual ao domínio ou subdomínio verdadeiro; sufixos parecidos são rejeitados.
- Rotas genéricas do Empregare (home, `/pt-br/vagas`, `/pt-br/entrar`, `/pt-br/login`) não são consideradas páginas de vaga. Se for indispensável localizar a vaga, usar busca exata por cargo + empresa (+ localidade quando houver) e confirmar correspondência única.
- O executor informa `PORTAL_URL` na descoberta e recalcula as orientações a partir da página real antes de autenticar e preencher.
- O adaptador não pede intervenção: ausência de correspondência inequívoca ou falha técnica encerra somente aquela candidatura e deixa a fila seguir.
- Aceites obrigatórios já autorizados pelo candidato podem ser realizados; marketing e compartilhamentos opcionais permanecem desmarcados.
- A navegação Empregare ainda precisa de validação real no WSL/Chromium autenticado; não considerar o adaptador testado em portal real somente pelos testes unitários.

## Gitflow — rotina obrigatória de entrega e sincronização local

Para **toda PR de desenvolvimento** destinada a `develop`:

1. Executar CI e corrigir qualquer falha; nunca fazer merge com check vermelho ou pendente.
2. Assim que todos os checks obrigatórios ficarem verdes, fazer o merge da PR para `develop`, sem deixar a PR concluída aberta e sem esperar o usuário pedir novamente.
3. Na mesma resposta, sempre entregar um bloco completo de comandos WSL para sincronizar `develop`, ativar o ambiente virtual, validar os testes e iniciar a aplicação local.
4. O comando padrão de inicialização é `python scripts/process_inbox.py --watch --interval 300 --max-results 100`, sem `--apply`. Execução de candidaturas reais só deve ser iniciada quando a etapa específica estiver validada e houver autorização operacional já definida.
5. Se a PR afetar configuração, dependências, ambiente isolado ou execução, adaptar o bloco de sincronização/teste/inicialização aos passos específicos da mudança, preservando arquivos locais e dados do usuário.
6. Não considerar o trabalho entregue apenas por abrir a PR ou fazer merge: a resposta deve incluir o comando WSL pós-merge e informar o que ele executa.

Bloco-base pós-merge:

```bash
set -e
cd ~/projects/JobHunter
git fetch origin
git switch develop
git pull --ff-only origin develop
source .venv/bin/activate
python -m unittest discover -s tests -v
python scripts/process_inbox.py --watch --interval 300 --max-results 100
```

O modo padrão inicia o monitoramento de e-mails e não executa candidaturas. Nunca acrescentar `--apply` por padrão.

## Gitflow — política permanente de branches (15/12/2026)

A partir desta data, o repositório adota um fluxo Gitflow simplificado:

- `main` é o produto estável/final. Não receberá merges de funcionalidades ou correções ainda em desenvolvimento.
- `develop` é a branch de integração. Todas as funcionalidades, correções, testes e documentação em andamento entram nela por Pull Request.
- Criar branches de trabalho a partir de `develop`, usando prefixos como `feature/*`, `fix/*`, `docs/*` e `test/*`.
- Abrir cada PR de trabalho com destino explícito a `develop`. Executar CI e corrigir falhas; após validação bem-sucedida, fazer o merge. Não deixar PR concluída aberta sem merge.
- Não mesclar diretamente em `main` o trabalho normal de uma funcionalidade.
- Quando um conjunto estiver concluído e validado, abrir uma PR de `develop` para `main`. Só então publicar a versão estável.
- Se uma correção urgente precisar partir de `main`, usar uma branch `hotfix/*`; depois de validada e incorporada à `main`, integrar a mesma correção também em `develop` para evitar divergência.
- Antes de cada PR, verificar branch-base, estado do CI e escopo do diff. O merge automático não substitui a validação; nunca mesclar CI vermelho ou conflitante.
- Manter a branch local do usuário em `develop` durante o trabalho diário. Atualizar `main` local apenas para preparar/validar uma publicação estável.

### Estado da transição para Gitflow

- Branch `develop` criada a partir da `main` estável em 15/12/2026.
- PR #13 (Stagehand keep-alive) foi redirecionada de `main` para `develop`, testada e mesclada em `develop`.
- PR #12 (bloqueio de URLs duplicadas) já havia sido incorporada à `main` antes da adoção do Gitflow e, portanto, também está contida na nova `develop`.
- A branch padrão do GitHub permanece `main`, preservando-a como referência de produto estável. Novas PRs de desenvolvimento devem sempre indicar `develop` explicitamente como destino.

## Atualização — triagem de compatibilidade (Etapa 5, 15/12/2026)

### Regra de senioridade e compatibilidade
- O candidato aceita vagas trainee/estágio, Júnior e Pleno. Vagas explicitamente Sênior/Senior, Sr., Staff, Principal ou Lead/Tech Lead ficam fora do escopo.
- O candidato se posiciona como desenvolvedor Júnior, mas competências documentadas podem sustentar compatibilidade com vagas Pleno. Júnior e Pleno são aceitos.
- Senioridade é avaliada pelo cargo/responsabilidades da vaga; o nome do ATS ou fornecedor não define o nível. "Senior" no domínio/nome de um ATS como Senior Sistemas não torna o cargo sênior.
- O Gemini compara a oportunidade com formação, experiências, habilidades, certificações, idiomas, projetos e funções-alvo. Só os dados profissionais são enviados; nome, e-mail, telefone, endereço e credenciais não são incluídos.
- A análise do e-mail e a triagem de compatibilidade ocorrem na mesma chamada Gemini. A triagem usa decisão `apply`, `skip` ou `review`; `apply` exige score mínimo 65 e confiança mínima 0,65. Vagas em `skip` ou `review` permanecem no histórico, mas não entram na fila de candidaturas.

### Contagens e Lixeira do Gmail
- `processed_emails.is_job_opportunity` sustenta a contagem de alertas que continham vagas. A contagem de oportunidades distintas usa URL canônica (ou empresa+cargo quando não há URL), evitando contar alertas duplicados como vagas diferentes.
- `python scripts/process_inbox.py --show-summary` exibe e-mails analisados, e-mails que continham vaga, oportunidades distintas após deduplicação, não-oportunidades, compatíveis, fora do perfil, sem aprovação automática, vagas sem link e fila de candidaturas.
- O resultado deve estar persistido em SQLite antes de chamar `trash_message`.
- `trash_status` só pode virar `trashed` depois que a API/consulta do Gmail confirmar a etiqueta real `TRASH`; sucesso presumido ou resposta local nunca basta.
- A migração não pode presumir que mensagens antigas foram movidas. Registros históricos sem confirmação ficam pendentes até a reconciliação com o Gmail.
- `python scripts/process_inbox.py --repair-processed-email-trash` confere somente as mensagens classificadas como oportunidades, move as que ainda não têm a etiqueta `TRASH` e restaura à Caixa de Entrada mensagens sem vaga que a versão anterior tenha movido. Mantém falhas pendentes. Não usa Gemini, não reanalisa e não abre candidaturas.
- `python scripts/process_inbox.py --show-summary` distingue e-mails confirmados na Lixeira e pendentes.
- `python scripts/process_inbox.py --show-opportunities` lista vagas distintas com decisão, senioridade, pontuação, confiança, motivos e link, permitindo auditar os casos em revisão.
- A trilha do filtro local também persiste o resultado, mas não move a mensagem para a Lixeira, pois a classificação local identifica mensagens que não são oportunidades de emprego.

### Reclassificação do banco já existente
- Registros antigos que não têm `fit_assessment` aparecem como `fit_unassessed`; não são considerados aprovados.
- Executar uma vez após atualizar o código:
  `python scripts/process_inbox.py --reassess-existing-opportunities --reassess-limit 100`.
- Esse comando usa os dados já salvos no SQLite, consulta o Gemini para cada oportunidade ainda não avaliada e atualiza a classificação/fila. Não consulta o Gmail, não abre navegador e não inicia candidaturas.
- Depois, consultar `python scripts/process_inbox.py --show-summary`.

### Estado atualizado das etapas 6 e 7
O dispatcher de `process_pending_applications` foi conectado ao `BrowserUseAgent.apply_to_vacancy`. A execução é explícita por `--apply-pending`, limitada à fila já persistida no SQLite, e não faz parte do timer de monitoramento. Antes de iniciar o navegador, confere aprovação de perfil e bloqueia duplicidades pela URL canônica ou pela combinação exata de empresa + cargo nos históricos legados.



## Correção de escopo da Lixeira — 15/12/2026

- A limpeza da Lixeira é exclusiva para e-mails classificados como oportunidades reais de emprego (`is_job_opportunity = 1`), independentemente de a vaga ser aprovada, rejeitada ou ficar em revisão na triagem de perfil.
- Promoções, newsletters, mensagens pessoais, compras, autenticação e demais mensagens sem vaga devem permanecer fora da Lixeira.
- `trash_status = 'not_required'` representa mensagens novas que não podem ser movidas para a Lixeira; registros não relacionados a vagas encontrados em migrações antigas usam `pending_restore` até a consulta do Gmail. A fila de novas tentativas inclui somente oportunidades.
- `--repair-processed-email-trash` confere oportunidades e restaura à Caixa de Entrada mensagens não relacionadas a vagas que a versão anterior tenha movido para a Lixeira. A restauração só é concluída após confirmar no Gmail a etiqueta `INBOX` e a ausência de `TRASH`.
- Mensagens não identificadas como oportunidades são preservadas por segurança; não são descartadas apenas por terem sido filtradas localmente ou classificadas como não-vaga.


## Execução direta da fila de candidaturas — 15/12/2026

- `python scripts/process_inbox.py --apply-pending --application-limit N` recupera oportunidades já avaliadas que ainda não estejam na fila e executa até N candidaturas aprovadas no SQLite.
- Esse modo não conecta ao Gmail, não busca novas mensagens, não reprocessa e-mails e não chama o Gemini para nova triagem. O executor usa o Gemini e o limitador compartilhado somente durante a navegação/preenchimento da candidatura.
- Somente registros com `fit_assessment.decision = apply` e nível diferente de sênior podem iniciar o navegador.
- A proteção de duplicidade compara URL canônica na fila/históricos e também empresa + cargo nos históricos legados `application_runs` e `application_progress`. Isso protege o registro G4F/Senior quando a oportunidade chega por um URL do LinkedIn.
- O worker marca cada tentativa como `processing` antes de abrir o portal e registra o resultado em `application_queue` e `application_logs`.
- Após interrupção abrupta, o registro vai para `needs_review`; nunca é reenviado automaticamente. `uncertain`, `draft_saved`, `failed` e `needs_review` também não voltam à fila por conta própria.
- A falha técnica de uma candidatura é registrada e o worker tenta a próxima. CAPTCHA/verificação humana pausa o lote imediatamente, sem iniciar outra vaga.
- Falha na inicialização do Chromium é diferente de falha de portal: pausa o lote inteiro e deixa as próximas vagas pendentes. `--retry-browser-startup-failures` reabre somente registros `failed` cujo relatório comprova que o executor não obteve inventário/estado da página ou marca `BROWSER_STARTUP_FAILED: YES`. Não reabre envios ambíguos.
- O envio final está autorizado pelas regras do perfil e pela autorização expressa registrada neste documento. O executor deve enviar uma única vez e confirmar o estado real do portal.
- O comando não deve ser colocado no timer periódico. O comando padrão de monitoramento de e-mails continua sem `--apply`/ `--apply-pending`.


## Correção do ciclo de vida do Chromium — 15/12/2026

- O Chromium iniciado pelo Stagehand é compartilhado com Browser Use via CDP.
- `disconnect()` apenas encerra a conexão Stagehand e não fecha o Chromium local. O worker de limpeza precisa reconectar ao mesmo CDP e chamar `close()` explicitamente antes de terminar o processo proprietário.
- Quando o Stagehand está instalado e a inicialização falha, o erro é exposto; não há fallback silencioso para outro Chromium usando o mesmo perfil.
- O dispatcher pausa o lote ao detectar erro de inicialização, preservando as demais candidaturas em `pending`.
- Para recuperar somente registros cuja falha ocorreu antes de obter estado da página:
  `python scripts/process_inbox.py --retry-browser-startup-failures --application-limit 6`.
- O comando não reabre resultados `uncertain`, envios ambíguos, rascunhos, CAPTCHA ou registros `needs_review`.

## Seleção do Chromium em modo visível — 15/12/2026

- O Stagehand inicia o navegador com `headless=False`; portanto, deve usar o executável completo `chrome` do Chromium, com interface gráfica.
- O binário `chromium_headless_shell` do Playwright não pode ser selecionado nessa configuração. A descoberta automática procura somente os caminhos do Chromium completo.
- Um valor `JOBHUNTER_CHROMIUM_PATH` que aponte para um executável com `headless` no nome é rejeitado; se não houver Chromium completo no cache, o Stagehand pode usar sua resolução padrão em vez de receber um binário incompatível.
- Testes unitários cobrem a seleção do Chromium completo, o cenário em que só existe o shell headless e a rejeição de uma configuração explícita incompatível.
