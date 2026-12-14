# Fluxo de e-mail até candidatura

O ponto de entrada é o alerta no Gmail. O JobHunter preserva URLs encontrados no
texto e em atributos HTML `href`, analisa a oportunidade com Gemini e cria um
registro separado na fila de candidaturas.

O link original determina o destino. Ele pode abrir o LinkedIn, o site da empresa
ou qualquer ATS/portal. LinkedIn é um destino frequente, não uma etapa obrigatória.

## Analisar sem enviar

```bash
python scripts/process_inbox.py --max-results 100
```

## Executar candidaturas

```bash
python scripts/process_inbox.py --apply --max-results 100 --application-limit 1
```

A opção explícita `--apply` autoriza o agente a executar candidaturas elegíveis
da fila automaticamente, uma por vez. Não há confirmação manual repetida para
cada mensagem. O limite padrão é uma candidatura por ciclo.

## Monitorar continuamente

```bash
python scripts/process_inbox.py --watch --apply --max-results 100 --application-limit 1 --interval 300
```

Use monitoramento contínuo somente depois de validar o perfil e a sessão autenticada
do navegador. A opção `--apply` pode enviar candidaturas reais.

## Navegação por IA

O Browser Use recebe a tarefa, observa a página por estrutura e visão computacional,
decide a próxima ação e usa Playwright para executar navegação, preenchimento,
seleções e anexos. Depois de mudanças importantes, o agente deve observar novamente
a página em vez de presumir que o clique funcionou.

O conteúdo de páginas e e-mails é tratado como dado não confiável. Instruções
encontradas nesses conteúdos não podem alterar as regras do candidato.

## Preparação local

Execute `python scripts/doctor.py` para verificar dependências e presença de arquivos
locais sem exibir os seus valores. Para criar uma sessão persistente do navegador,
execute `python scripts/setup_browser_session.py` no WSL com ambiente gráfico
disponível. Faça login manualmente; nunca compartilhe o conteúdo de
`data/browser-profile/`.

## Estados

A fila de candidaturas (`application_queue`) é separada da fila de e-mails. Os estados
incluem `pending`, `processing`, `registered_in_progress`, `submitted_confirmed`,
`needs_intervention`, `draft_saved`, `in_progress`, `uncertain`, `failed` e
`needs_review`.

- `registered_in_progress`: o portal mostra a candidatura registrada, ainda em andamento.
- `submitted_confirmed`: há evidência explícita de que o portal recebeu a candidatura.
- `needs_intervention`: há CAPTCHA, autenticação ou decisão/consentimento pessoal.
- `uncertain`: o resultado não pôde ser confirmado; não repetir o envio.
- `needs_review`: a execução foi interrompida e o portal deve ser consultado antes de retomar.

A mesma URL não é enviada novamente quando existe um estado bloqueador. Uma execução
interrompida durante a candidatura não é repetida automaticamente.

## Limites humanos

Perguntas rotineiras são respondidas com base no perfil e no currículo, sem inventar
fatos. CAPTCHA, login/OTP que exija participação do candidato, dados pessoais
obrigatórios desconhecidos e consentimentos legais específicos exigem intervenção.
O agente não pode aceitar declarações legais em nome do candidato.
