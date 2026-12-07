# JobHunter — piloto de candidatura Senior (G4F)

O objetivo do JobHunter é receber alertas de vagas por e-mail, analisá-los com Gemini,
abrir os portais de candidatura e registrar o resultado no SQLite.

## Estado atual

Este pacote prioriza concluir e validar **um portal: Senior (vaga G4F)**.
O executor canônico é `scripts/apply_g4f.py`. O `main.py` ainda é somente um
verificador básico do ambiente; não é o orquestrador do fluxo completo de e-mails.

## Requisitos

- Ubuntu / WSL2
- Python 3.12+
- Dependências de `requirements.txt` instaladas no `.venv`
- `.env` com `GEMINI_API_KEY` ou `GOOGLE_API_KEY` e, opcionalmente, `GEMINI_MODEL`
- Perfil local em `data/profile/profile.json`
- Currículo em `data/resumes/Curriculo_Joao_Victor_Administrativo.pdf`
- Sessão autenticada do portal Senior no perfil de navegador do JobHunter

Os arquivos pessoais, credenciais, banco de dados e perfil do navegador não fazem
parte do pacote de atualização. Mantenha os arquivos locais já existentes.

## Executar o piloto Senior

Na raiz do projeto:

```bash
source .venv/bin/activate
python scripts/apply_g4f.py
```

O executor verifica primeiro se já existe um rascunho da vaga G4F e tenta retomá-lo.
Só inicia uma nova candidatura quando não encontra rascunho nem envio já registrado
para a data atual. Se encontrar o formulário na etapa final 3/3, não chama Gemini
novamente: executa a finalização específica do Senior, trata a pergunta opcional
“Deseja salvar seus dados?” e procura a confirmação na aba `Candidatou-se`.

A declaração específica da G4F “Li e estou ciente com o termo de uso e privacidade”
foi autorizada expressamente pelo usuário para esta candidatura. O executor não deve
marcar outras declarações, consentimentos de marketing ou termos de outros portais.

Se o portal não confirmar o envio, o resultado permanece como não confirmado e o
executor não repete automaticamente o clique final.

## Testes locais

```bash
python -m py_compile scripts/apply_g4f.py
python -m unittest discover -s tests -v
```

`pytest` não é necessário para os testes atuais.

## Próxima ordem do projeto

1. Concluir e validar o adaptador Senior como piloto atual.
2. Implementar e testar o LinkedIn, prioridade original dos portais.
3. Expandir para os demais portais depois de recuperar e confirmar a lista original.
4. Integrar o processo completo Gmail → Gemini → candidatura → SQLite.
