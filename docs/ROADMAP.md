# Roadmap do JobHunter

## Objetivo

Receber alertas de vagas (Outlook encaminhado ao Gmail), analisar oportunidades com
Gemini, acessar o portal correspondente, preencher e enviar candidaturas compatíveis
e registrar o resultado no SQLite.

## Ordem acordada

1. **Senior / G4F:** concluir e validar o piloto já iniciado.
2. **LinkedIn:** próximo portal a implementar e testar; era a primeira prioridade do
   plano original antes do trabalho avançar temporariamente no Senior.
3. **Demais portais:** expandir depois de recuperar/confirmar a lista e sequência
   originais.

## Escopo desta entrega

Esta entrega trabalha somente no executor do piloto Senior (`scripts/apply_g4f.py`).
Ela não declara que a integração Gmail → candidatura está concluída, nem que existe
adaptador funcional para LinkedIn ou para os outros portais.
