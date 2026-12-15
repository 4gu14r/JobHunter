import unittest

from app.applications.profile_matcher import (
    classify_position_seniority,
    normalize_fit_assessment,
    professional_profile_for_assessment,
)


PROFILE = {
    "candidate": {
        "full_name": "Nome Privado",
        "primary_email": "private@example.com",
        "phone": "999999999",
        "location": {"city": "Brasília"},
    },
    "education": [{"course": "Análise e Desenvolvimento de Sistemas"}],
    "experience": [{"role": "Desenvolvedor", "activities": ["APIs", "manutenção"]}],
    "skills": ["Python", "JavaScript", "SQL", "Excel avançado"],
    "certifications": [],
    "languages": ["Português"],
    "target_roles": ["Desenvolvedor Júnior", "Desenvolvedor Pleno", "Analista Administrativo"],
    "salary_preferences": {"clt_monthly_minimum": 3000},
}

GOOD_ASSESSMENT = {
    "decision": "apply",
    "match_score": 90,
    "confidence": 0.92,
    "seniority": "pleno",
    "reasons": ["Tecnologias e responsabilidades compatíveis."],
    "matched_skills": ["Python", "SQL"],
    "missing_requirements": [],
}


class ProfileMatcherTests(unittest.TestCase):
    def test_accepts_junior_vacancies(self):
        result = normalize_fit_assessment(
            {"position": "Desenvolvedor Python Júnior"},
            PROFILE,
            {**GOOD_ASSESSMENT, "seniority": "junior"},
        )
        self.assertEqual(result["decision"], "apply")
        self.assertEqual(result["seniority"], "junior")

    def test_accepts_pleno_vacancies(self):
        result = normalize_fit_assessment(
            {"position": "Desenvolvedor Backend Pleno"},
            PROFILE,
            GOOD_ASSESSMENT,
        )
        self.assertEqual(result["decision"], "apply")
        self.assertEqual(result["seniority"], "pleno")

    def test_senior_title_is_hard_block_even_if_model_says_apply(self):
        result = normalize_fit_assessment(
            {"position": "Senior Software Engineer"},
            PROFILE,
            {**GOOD_ASSESSMENT, "seniority": "junior"},
        )
        self.assertEqual(result["decision"], "skip")
        self.assertEqual(result["seniority"], "senior")
        self.assertTrue(any("sênior" in reason.lower() for reason in result["reasons"]))

    def test_accepts_trainee_vacancies(self):
        result = normalize_fit_assessment(
            {"position": "Desenvolvedor Trainee"},
            PROFILE,
            {**GOOD_ASSESSMENT, "seniority": "trainee"},
        )
        self.assertEqual(result["decision"], "apply")
        self.assertEqual(result["seniority"], "trainee")
        self.assertEqual(result["policy"], "trainee_junior_pleno")

    def test_accepts_internship_vacancies(self):
        result = normalize_fit_assessment(
            {"position": "Estagiário de TI"},
            PROFILE,
            {**GOOD_ASSESSMENT, "seniority": "trainee"},
        )
        self.assertEqual(result["decision"], "apply")
        self.assertEqual(result["seniority"], "trainee")

    def test_model_senior_classification_is_also_blocked(self):
        result = normalize_fit_assessment(
            {"position": "Engenheiro de Software"},
            PROFILE,
            {**GOOD_ASSESSMENT, "seniority": "senior"},
        )
        self.assertEqual(result["decision"], "skip")
        self.assertEqual(result["seniority"], "senior")

    def test_unknown_seniority_is_not_automatically_approved(self):
        result = normalize_fit_assessment(
            {"position": "Analista de Sistemas"},
            PROFILE,
            {**GOOD_ASSESSMENT, "seniority": "unknown"},
        )
        self.assertEqual(result["decision"], "review")

    def test_accented_senior_alias_is_blocked(self):
        result = normalize_fit_assessment(
            {"position": "Engenheiro de Software"},
            PROFILE,
            {**GOOD_ASSESSMENT, "seniority": "Sênior"},
        )
        self.assertEqual(result["decision"], "skip")
        self.assertEqual(result["seniority"], "senior")

    def test_low_confidence_never_auto_approves(self):
        result = normalize_fit_assessment(
            {"position": "Desenvolvedor"},
            PROFILE,
            {**GOOD_ASSESSMENT, "match_score": 82, "confidence": 0.4},
        )
        self.assertEqual(result["decision"], "review")

    def test_missing_profile_does_not_approve_non_senior_role(self):
        result = normalize_fit_assessment(
            {"position": "Desenvolvedor Pleno"},
            None,
            GOOD_ASSESSMENT,
        )
        self.assertEqual(result["decision"], "review")

    def test_senior_role_is_rejected_even_without_profile(self):
        result = normalize_fit_assessment(
            {"position": "Analista de Dados Sr."},
            None,
            GOOD_ASSESSMENT,
        )
        self.assertEqual(result["decision"], "skip")
        self.assertEqual(result["seniority"], "senior")

    def test_senior_ats_brand_does_not_make_role_senior(self):
        self.assertEqual(
            classify_position_seniority("Assistente Técnico Administrativo"),
            "unknown",
        )

    def test_professional_profile_excludes_personal_contact_data(self):
        safe = professional_profile_for_assessment(PROFILE)
        encoded = str(safe)
        self.assertIn("Python", encoded)
        self.assertIn("Análise e Desenvolvimento", encoded)
        self.assertIn("clt_monthly_minimum", encoded)
        self.assertNotIn("Nome Privado", encoded)
        self.assertNotIn("private@example.com", encoded)
        self.assertNotIn("999999999", encoded)
        self.assertNotIn("Brasília", encoded)


if __name__ == "__main__":
    unittest.main()
