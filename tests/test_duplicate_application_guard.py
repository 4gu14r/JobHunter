import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.database.repository import JobHunterRepository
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

    def test_approved_vacancy_stays_pending_while_portal_phases_are_disabled(self):
        url = "https://jobs.example.com/opening/approved"
        with self.repository._connect() as connection:
            connection.execute(
                """
                INSERT INTO application_queue (
                    message_id, application_url, company, position, result_json, status, attempts
                ) VALUES (?, ?, ?, ?, ?, 'pending', 0)
                """,
                (
                    "approved-stage5",
                    url,
                    "Empresa",
                    "Desenvolvedor Pleno",
                    json.dumps({
                        "company": "Empresa",
                        "position": "Desenvolvedor Pleno",
                        "application_url": url,
                        "fit_assessment": {
                            "decision": "apply",
                            "match_score": 90,
                            "confidence": 0.9,
                            "seniority": "pleno",
                        },
                    }),
                ),
            )

        with patch(
            "app.browser.browser_use_agent.BrowserUseAgent",
            side_effect=AssertionError("Browser must stay disabled during stage 5"),
        ):
            process_pending_applications(self.repository, limit=1)

        with self.repository._connect() as connection:
            row = connection.execute(
                "SELECT status, attempts FROM application_queue WHERE message_id = ?",
                ("approved-stage5",),
            ).fetchone()

        self.assertEqual(row["status"], "pending")
        self.assertEqual(row["attempts"], 0)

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
