import unittest

from app.applications.platform_registry import identify_portal
from app.applications.universal_ats_adapter import (
    EmpregareAdapter,
    build_universal_ats_guidance,
    is_empregare_generic_landing,
    is_empregare_vacancy_detail,
)


class UniversalATSAdapterTests(unittest.TestCase):
    def test_empregare_domain_is_recognized(self):
        self.assertEqual(
            identify_portal("https://www.empregare.com/pt-br/vagas/123"),
            "empregare",
        )

    def test_empregare_lookalike_domain_is_not_trusted(self):
        self.assertEqual(
            identify_portal("https://empregare.com.attacker.example/vagas"),
            "unknown",
        )

    def test_generic_routes_are_not_vacancy_details(self):
        for url in (
            "https://www.empregare.com",
            "https://www.empregare.com/pt-br/vagas",
            "https://www.empregare.com/pt-br/entrar",
            "https://www.empregare.com/pt-br/login?ReturnUrl=%2Fpt-br",
        ):
            with self.subTest(url=url):
                self.assertTrue(is_empregare_generic_landing(url))
                self.assertFalse(is_empregare_vacancy_detail(url))

    def test_vacancy_detail_is_preserved(self):
        url = "https://www.empregare.com/pt-br/vagas/analista-de-sistemas/12345"
        self.assertTrue(is_empregare_vacancy_detail(url))
        self.assertFalse(is_empregare_generic_landing(url))
        guidance = EmpregareAdapter.guidance(
            url,
            {"company": "Sicoob", "position": "Analista de Sistemas"},
        )
        self.assertIn("Preserve e siga esse link", guidance)
        self.assertNotIn("busca exata", guidance)

    def test_generic_search_requires_exact_job_identity(self):
        guidance = EmpregareAdapter.guidance(
            "https://www.empregare.com",
            {
                "company": "Sicoob",
                "position": "Analista de Sistemas",
                "location": "Brasília/DF",
            },
        )
        self.assertIn("Analista de Sistemas Sicoob Brasília/DF", guidance)
        self.assertIn("Não pesquise apenas a empresa", guidance)
        self.assertIn("correspondência", guidance)
        self.assertIn("continue a fila", guidance)

    def test_missing_job_identity_fails_only_this_application(self):
        guidance = EmpregareAdapter.guidance(
            "https://www.empregare.com/pt-br/vagas",
            {"company": "Sicoob"},
        )
        self.assertIn("faltam cargo ou empresa", guidance)
        self.assertIn("continue a fila", guidance)
        self.assertNotIn("solicite intervenção", guidance)

    def test_universal_guidance_includes_empregare_redirect_rules(self):
        guidance = build_universal_ats_guidance(
            original_url="https://jobs.example.com/redirect/abc",
            vacancy={"company": "Sicoob", "position": "Analista de Sistemas"},
        )
        self.assertIn("ADAPTADOR UNIVERSAL ATS", guidance)
        self.assertIn("SE O REDIRECIONAMENTO CHEGAR AO EMPREGARE", guidance)
        self.assertIn("Analista de Sistemas Sicoob", guidance)
        self.assertIn("marketing e compartilhamento", guidance.lower())


if __name__ == "__main__":
    unittest.main()
