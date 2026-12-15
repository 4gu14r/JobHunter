# Roadmap do JobHunter

**Atualizado em:** 14/12/2026  
**Objetivo:** concluir um agente de candidaturas ponta a ponta, com execução local e custo recorrente de ferramentas igual a zero sempre que possível.

## 1. Objetivo do produto

O JobHunter começa pelos alertas recebidos no Gmail, extrai o link original da oportunidade e segue o caminho real de candidatura. O destino pode ser LinkedIn, site da empresa ou qualquer ATS/portal. LinkedIn não é uma etapa obrigatória.

Fluxo esperado:

`Gmail → extração do link → análise da vaga → navegação dinâmica → identificação da página/portal → login ou cadastro quando autorizado → candidatura → verificação do resultado → SQLite`

O agente deve trabalhar com autonomia, mas sem inventar fatos pessoais ou profissionais, sem aceitar termos legais pelo candidato e sem tentar contornar CAPTCHA ou OTP.

## 2. Estado verificado no GitHub em 14/12/2026

O `main` estava no commit `1b07e165877101ca662d23dc8ea07aef9192b63c` (correção de claim atômico da fila de e-mails).

Já existem no repositório:

- Leitura de alertas do Gmail e análise/classificação das oportunidades.
- Separação entre fila de e-mails e `application_queue` no SQLite.
- Extração e canonicalização do link original, sem presumir LinkedIn.
- Navegação/inspeção com Browser Use e Playwright.
- Roteamento inicial de portais e LinkedIn.
- Proteção contra candidaturas duplicadas e contra reenvio após execução interrompida.
- Claim atômico da fila para evitar duas execuções processarem a mesma mensagem.
- Reconhecimento de `registered_in_progress` para candidatura que aparece como “Candidatou-se / Em andamento” no Senior.
- Ferramentas determinísticas para comparar campos, preservar currículo já anexado e formatar datas de experiência.

Limitações confirmadas na versão publicada:

- `app/browser/browser_use_agent.py` ainda orienta parar ao encontrar login/senha; a autorização do usuário para entrar/criar conta com credenciais próprias ainda precisa ser implementada nesse fluxo.
- `app/applications/browser_tools.py` ainda oferece somente comparação de campos, decisão de currículo e formatação de datas. Não há ainda classificador completo de finalidade de página/formulário.
- `app/security/credential_vault.py` não existe no `main` publicado nesta revisão. Caso exista no WSL como alteração local ou arquivo não commitado, deve ser preservado e auditado antes de qualquer implementação equivalente.
- O estado de vaga encerrada ainda precisa ser verificado e persistido de forma explícita.
- A existência do fluxo de intake e do agente navegador não equivale a uma validação end-to-end de todas as plataformas.

Antes de qualquer alteração, comparar o estado local com o remoto. Não fazer `git pull`, reset ou limpeza às cegas: o ambiente local já teve alterações não commitadas e arquivos não rastreados.

## 3. Regra de custo — prioridade máxima

A implementação deve aproveitar o que já existe e evitar serviços, assinaturas ou dependências novas.

- Executar navegador, Browser Use, Playwright e SQLite localmente no Ubuntu/WSL.
- Continuar com Gemini somente dentro da cota gratuita disponível no projeto Google.
- Não habilitar faturamento, não adicionar cartão e não configurar fallback para modelo/API pagos.
- Ao atingir limite de cota (por exemplo, HTTP 429), aguardar dentro de uma política limitada e, se a cota continuar indisponível, pausar preservando a fila e o estado. Não trocar automaticamente para um serviço pago.
- Não usar Ollama nem exigir modelo local pesado.
- Não contratar Browser Use Cloud, hospedagem, proxy ou outro serviço.
- Não adicionar dependências sem necessidade comprovada. Preferir a biblioteca padrão e as dependências já instaladas; `cryptography` já consta no `requirements.txt`.
- O código pode impedir fallback e não configurar faturamento, mas a garantia de ausência de cobrança também depende de o projeto Google usado pela chave não ter faturamento vinculado. Isso deve ser conferido nas configurações da conta antes de executar em escala.

## 4. Plano de implementação

### Etapa 0 — reconciliar o código existente

- Conferir branch, `git status`, `git log` e diffs locais/remotos.
- Preservar todos os arquivos modificados, untracked, segredos, perfil, currículos, banco, tokens OAuth e sessão do navegador.
- Não substituir uma implementação local existente sem entender sua finalidade.
- Cada correção permanente deve ter testes e commit próprio; não publicar código sem validação.

### Etapa 1 — cofre de credenciais e desbloqueio por execução

- Implementar ou revisar o cofre usando dependências que o projeto já possui.
- Solicitar a chave-mestra uma única vez por execução do worker, não uma vez por portal, vaga ou tentativa de login.
- Manter a chave descriptografada somente em memória enquanto o processo estiver ativo.
- Armazenar as credenciais do portal criptografadas; nunca gravar chave-mestra ou senha em texto puro, log, relatório ou SQLite de candidaturas.
- Não fazer a chave-mestra aparecer repetidamente durante o mesmo lote.
- Se o processo terminar, exigir novo desbloqueio na próxima execução. Não persistir a chave-mestra em texto puro para evitar prompts.

### Etapa 2 — normalização local do perfil

Resolver com Python, sem chamadas ao Gemini, os casos determinísticos:

- Derivar primeiro nome e sobrenome a partir do nome completo, sem substituir o dado original.
- Normalizar aliases de estado/localidade, incluindo `DF`, `Distrito Federal` e `Federal District`.
- Normalizar formatos de telefone e datas somente quando não houver perda de informação.
- Reutilizar campos já equivalentes e não alterar dados corretos do portal.

### Etapa 3 — classificar página, formulário e disponibilidade da vaga

Antes de preencher, classificar a página como uma destas possibilidades:

- busca/pesquisa de vagas;
- descrição/detalhes da vaga;
- login;
- cadastro de candidato;
- recuperação de senha;
- formulário de candidatura;
- confirmação/histórico de candidatura;
- vaga encerrada/indisponível;
- página sem relação ou ainda não identificada.

Verificar evidências explícitas de vaga encerrada antes de iniciar o preenchimento. Quando houver evidência suficiente, registrar o estado encerrado e não insistir no formulário. Definir e testar o estado persistido apropriado no SQLite sem confundi-lo com falha técnica.

### Etapa 4 — login e cadastro autorizados

- Usar credenciais já salvas no cofre para entrar.
- Quando necessário, criar conta ou iniciar recuperação de senha com dados já disponíveis e autorizados.
- Não parar apenas porque apareceu uma tela de login ou cadastro.
- Solicitar intervenção humana para CAPTCHA, OTP/verificação humana, aceite ou declaração legal, e informação obrigatória factual desconhecida.
- Não ler nem usar códigos OTP automaticamente, inclusive por e-mail.
- Não inventar dados para concluir cadastro.

### Etapa 5 — ciclo de raciocínio econômico

Organizar o agente no ciclo:

`observar → classificar → planejar → executar → verificar → observar novamente`

- Usar regras Python para tarefas determinísticas.
- Chamar Gemini quando a página, a pergunta ou a decisão realmente exigir interpretação semântica.
- Enviar somente o contexto necessário; não repetir todo o perfil em cada interação se não for necessário.
- Após cada ação importante, observar novamente a página e validar o resultado.
- Não considerar um clique como prova de envio.
- Não repetir envio com resultado ambíguo; consultar primeiro o histórico do portal.

### Etapa 6 — testes sem candidaturas reais

- Testar normalização de nomes e localidades com testes unitários.
- Testar o cofre: criptografia, isolamento, desbloqueio único por processo e ausência de segredos em logs.
- Criar páginas/fixtures simuladas para busca, login, cadastro, formulário de candidatura e vaga encerrada.
- Reproduzir os problemas observados na EY e no Empregare com inspeção/navegação sem submissão.
- Testar estados e retomada da fila no SQLite.
- Não reenviar a candidatura G4F/Senior já registrada.
- Só realizar nova candidatura real quando a vaga estiver explicitamente selecionada e as proteções tiverem passado nos testes.

## 5. Critérios de conclusão

Uma etapa só estará concluída quando:

1. A alteração permanente estiver no repositório.
2. Testes automatizados relevantes passarem.
3. O comportamento tiver sido verificado sem enviar candidaturas indevidas.
4. O status registrado no SQLite corresponder à evidência observada no portal.
5. Não houver nova cobrança, serviço pago, segredo exposto ou perda de dados locais.

## 6. Próxima ação

Começar pela Etapa 0: auditar/reconciliar o estado local do WSL com este `main`, preservando as alterações locais. Depois implementar o desbloqueio do cofre sem prompts repetidos. Não iniciar uma refatoração ampla nem adicionar serviços pagos.
