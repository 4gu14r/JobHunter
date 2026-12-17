import unittest

from app.applications.portal_status import (
    REGISTERED_IN_PROGRESS,
    SUBMITTED_CONFIRMED,
    VACANCY_CLOSED,
    classify_report,
    classify_senior_history,
    identify_portal,
    should_skip_new_application,
)
from app.platforms.linkedin import extract_external_apply_url, linkedin_job_id

G4F = (
    "https://g4f.portaldetalentos.senior.com.br/"
    "vacancy/73d73f62-91e4-45ad-8d2e-0851826d96ea"
)
SNAPSHOT = """
Candidaturas
Candidatou-se
Assistente Técnico Administrativo
G4F
Candidatou-se em 06/12/2026
Em andamento
"""


class SeniorStatusTests(unittest.TestCase):
    def test_in_progress_card_is_registered_not_finished_selection(self):
        status = classify_senior_history(SNAPSHOT, today="06/12/2026")
        self.assertEqual(status, REGISTERED_IN_PROGRESS)
        self.assertNotEqual(status, SUBMITTED_CONFIRMED)

    def test_wrong_day_is_not_confirmation(self):
        status = classify_senior_history(SNAPSHOT, today="07/12/2026")
        self.assertEqual(status, "finished_without_submission_confirmation")

    def test_report_distinguishes_portal_status(self):
        registered = classify_report(
            "CANDIDATURA REGISTRADA NO HISTÓRICO DO SENIOR. "
            "Situação no portal: Em andamento."
        )
        done = classify_report(
            "CANDIDATURA REGISTRADA NO HISTÓRICO DO SENIOR. "
            "Situação no portal: Concluída."
        )
        self.assertEqual(registered, REGISTERED_IN_PROGRESS)
        self.assertEqual(done, SUBMITTED_CONFIRMED)
        self.assertTrue(should_skip_new_application(registered))

    def test_closed_vacancy_is_terminal_and_not_a_submission_failure(self):
        self.assertEqual(
            classify_report("A vaga está encerrada e não aceita mais candidaturas."),
            VACANCY_CLOSED,
        )

    def test_portals(self):
        self.assertEqual(identify_portal(G4F), "senior")
        self.assertEqual(
            identify_portal("https://www.linkedin.com/jobs/view/123"),
            "linkedin",
        )


class LinkedInRouteTests(unittest.TestCase):
    def test_job_id_and_external_senior_link(self):
        page = "https://www.linkedin.com/jobs/view/99887766/"
        html = """
        <a href="/jobs/view/99887766/">vaga</a>
        <button>Candidatura externa</button>
        <a href="https://g4f.portaldetalentos.senior.com.br/vacancy/73d73f62-91e4-45ad-8d2e-0851826d96ea">
          Candidatar-se no site da empresa
        </a>
        """
        self.assertEqual(linkedin_job_id(page), "99887766")
        found = extract_external_apply_url(html, page)
        self.assertEqual(identify_portal(found), "senior")
        self.assertIn("73d73f62", found)

    def test_no_external_link(self):
        html = '<a href="https://www.linkedin.com/jobs/view/1">Easy Apply</a>'
        self.assertIsNone(
            extract_external_apply_url(html, "https://www.linkedin.com/jobs/view/1")
        )


if __name__ == "__main__":
    unittest.main()
