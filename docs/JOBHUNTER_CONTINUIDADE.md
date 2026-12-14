# JobHunter — Objetivo, regras e continuidade

**Última atualização:** 06/12/2026  
**Finalidade:** preservar o objetivo e o ponto exato de continuidade do projeto entre sessões.

## 1. Objetivo principal

Construir um agente de candidaturas de ponta a ponta, executado localmente no Ubuntu/WSL, sem depender de o ChatGPT permanecer aberto.

O fluxo desejado é:

1. Receber alertas de vagas no Gmail (alertas do Outlook podem ser encaminhados para o Gmail).
2. Identificar e extrair uma ou mais vagas de cada e-mail, seus links e informações.
3. Usar Gemini para analisar cada vaga, comparar com o perfil/CV e decidir se é uma oportunidade compatível.
4. Registrar e controlar cada oportunidade individualmente no SQLite, evitando duplicidades.
5. Abrir o link da vaga no LinkedIn primeiro, validar que o anúncio corresponde à vaga recebida e verificar se continua disponível.
6. Acionar a candidatura no LinkedIn. Se o processo for externo, seguir o link para o portal da empresa (Senior, Gupy, InfoJobs etc.). Se for Easy Apply, preencher no próprio LinkedIn.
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
2. Para perguntas simples e rotineiras, redigir uma resposta curta, profissional, clara e favorável ao candidato, baseada nos fatos conhecidos, sem interromper o usuário por detalhes triviais.
3. Usar experiências reais e competências transferíveis documentadas. Adaptar a linguagem à vaga, sem copiar respostas genéricas inadequadas.
4. Se não houver experiência direta comprovada, não afirmar que existe. Destacar de forma honesta atividades relacionadas, conhecimentos já demonstrados, capacidade de aprendizagem ou interesse em desenvolver a competência.
5. Não inventar empresas, cargos, períodos, formação, certificações, ferramentas dominadas, projetos, resultados, números, métricas ou responsabilidades.
6. Não inventar dados pessoais desconhecidos (por exemplo, endereço, documento, disponibilidade, pretensão já acordada ou datas).
7. Se um campo obrigatório exigir um fato pessoal desconhecido e não houver resposta honesta possível com o perfil disponível, interromper somente aquela candidatura e solicitar a informação necessária. As demais vagas independentes podem continuar.

**A autonomia desejada é autonomia para formular e decidir com bom senso usando informações verdadeiras — não autorização para fabricar qualificações ou fatos pessoais.**

## 4. Dados, currículo e preenchimento

- Priorizar o currículo mais adequado à vaga.
- Preservar campos já preenchidos corretamente com dados equivalentes ao perfil.
- Não reanexar currículo se o arquivo correto já estiver anexado.
- Preencher campos obrigatórios e pular opcionais sempre que possível.
- Não mudar formatos/dados equivalentes sem necessidade.
- Para salário, usar primeiro a remuneração/faixa expressamente informada no anúncio. Se não houver salário, estimar valor justo com base no mercado, responsabilidades, senioridade e modalidade; referências iniciais definidas: R$ 3.000/mês para júnior CLT e R$ 5.000/mês para júnior PJ. Não reduzir a pretensão por desemprego.
- Não inferir atributos pessoais sensíveis.

## 5. Intervenções humanas realmente necessárias

O agente deve minimizar interrupções. Pedir intervenção somente quando realmente necessário, como:

- CAPTCHA ou desafio explícito de verificação humana;
- autenticação, código OTP ou login que não consiga resolver com sessão autorizada;
- campo obrigatório que exige informação pessoal factual desconhecida;
- declaração legal, consentimento ou aceite específico que exija uma decisão pessoal ainda não autorizada.

Uma autorização dada para uma declaração específica de um portal não deve ser generalizada automaticamente para declarações diferentes, marketing, compartilhamento de dados ou outros portais.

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

## 9. Próximos passos — continuar daqui

Não reiniciar o trabalho do zero. Não criar nova candidatura G4F. Prosseguir nesta ordem simples:

1. Verificar o estado atual do repositório (`git status`, `git log`) e confirmar quais alterações do pacote foram instaladas.
2. Ajustar permanentemente no `scripts/apply_g4f.py` o resultado do Senior: reconhecer a presença da vaga na aba `Candidatou-se` com data atual e status `Em andamento` como **candidatura registrada**, diferente de “processo seletivo concluído”. Não classificar somente pelo clique.
3. Testar o reconhecimento com dados/snapshot de texto, sem enviar novamente G4F.
4. Considerar o piloto Senior registrado e não duplicar a candidatura.
5. Depois implementar o próximo fluxo real de ponta a ponta: Gmail → extrair link do alerta → abrir LinkedIn → validar vaga → seguir para portal de destino → adaptar candidatura → verificar resultado → gravar SQLite.
6. Manter simples. Implementar somente o necessário para testar uma vaga real do e-mail até o registro da candidatura.

## 10. Como retomar em uma nova sessão

Ao abrir uma nova conversa, anexar este arquivo e dizer:

> “Vamos continuar o JobHunter a partir deste documento. Leia o estado e siga os próximos passos, mantendo o objetivo simples: receber o e-mail, entrar no LinkedIn, acessar o portal e enviar a candidatura. Não crie soluções temporárias como substituto das correções permanentes.”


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


---

## ATUALIZAÇÃO OFICIAL — 14/12/2026

Esta seção prevalece sobre referências históricas anteriores que descrevem G4F como
empresa padrão, LinkedIn como etapa obrigatória ou confirmação manual por vaga.

### Fluxo e arquitetura confirmados

- O alerta do Gmail é o ponto de entrada; o link original deve ser aberto.
- O link pode levar ao LinkedIn, diretamente a um ATS, ao site da empresa ou a um
  redirecionamento. LinkedIn é frequente, mas não obrigatório.
- A empresa empregadora é extraída dinamicamente da vaga. Senior é apenas uma
  plataforma ATS.
- A implementação possui `BrowserUseAgent` em
  `app/browser/browser_use_agent.py`, usando Browser Use + Gemini e Playwright
  para navegação visual e ações. Não é necessário programar manualmente cada botão
  de cada portal.
- O processamento Gmail → Gemini → SQLite está em `scripts/process_inbox.py`.
  A fila de candidaturas chama o agente quando executada com `--apply`.
- A inspeção read-only de `app/browser/live_navigation.py` é uma ferramenta de
  diagnóstico; não representa o executor de candidaturas.
- O reconhecimento de domínios não equivale a adaptadores especializados nem a
  candidaturas reais validadas.

### Mudanças desta etapa

- Removidas regras de produção que bloqueavam uma vaga por seu identificador G4F.
  Duplicidade deve vir do estado persistido por URL/candidatura, não de nome de empresa.
- O roteamento é genérico para todos os empregadores e plataformas reconhecidas.
- `--apply` é a autorização explícita para processar candidaturas da fila; não existe
  uma segunda confirmação manual obrigatória por ID de e-mail.
- CAPTCHA, OTP/login, informação obrigatória desconhecida e consentimento legal
  continuam exigindo intervenção humana.
- O agente visual é configurado para usar visão durante a candidatura.
- O estado `submitted_confirmed` significa que o portal recebeu a candidatura;
  `registered_in_progress` significa que ela aparece registrada e em andamento.
  Nenhum dos dois significa aprovação no processo seletivo.

### Trabalho ainda não validado

O código foi alterado em uma branch de implementação, mas o ambiente local com
credenciais Gmail, perfil pessoal e sessões autenticadas não está disponível nesta
sessão. Portanto, não há prova nesta etapa de candidatura real enviada pelo agente.
Antes de habilitar `--watch --apply`, executar testes automatizados e uma validação
controlada com uma vaga não duplicada, confirmando o resultado no portal.


### Preparação segura do ambiente local

- `.env.example` contém somente nomes de variáveis e valores vazios/de segurança.
- Copiar para `.env`, preencher as chaves localmente e manter permissões restritas.
- `scripts/doctor.py` faz preflight somente leitura: nunca imprime tokens, dados do
  perfil, cookies ou linhas do SQLite.
- `scripts/setup_browser_session.py` abre o perfil persistente em Chromium para
  autenticação manual. O candidato conclui login, OTP e CAPTCHA diretamente.
- `data/browser-profile/`, `secrets/`, `.env`, `data/profile/`, currículos e
  banco SQLite permanecem locais e ignorados pelo Git.
- O modo headless pode ser configurado por `JOBHUNTER_HEADLESS`; para worker,
  `true` é o padrão. A configuração de sessão manual abre um navegador visível.
