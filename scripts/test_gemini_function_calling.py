from __future__ import annotations

from app.ai.gemini_agent import GeminiAgent


def main() -> None:
    print("=== TESTE DE FUNCTION CALLING DO JOBHUNTER ===")
    print("Inicializando agente Gemini...")

    agent = GeminiAgent()

    prompt = """
Você está testando o agente local JobHunter.

Obrigatoriamente, utilize a ferramenta
consultar_status_jobhunter para consultar o projeto real.

Depois da execução da ferramenta:
1. Informe quais componentes foram encontrados.
2. Informe a versão do Python.
3. Informe o modelo Gemini configurado.
4. Explique brevemente que a ferramenta foi executada
   pelo Python local, não por um servidor remoto.

Não invente informações. Utilize os dados retornados
pela ferramenta.
"""

    print("Enviando solicitação ao Gemini...")
    answer = agent.run(prompt)

    print()
    print("=== RESPOSTA DO GEMINI ===")
    print(answer)

    print()
    print("=== VERIFICAÇÃO LOCAL ===")
    print(f"Chamadas de ferramentas executadas: {agent.last_tool_calls}")

    if agent.last_tool_calls < 1:
        raise RuntimeError(
            "O Gemini respondeu sem executar a ferramenta local."
        )

    print("SUCESSO: o Gemini executou uma função Python local.")


if __name__ == "__main__":
    main()
