# Notas técnicas do piloto Senior

- Browser Use 1.x usa `keep_alive=True` para manter o Chromium após `Agent.run()`.
- O executor utiliza Playwright via CDP na mesma sessão para validar estado, campos,
  controles finais e histórico de candidatura.
- O estado 3/3, sozinho, não prova que a inscrição foi enviada.
- O portal pode exibir a pergunta opcional “Deseja salvar seus dados?” após `Concluir`;
  o executor escolhe “Não salvar” e confirma em `Candidatou-se`.
- O rascunho existente deve ser retomado antes de qualquer nova candidatura.
