# Roadmap do JobHunter

## Objetivo

Receber alertas de vagas, analisar oportunidades, navegar a partir do link original
com um agente de IA, enviar candidaturas verdadeiras quando elegíveis e registrar
resultados verificáveis no SQLite.

## Arquitetura desejada

- Gmail: fonte de alertas.
- Gemini: análise de e-mails e oportunidades.
- Browser Use: agente inteligente que observa cada página, decide e executa a próxima ação.
- Playwright: navegador e sessão persistente usados pelo agente.
- SQLite: filas, identidade e estado de cada candidatura.

O agente não deve depender de seletores ou coordenadas programados para cada botão.
Adaptadores específicos são complementares, não requisito para toda plataforma.

## Situação do código

1. Gmail, análise Gemini e filas SQLite existem.
2. O agente Browser Use genérico e a seleção de currículo existem.
3. O comando `--apply` aciona o agente para a fila, sem confirmação manual por vaga.
4. Proteções de duplicidade e estados de retomada existem, mas precisam de validação
   contra URLs equivalentes e históricos de cada plataforma.
5. O fluxo completo com sessão real ainda precisa ser testado nos principais caminhos:
   LinkedIn Easy Apply, LinkedIn com candidatura externa, ATS acessado diretamente
   pelo alerta e redirecionamentos para portais ainda desconhecidos.

## Próximas etapas

1. Validar o agente visual com sessão autenticada do navegador, sem submeter vagas
   históricas ou duplicadas.
2. Testar LinkedIn Easy Apply com uma vaga de teste elegível, incluindo todas as etapas,
   perguntas e anexos.
3. Testar link do LinkedIn que redireciona para um ATS externo.
4. Testar links que vão diretamente a um ATS sem passar pelo LinkedIn.
5. Expandir fixtures e tratamento específico para Gupy, Senior, InfoJobs, Catho,
   Vagas.com, Indeed, Sólides, Workday, Greenhouse, Lever e outros portais recuperados
   da lista histórica.
6. Confirmar que cada envio gera evidência verificável e estado correto no SQLite.
7. Fazer o worker contínuo retomar somente estados seguros e nunca repetir envio
   ambíguo ou interrompido.

## Critério de conclusão

Não declarar um portal concluído por reconhecimento de domínio, compilação ou testes
unitários. Exigir teste de navegação, preenchimento, envio controlado e confirmação
no próprio portal, além de persistência correta no SQLite.
