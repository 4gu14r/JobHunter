# Plataformas de recrutamento do JobHunter

## Princípio de navegação

A entrada é sempre o link original do alerta recebido no Gmail. Esse link pode abrir
o LinkedIn, o portal da empresa ou diretamente uma plataforma ATS. O agente observa
a página e seus redirecionamentos para identificar o destino real; não existe uma
plataforma intermediária obrigatória.

## Domínios já reconhecidos pelo registro

A implementação atual identifica os seguintes serviços por domínio:

- LinkedIn
- Senior (Portal de Talentos)
- Gupy
- InfoJobs
- Catho
- Vagas.com
- Indeed
- Sólides
- Workday
- Greenhouse
- Lever

Esta é a lista que já aparece no código e na documentação disponível. Ela não deve
ser tratada como a lista original completa ou como uma ordem definitiva. A relação
histórica completa ainda precisa ser recuperada de fontes anteriores do projeto.

## Estado real de implementação

- **Agente universal:** existe em `app/browser/browser_use_agent.py`. Usa Browser Use
  com Gemini para observar a página e conduzir ações de navegação e formulário.
- **Playwright:** fornece o navegador local e o perfil persistente de sessão.
- **LinkedIn:** classificação de Easy Apply e candidatura externa existe. O fluxo
  completo precisa de validação com uma sessão autenticada e formulários reais.
- **Senior:** domínio reconhecido. Não tratar Senior como empresa empregadora. A
  empresa deve ser lida da vaga. O executor antigo específico de um piloto histórico
  não representa um adaptador genérico.
- **Demais plataformas:** domínio reconhecido quando consta na lista, mas isso não
  comprova um adaptador dedicado ou sucesso de candidatura. O agente universal tenta
  navegar dinamicamente e precisa de validação individual.

## Como adicionar suporte dedicado

Um adaptador específico só deve ser criado quando o comportamento do portal exigir
tratamento determinístico que o agente universal não consiga executar com segurança
ou consistência. O adaptador deve continuar recebendo a vaga e a empresa dinamicamente,
preservar dados já preenchidos, pular opcionais e verificar o estado no próprio portal.
