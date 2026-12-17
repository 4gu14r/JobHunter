import unittest
from unittest.mock import Mock

from app.ai.thinking_agent import ThinkingAgent


class ThinkingAgentCandidateContextTests(unittest.TestCase):
    def test_candidate_identity_and_location_are_sent_to_thinker(self):
        gemini = Mock()
        gemini.generate_text.return_value = (
            '{"stage":"after_executor_step","action":"continue_same_application",'
            '"original_url":"https://jobs.example.com/vaga/123",'
            '"reason":"A vaga continua aberta.", "evidence":"",'
            '"max_navigation_hops":0,'
            '"next_step":"Inspecionar as opções do campo de cidade."}'
        )
        agent = ThinkingAgent(gemini=gemini)
        agent.plan_next_step(
            original_url="https://jobs.example.com/vaga/123",
            vacancy={"company": "Empresa", "position": "Analista"},
            stage="after_executor_step",
            observation="A página mostra o campo Cidade.",
            candidate_context={
                "name": {
                    "first_name": "João Vitor",
                    "last_name": "Aguiar Copes",
                    "full_name": "João Vitor Aguiar Copes",
                },
                "city": "Brasília",
                "state": "Distrito Federal",
                "country": "Brasil",
            },
        )
        prompt = gemini.generate_text.call_args.args[0]
        self.assertIn("João Vitor", prompt)
        self.assertIn("Aguiar Copes", prompt)
        self.assertIn("Brasília", prompt)
        self.assertIn("Distrito Federal", prompt)


if __name__ == "__main__":
    unittest.main()
