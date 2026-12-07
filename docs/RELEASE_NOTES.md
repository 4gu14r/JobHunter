# JobHunter Senior Pilot — correções desta entrega

## Arquivo principal

`scripts/apply_g4f.py` é o executor canônico do piloto G4F no portal Senior.
A cópia aninhada `JobHunter/scripts/apply_g4f.py` foi removida para evitar que duas
versões diferentes fossem confundidas. `scripts/continue_g4f.py` agora encaminha
para o executor canônico, em vez de executar um fluxo parcial antigo.

## Correções

- Verifica a área Candidaturas e procura um rascunho G4F antes de criar uma nova inscrição.
- Retoma o rascunho existente por `Continuar candidatura`.
- Reconhece a etapa 3/3 sem presumir que um clique equivale a envio.
- Mantém Browser Use + Gemini nas etapas de formulário que ainda precisam de preenchimento.
- Na finalização, marca apenas a caixa específica da declaração G4F autorizada pelo usuário.
- Identifica o controle `Concluir` pelo texto visível com seletores de fallback.
- Trata a janela opcional `Deseja salvar seus dados?` escolhendo `Não salvar`.
- Confirma o resultado consultando a aba `Candidatou-se` e procurando o registro da data atual.
- Se não houver confirmação, registra o resultado como não confirmado e não repete o envio.

## Validação feita nesta preparação

- `python -m py_compile scripts/apply_g4f.py scripts/continue_g4f.py`: aprovado.
- `python -m unittest discover -s tests -v`: 14 testes aprovados.
- Não foi possível executar o Chromium autenticado nem confirmar a submissão real a partir deste ambiente.

## Arquivos locais preservados

O pacote não inclui nem substitui `.env`, `data/profile/profile.json`, currículos,
`data/browser-profile`, banco SQLite, tokens OAuth ou outros dados pessoais. A extração
sobre o projeto existente preserva esses arquivos locais.

## Escopo

Esta entrega finaliza o fluxo do piloto Senior/G4F. O processamento Gmail → Gemini →
seleção automática de vaga ainda não está ligado ao executor de candidaturas. LinkedIn
e os demais portais continuam como etapas posteriores do roadmap.
