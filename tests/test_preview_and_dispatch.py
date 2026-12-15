import tempfile
import unittest
from pathlib import Path

from app.applications.preview import describe_next, format_preview
from app.database.repository import JobHunterRepository
from app.platforms.dispatch import route_linkedin_page

G4F = (
    "https://g4f.portaldetalentos.senior.com.br/"
    "vacancy/73d73f62-91e4-45ad-8d2e-0851826d96ea"
)
PAGE = "https://www.linkedin.com/jobs/view/99887766/"


class PreviewTests(unittest.TestCase):
    def test_preview_names_vacancy_and_does_not_submit(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = JobHunterRepository(Path(folder) / "t.sqlite3")
            message = {"id": "email-g4f", "subject": "vaga", "sender": "a", "date": "d"}
            repo.enqueue([message])
            repo.mark_processing("email-g4f")
            repo.complete(message, {
                "is_job_opportunity": True,
            "fit_assessment": {
                "decision": "apply",
                "match_score": 90,
                "confidence": 0.95,
                "seniority": "pleno",
                "reasons": ["Compatível com o perfil de teste."],
                "matched_skills": ["Python"],
                "missing_requirements": [],
            },
                "company": "G4F",
                "position": "Assistente Técnico Administrativo",
                "application_url": G4F,
            })
            preview = describe_next(repo)
            text = format_preview(preview)
            self.assertIn("email-g4f", text)
            self.assertIn("G4F", text)
            self.assertIn("Assistente Técnico Administrativo", text)
            self.assertIn(G4F, text)
            self.assertIn("Portal: senior", text)
            self.assertIn("Enviaria candidatura agora: não", text)
            self.assertIn("registrada em 06/12/2026", text)
            self.assertEqual(preview["action"], "skip_duplicate")
            self.assertFalse(preview["will_open_browser"])
            self.assertFalse(preview["will_submit"])
            self.assertEqual(repo.application_stats(), {"pending": 1})


class DispatchTests(unittest.TestCase):
    def test_external_senior_uses_senior_adapter(self):
        html = f'''
        <p>Candidatura externa</p>
        <a href="{G4F}">Candidatar-se no site da empresa</a>
        '''
        routed = route_linkedin_page(PAGE, html)
        self.assertEqual(routed["adapter"], "senior")
        self.assertEqual(routed["destination_portal"], "senior")
        self.assertEqual(routed["destination_url"], G4F)
        self.assertEqual(routed["ready_to_submit"], "false")

    def test_easy_apply_stays_on_linkedin(self):
        routed = route_linkedin_page(PAGE, "<button>Easy Apply</button>")
        self.assertEqual(routed["adapter"], "linkedin_easy_apply")
        self.assertEqual(routed["destination_portal"], "linkedin")
        self.assertEqual(routed["ready_to_submit"], "false")

    def test_external_without_href_does_not_guess_senior(self):
        routed = route_linkedin_page(PAGE, "<p>Candidatura externa</p>")
        self.assertEqual(routed["adapter"], "none")
        self.assertNotEqual(routed["destination_portal"], "senior")


if __name__ == "__main__":
    unittest.main()
