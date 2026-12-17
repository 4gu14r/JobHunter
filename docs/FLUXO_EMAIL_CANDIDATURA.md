# Fluxo de e-mail até candidatura

O ponto de entrada é o e-mail. O JobHunter lê o Gmail, preserva URLs encontrados em texto e atributos HTML `href`, analisa a oportunidade com Gemini e cria um registro separado na fila de candidaturas.

O link original determina o destino. O navegador pode abrir LinkedIn, site da empresa ou qualquer ATS/portal; LinkedIn não é uma etapa obrigatória.

## Executar uma vez

```bash
python scripts/process_inbox.py --apply --max-results 100 --application-limit 1
```

O comando analisa os e-mails novos e tenta no máximo uma candidatura por execução. As demais ficam na fila para execuções seguintes.

## Monitorar continuamente

```bash
python scripts/process_inbox.py --watch --apply --max-results 100 --application-limit 1 --interval 300
```

Cada ciclo processa e-mails novos e tenta uma candidatura por vez.

## Estados

A fila de candidaturas (`application_queue`) é separada da fila de e-mails. Os estados incluem `pending`, `processing`, `registered_in_progress`, `submitted_confirmed`, `needs_intervention`, `draft_saved`, `in_progress`, `uncertain`, `failed` e `needs_review`. `registered_in_progress` significa candidatura já registrada no portal e ainda em andamento, não processo seletivo concluído. A mesma URL não é enviada de novo.

Uma execução interrompida durante uma candidatura não é repetida automaticamente: ela passa para `needs_review`, para evitar envio duplicado. A análise de um e-mail concluída não significa que a candidatura foi enviada.

O agente abre o link original e segue a navegação real, sem presumir que LinkedIn será sempre o destino. Perguntas abertas rotineiras devem ser respondidas com base no perfil e currículo, sem inventar fatos. CAPTCHA, autenticação, dados obrigatórios desconhecidos e declarações legais/consentimentos que exijam participação do candidato geram intervenção.


## Cadastro, autenticação e CAPTCHA

O agente pode criar contas, entrar em contas já existentes e redefinir
senhas utilizando o cofre local e os dados autorizados do perfil. Códigos
de verificação recebidos por e-mail podem ser consultados pelo Gmail em
modo somente leitura.

CAPTCHA e desafios de verificação humana pausam a candidatura sem fechar
o Chromium. Após a resolução manual, o agente continua na mesma sessão.

Termos legais, declarações, consentimentos, autenticação por provedor
externo e dados pessoais desconhecidos continuam exigindo intervenção.
