import json
import unittest
from unittest.mock import patch

from app.ai.vacancy_analyzer import VacancyAnalyzer


PROFILE = {
    "candidate": {
        "full_name": "Nome Privado",
        "primary_email": "private@example.com",
        "phone": "999999999",
    },
    "education": [{"course": "ADS"}],
    "experience": [{"role": "Desenvolvedor", "activities": ["APIs REST"]}],
    "skills": ["Python", "SQL", "JavaScript"],
    "target_roles": ["Desenvolvedor Júnior", "Desenvolvedor Pleno"],
}


class FakeGemini:
    def __init__(self, response):
        self.response = response
        self.prompts = []

    def generate_text(self, prompt):
        self.prompts.append(prompt)
        return json.dumps(self.response, ensure_ascii=False)


class VacancyAnalyzerFitTests(unittest.TestCase):
    def test_email_extraction_and_profile_fit_use_one_gemini_call(self):
        response = {
            "is_job_opportunity": True,
            "confidence": 96,
            "company": "Empresa",
            "position": "Desenvolvedor Backend Pleno",
            "location": "Remoto",
            "salary": None,
            "employment_type": "CLT",
            "requirements": ["Python", "SQL"],
            "benefits": [],
            "application_url": "https://jobs.example.com/123",
            "summary": "Desenvolvimento de APIs.",
            "missing_information": [],
            "fit_assessment": {
                "decision": "apply",
                "match_score": 91,
                "confidence": 0.92,
                "seniority": "pleno",
                "reasons": ["Tecnologias e atividades compatíveis."],
                "matched_skills": ["Python", "SQL"],
                "missing_requirements": [],
            },
        }
        fake = FakeGemini(response)
        with patch("app.ai.vacancy_analyzer.GeminiClient", return_value=fake):
            analyzer = VacancyAnalyzer()
            result = analyzer.analyze_email(
                subject="Vaga backend",
                sender="jobs@example.com",
                body="Acesse https://jobs.example.com/123",
                candidate_profile=PROFILE,
            )

        self.assertEqual(len(fake.prompts), 1)
        self.assertEqual(result["fit_assessment"]["decision"], "apply")
        self.assertIn("Desenvolvedor Pleno", fake.prompts[0])
        self.assertIn("ESTÁGIO/TRAINEE, JÚNIOR e PLENO", fake.prompts[0])
        self.assertNotIn("Estágio/trainee fica fora", fake.prompts[0])
        self.assertIn("Python", fake.prompts[0])
        self.assertNotIn("private@example.com", fake.prompts[0])
        self.assertNotIn("Nome Privado", fake.prompts[0])

    def test_senior_vacancy_is_skipped_even_if_gemini_recommends_apply(self):
        response = {
            "is_job_opportunity": True,
            "confidence": 96,
            "company": "Empresa",
            "position": "Desenvolvedor Sênior",
            "application_url": "https://jobs.example.com/senior",
            "fit_assessment": {
                "decision": "apply",
                "match_score": 98,
                "confidence": 0.99,
                "seniority": "junior",
                "reasons": ["Skills compatíveis."],
                "matched_skills": ["Python"],
                "missing_requirements": [],
            },
        }
        fake = FakeGemini(response)
        with patch("app.ai.vacancy_analyzer.GeminiClient", return_value=fake):
            result = VacancyAnalyzer().analyze_email(
                subject="Vaga",
                sender="jobs@example.com",
                body="Link https://jobs.example.com/senior",
                candidate_profile=PROFILE,
            )
        self.assertEqual(result["fit_assessment"]["decision"], "skip")
        self.assertEqual(result["fit_assessment"]["seniority"], "senior")


if __name__ == "__main__":
    unittest.main()
