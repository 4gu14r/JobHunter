# Portais do JobHunter

## Piloto atual

- **Senior (Portal de Talentos):** G4F — Assistente Técnico Administrativo.
  Estado: adaptador piloto em correção/validação.

## Próximo portal

- **LinkedIn:** prioridade seguinte, conforme o plano original.
  Estado: ainda não implementado neste pacote.

## Outros nomes reconhecidos pelo classificador de e-mails

O arquivo `app/email/classifier.py` reconhece referências aos seguintes serviços.
Isso significa apenas que podem ser identificados em alertas; não significa que já
existam adaptadores de candidatura funcionais.

- Gupy
- InfoJobs
- Catho
- Vagas.com
- Indeed
- Sólides
- Workday
- Greenhouse
- Lever
- Empregare

A ordem exata original dos demais portais ainda precisa ser recuperada antes de
definir a sequência completa de implementação.


## Adaptador universal ATS e Empregare

- `app/applications/universal_ats_adapter.py` fornece orientações comuns para ATSs desconhecidos e regras específicas para o Empregare.
- O domínio `empregare.com` é reconhecido com validação de host estrita, rejeitando domínios parecidos.
- As rotas `/pt-br/vagas`, `/pt-br/entrar` e `/pt-br/login` são tratadas como páginas genéricas/intermediárias, não como confirmação de vaga.
- Quando o alerta chega a uma página genérica, a busca deve usar cargo + empresa (+ localidade quando disponível), validar uma correspondência inequívoca e nunca pesquisar apenas pelo nome da empresa.
- O destino real e a URL completa da página são reportados na descoberta; as orientações são recalculadas antes da autenticação e do preenchimento.
- Falha para identificar inequivocamente a vaga bloqueia somente aquela candidatura e permite que a fila continue, sem intervenção do usuário.
- O fluxo Sicoob/Empregare ainda precisa ser reproduzido no Chromium autenticado para validar busca, login/recuperação e formulário.
