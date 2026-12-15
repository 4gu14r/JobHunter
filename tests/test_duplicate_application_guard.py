import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.database.repository import JobHunterRepository
from app.browser.stagehand_inspector import StagehandStartupError
from scripts.process_inbox import process_pending_applications


class DuplicateApplicationExecutionGuardTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.repository = JobHunterRepository(
            Path(self.temp_dir.name) / "jobhunter-test.sqlite3"
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def _insert_application(self, message_id, status, url):
        with self.repository._connect() as connection:
            connection.execute(
                """
                INSERT INTO application_queue (
                    message_id, application_url, company, position,
                    result_json, status, attempts
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    message_id,
                    url,
                    "EY",
                    "Engenheiro(a) de Dados - Junior",
                    json.dumps({
                        "company": "EY",
                        "position": "Engenheiro(a) de Dados - Junior",
                        "application_url": url,
                    }),
                    status,
                    1 if status == "processing" else 0,
                ),
            )

    def test_stale_processing_record_blocks_same_url_pending_copy(self):
        url = "https://www.linkedin.com/comm/jobs/view/4499735414/"
        self._insert_application("email-processing", "processing", url)
        self._insert_application("email-pending", "pending", url)

        with patch(
            "app.browser.browser_use_agent.BrowserUseAgent",
            side_effect=AssertionError("Browser must not start for duplicate URL"),
        ):
            process_pending_applications(self.repository, limit=1)

        with self.repository._connect() as connection:
            statuses = {
                row["message_id"]: row["status"]
                for row in connection.execute(
                    "SELECT message_id, status FROM application_queue"
                )
            }

        self.assertEqual(statuses["email-processing"], "needs_review")
        self.assertEqual(statuses["email-pending"], "needs_review")

        events = self.repository.list_application_logs(
            message_id="email-pending",
            limit=5,
        )
        self.assertEqual(events[0]["reason_code"], "duplicate_application_url")
        self.assertEqual(events[0]["event_type"], "skipped")
        self.assertEqual(events[0]["status"], "needs_review")

    def test_approved_vacancy_is_dispatched_to_browser_agent(self):
        url = "https://jobs.example.com/opening/approved"
        result = {
            "company": "Empresa",
            "position": "Desenvolvedor Pleno",
            "application_url": url,
            "fit_assessment": {
                "decision": "apply",
                "match_score": 90,
                "confidence": 0.9,
                "seniority": "pleno",
            },
        }
        with self.repository._connect() as connection:
            connection.execute(
                """
                INSERT INTO application_queue (
                    message_id, application_url, company, position, result_json, status, attempts
                ) VALUES (?, ?, ?, ?, ?, 'pending', 0)
                """,
                ("approved-stage5", url, "Empresa", "Desenvolvedor Pleno", json.dumps(result)),
            )

        with patch("app.browser.browser_use_agent.BrowserUseAgent") as agent_class:
            agent = agent_class.return_value
            agent.apply_to_vacancy.return_value = {
                "status": "submitted_confirmed",
                "report": "STATUS: submitted_confirmed\nConfirmação visível no portal.",
            }
            process_pending_applications(self.repository, limit=1)

        agent.apply_to_vacancy.assert_called_once_with(
            url,
            result,
            failure_insights=[],
        )
        with self.repository._connect() as connection:
            row = connection.execute(
                "SELECT status, attempts FROM application_queue WHERE message_id = ?",
                ("approved-stage5",),
            ).fetchone()
        self.assertEqual(row["status"], "submitted_confirmed")
        self.assertEqual(row["attempts"], 1)

    def test_legacy_registered_company_and_position_blocks_different_url(self):
        legacy_url = (
            "https://g4f.portaldetalentos.senior.com.br/"
            "vacancy/73d73f62-91e4-45ad-8d2e-0851826d96ea"
        )
        linkedin_url = "https://www.linkedin.com/jobs/view/4499000000/"
        result = {
            "company": "G4F",
            "position": "Assistente Técnico Administrativo",
            "application_url": linkedin_url,
            "fit_assessment": {
                "decision": "apply",
                "match_score": 90,
                "confidence": 0.9,
                "seniority": "junior",
            },
        }
        with self.repository._connect() as connection:
            connection.execute(
                """
                CREATE TABLE application_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    company TEXT NOT NULL,
                    position TEXT NOT NULL,
                    application_url TEXT NOT NULL,
                    status TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                INSERT INTO application_runs (company, position, application_url, status)
                VALUES (?, ?, ?, ?)
                """,
                (
                    "G4F",
                    "ASSISTENTE TECNICO ADMINISTRATIVO",
                    legacy_url,
                    "registered_in_progress",
                ),
            )
            connection.execute(
                """
                INSERT INTO application_queue (
                    message_id, application_url, company, position, result_json, status, attempts
                ) VALUES (?, ?, ?, ?, ?, 'pending', 0)
                """,
                (
                    "g4f-linkedin-alert",
                    linkedin_url,
                    "G4F",
                    "Assistente Técnico Administrativo",
                    json.dumps(result),
                ),
            )

        with patch(
            "app.browser.browser_use_agent.BrowserUseAgent",
            side_effect=AssertionError("O executor não pode abrir vaga já registrada"),
        ):
            process_pending_applications(self.repository, limit=1)

        with self.repository._connect() as connection:
            row = connection.execute(
                "SELECT status, report FROM application_queue WHERE message_id = ?",
                ("g4f-linkedin-alert",),
            ).fetchone()
        self.assertEqual(row["status"], "needs_review")
        self.assertIn("DUPLICATE_APPLICATION_URL: YES", row["report"])

    def test_captcha_handoff_stops_the_remaining_queue(self):
        first = {
            "company": "Empresa A",
            "position": "Desenvolvedor Júnior",
            "application_url": "https://jobs.example.com/a",
            "fit_assessment": {"decision": "apply", "seniority": "junior"},
        }
        second = {
            "company": "Empresa B",
            "position": "Analista Pleno",
            "application_url": "https://jobs.example.com/b",
            "fit_assessment": {"decision": "apply", "seniority": "pleno"},
        }
        with self.repository._connect() as connection:
            for message_id, result in (("captcha-a", first), ("captcha-b", second)):
                connection.execute(
                    """
                    INSERT INTO application_queue (
                        message_id, application_url, company, position, result_json, status, attempts
                    ) VALUES (?, ?, ?, ?, ?, 'pending', 0)
                    """,
                    (
                        message_id,
                        result["application_url"],
                        result["company"],
                        result["position"],
                        json.dumps(result),
                    ),
                )

        with patch("app.browser.browser_use_agent.BrowserUseAgent") as agent_class:
            agent = agent_class.return_value
            agent.apply_to_vacancy.return_value = {
                "status": "needs_intervention",
                "report": "STATUS: needs_intervention\nCAPTCHA_DETECTED: YES",
            }
            process_pending_applications(self.repository, limit=2)

        agent.apply_to_vacancy.assert_called_once()
        with self.repository._connect() as connection:
            states = {
                row["message_id"]: row["status"]
                for row in connection.execute(
                    "SELECT message_id, status FROM application_queue"
                )
            }
        self.assertEqual(states["captcha-a"], "needs_intervention")
        self.assertEqual(states["captcha-b"], "pending")

    def test_chromium_startup_failure_pauses_remaining_queue(self):
        applications = [
            {
                "company": "Empresa A",
                "position": "Analista Júnior",
                "application_url": "https://jobs.example.com/startup-a",
                "fit_assessment": {"decision": "apply", "seniority": "junior"},
            },
            {
                "company": "Empresa B",
                "position": "Desenvolvedor Pleno",
                "application_url": "https://jobs.example.com/startup-b",
                "fit_assessment": {"decision": "apply", "seniority": "pleno"},
            },
        ]
        with self.repository._connect() as connection:
            for index, result in enumerate(applications):
                connection.execute(
                    """
                    INSERT INTO application_queue (
                        message_id, application_url, company, position, result_json, status, attempts
                    ) VALUES (?, ?, ?, ?, ?, 'pending', 0)
                    """,
                    (
                        f"startup-{index}",
                        result["application_url"],
                        result["company"],
                        result["position"],
                        json.dumps(result),
                    ),
                )

        with patch("app.browser.browser_use_agent.BrowserUseAgent") as agent_class:
            agent = agent_class.return_value
            agent.apply_to_vacancy.side_effect = StagehandStartupError(
                "Perfil Chromium ocupado por outro processo."
            )
            process_pending_applications(self.repository, limit=2)

        agent.apply_to_vacancy.assert_called_once()
        with self.repository._connect() as connection:
            states = {
                row["message_id"]: row["status"]
                for row in connection.execute(
                    "SELECT message_id, status FROM application_queue"
                )
            }
            report = connection.execute(
                "SELECT report FROM application_queue WHERE message_id = 'startup-0'"
            ).fetchone()["report"]
        self.assertEqual(states["startup-0"], "failed")
        self.assertEqual(states["startup-1"], "pending")
        self.assertIn("BROWSER_STARTUP_FAILED: YES", report)

    def test_only_pre_page_browser_startup_failures_are_requeued(self):
        with self.repository._connect() as connection:
            connection.executemany(
                """
                INSERT INTO application_queue (
                    message_id, application_url, company, position, result_json,
                    status, attempts, report
                ) VALUES (?, ?, ?, ?, ?, 'failed', 1, ?)
                """,
                [
                    (
                        "pre-page-failure",
                        "https://jobs.example.com/pre-page",
                        "Empresa A",
                        "Cargo A",
                        json.dumps({"fit_assessment": {"decision": "apply"}}),
                        "STATUS: failed\\nO executor anterior não retornou inventário de campos ou relatório de estado da página.",
                    ),
                    (
                        "ambiguous-submit",
                        "https://jobs.example.com/ambiguous",
                        "Empresa B",
                        "Cargo B",
                        json.dumps({"fit_assessment": {"decision": "apply"}}),
                        "STATUS: uncertain\\nO envio pode ter sido realizado, mas não há confirmação.",
                    ),
                ],
            )

        recovered = self.repository.requeue_browser_startup_failures()
        self.assertEqual(recovered, 1)
        with self.repository._connect() as connection:
            states = {
                row["message_id"]: row["status"]
                for row in connection.execute(
                    "SELECT message_id, status FROM application_queue"
                )
            }
        self.assertEqual(states["pre-page-failure"], "pending")
        self.assertEqual(states["ambiguous-submit"], "failed")

    def test_failed_prior_copy_blocks_automatic_duplicate_retry(self):
        url = "https://jobs.example.com/opening/42"
        self._insert_application("email-failed", "failed", url)
        self._insert_application("email-retry", "pending", url)

        with patch(
            "app.browser.browser_use_agent.BrowserUseAgent",
            side_effect=AssertionError("Browser must not start for duplicate URL"),
        ):
            process_pending_applications(self.repository, limit=1)

        with self.repository._connect() as connection:
            status = connection.execute(
                "SELECT status FROM application_queue WHERE message_id = ?",
                ("email-retry",),
            ).fetchone()["status"]

        self.assertEqual(status, "needs_review")
        events = self.repository.list_application_logs(
            message_id="email-retry",
            limit=1,
        )
        self.assertEqual(events[0]["reason_code"], "duplicate_application_url")


if __name__ == "__main__":
    unittest.main()
