import tempfile
import unittest
from pathlib import Path

from app.applications.routing import decide_application, linkedin_apply_mode
from app.database.repository import JobHunterRepository
from app.email.links import choose_application_url

G4F = (
    "https://g4f.portaldetalentos.senior.com.br/"
    "vacancy/73d73f62-91e4-45ad-8d2e-0851826d96ea"
)
LINKEDIN = "https://www.linkedin.com/jobs/view/99887766/"


class LinkChoiceTests(unittest.TestCase):
    def test_rejects_invented_url_and_skips_unsubscribe(self):
        body = f"Veja a vaga {LINKEDIN}\nDescadastre-se https://x.com/unsubscribe"
        chosen = choose_application_url(
            "https://evil.example/invented",
            [{"url": "https://jobs.example/unsub", "text": "unsubscribe"}],
            body,
        )
        self.assertEqual(chosen, LINKEDIN)

    def test_keeps_gemini_url_when_it_is_in_the_email(self):
        body = f"Senior {G4F} e também {LINKEDIN}"
        self.assertEqual(
            choose_application_url(G4F, [], body),
            G4F,
        )


class RoutingTests(unittest.TestCase):
    def test_linkedin_external_is_not_assumed_senior(self):
        html = "Candidatura externa para o site da empresa"
        self.assertEqual(linkedin_apply_mode(html), "external")
        plan = decide_application(LINKEDIN, page_html=html)
        self.assertEqual(plan["action"], "linkedin_external")
        self.assertEqual(plan["portal"], "linkedin")

    def test_easy_apply(self):
        plan = decide_application(LINKEDIN, page_html="Easy Apply")
        self.assertEqual(plan["action"], "linkedin_easy_apply")

    def test_registered_application_is_not_reapplied_for_any_employer(self):
        plan = decide_application(G4F, prior_status="registered_in_progress")
        self.assertEqual(plan["action"], "skip_duplicate")

    def test_in_progress_application_is_not_reapplied(self):
        plan = decide_application(LINKEDIN, prior_status="in_progress")
        self.assertEqual(plan["action"], "skip_duplicate")
        self.assertEqual(plan["status"], "in_progress")

    def test_uncertain_and_human_intervention_states_block_a_new_attempt(self):
        for status in ("uncertain", "needs_intervention", "needs_review"):
            with self.subTest(status=status):
                plan = decide_application(
                    "https://jobs.example.com/vacancy/999",
                    prior_status=status,
                )
                self.assertEqual(plan["action"], "skip_duplicate")

    def test_senior_vacancy_uses_generic_navigation_without_hardcoded_employer(self):
        plan = decide_application(G4F)
        self.assertEqual(plan["action"], "dynamic_navigation")
        self.assertEqual(plan["portal"], "senior")

    def test_another_senior_vacancy_uses_same_generic_navigation(self):
        other = (
            "https://acme.portaldetalentos.senior.com.br/"
            "vacancy/11111111-2222-3333-4444-555555555555"
        )
        plan = decide_application(other)
        self.assertEqual(plan["action"], "dynamic_navigation")

    def test_unknown_portal_stays_dynamic(self):
        plan = decide_application("https://carreiras.empresa.com.br/vaga/1")
        self.assertEqual(plan["action"], "dynamic_navigation")


class QueueIntegrationTests(unittest.TestCase):
    def test_second_email_for_same_registered_url_is_not_left_pending(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = JobHunterRepository(Path(folder) / "t.sqlite3")
            first = {"id": "m1", "subject": "vaga", "sender": "a", "date": "d"}
            second = {"id": "m2", "subject": "vaga", "sender": "a", "date": "d"}
            result = {
                "is_job_opportunity": True,
                "company": "G4F",
                "position": "Assistente",
                "application_url": G4F,
            }
            repo.enqueue([first, second])
            repo.mark_processing("m1")
            repo.complete(first, result)
            repo.finish_application(
                "m1", "registered_in_progress", report="Em andamento em 06/12/2026"
            )
            repo.mark_processing("m2")
            repo.complete(second, result)

            item = repo.next_pending_application()
            self.assertEqual(item["message_id"], "m2")
            prior = repo.blocking_status_for_url(G4F, "m2")
            self.assertEqual(prior, "registered_in_progress")
            plan = decide_application(item["application_url"], prior_status=prior)
            self.assertEqual(plan["action"], "skip_duplicate")
            repo.finish_application("m2", "registered_in_progress", report=plan["reason"])
            self.assertIsNone(repo.next_pending_application())
            self.assertEqual(repo.application_stats()["registered_in_progress"], 2)


if __name__ == "__main__":
    unittest.main()
