import tempfile
import unittest
from pathlib import Path

from app.database.repository import JobHunterRepository, canonicalize_application_url


class ApplicationQueueTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.repository = JobHunterRepository(
            Path(self.temp_dir.name) / "jobhunter-test.sqlite3"
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_enqueue_accepts_gmail_snake_case_metadata(self):
        added = self.repository.enqueue([{
            "id": "email-1",
            "thread_id": "thread-1",
            "sender": "alerts@example.com",
            "subject": "Nova vaga",
            "date": "Mon, 07 Dec 2026 08:00:00 -0300",
        }])

        self.assertEqual(added, 1)
        item = self.repository.next_pending()
        self.assertEqual(item["thread_id"], "thread-1")
        self.assertEqual(item["sender"], "alerts@example.com")

    def test_only_one_worker_can_claim_pending_email(self):
        message = {
            "id": "email-claim",
            "thread_id": "thread-claim",
            "sender": "alerts@example.com",
            "subject": "Nova vaga",
            "date": "today",
        }
        self.repository.enqueue([message])

        self.assertTrue(self.repository.mark_processing(message["id"]))
        self.assertFalse(self.repository.mark_processing(message["id"]))
        self.assertEqual(self.repository.queue_stats(), {"processing": 1})

    def test_job_email_completion_creates_one_application(self):
        message = {
            "id": "email-2",
            "thread_id": "thread-2",
            "sender": "alerts@example.com",
            "subject": "Vaga de analista",
            "date": "Mon, 07 Dec 2026 08:00:00 -0300",
        }
        self.repository.enqueue([message])
        self.repository.mark_processing("email-2")

        result = {
            "is_job_opportunity": True,
            "confidence": 95,
            "company": "Empresa Exemplo",
            "position": "Analista",
            "application_url": "https://jobs.example.com/vacancy/123",
        }
        self.repository.complete(message, result)

        item = self.repository.next_pending_application()
        self.assertEqual(item["message_id"], "email-2")
        self.assertEqual(item["application_url"], result["application_url"])
        self.assertEqual(item["result"]["position"], "Analista")

        # Re-completing an email must not create a second application row.
        self.repository.complete(message, result)
        self.assertEqual(self.repository.application_stats(), {"pending": 1})

    def test_application_url_is_canonicalized_when_queued(self):
        message = {"id": "email-canonical", "subject": "Vaga", "sender": "x", "date": "today"}
        self.repository.enqueue([message])
        self.repository.mark_processing(message["id"])
        self.repository.complete(message, {
            "is_job_opportunity": True,
            "company": "Empresa",
            "position": "Cargo",
            "application_url": "HTTPS://JOBS.EXAMPLE.COM:443/vacancy/123/#apply",
        })

        item = self.repository.next_pending_application()
        self.assertEqual(item["application_url"], "https://jobs.example.com/vacancy/123")
        self.assertEqual(
            canonicalize_application_url("https://jobs.example.com/vacancy/123/"),
            item["application_url"],
        )

    def test_tracking_parameters_do_not_create_a_new_application_identity(self):
        first = (
            "https://www.linkedin.com/jobs/view/123/"
            "?trackingId=first&refId=alpha&currentJobId=123&utm_source=email"
        )
        second = (
            "https://www.linkedin.com/jobs/view/123/"
            "?trackingId=second&refId=beta&currentJobId=123&utm_source=alert"
        )

        self.assertEqual(
            canonicalize_application_url(first),
            canonicalize_application_url(second),
        )
        self.assertIn(
            "currentJobId=123",
            canonicalize_application_url(first),
        )

    def test_existing_noncanonical_url_is_migrated_and_blocks_duplicate(self):
        message = {"id": "email-legacy", "subject": "Vaga", "sender": "x", "date": "today"}
        self.repository.enqueue([message])
        self.repository.mark_processing(message["id"])
        self.repository.complete(message, {
            "is_job_opportunity": True,
            "company": "Empresa",
            "position": "Cargo",
            "application_url": "https://jobs.example.com/vacancy/123/",
        })
        self.repository.mark_application_processing(message["id"])
        self.repository.finish_application(message["id"], "in_progress")
        with self.repository._connect() as connection:
            connection.execute(
                "UPDATE application_queue SET application_url = ? WHERE message_id = ?",
                ("HTTPS://JOBS.EXAMPLE.COM:443/vacancy/123/#details", message["id"]),
            )

        self.repository.initialize()

        self.assertEqual(
            self.repository.blocking_status_for_url(
                "https://jobs.example.com/vacancy/123", "another-message"
            ),
            "in_progress",
        )

    def test_in_progress_blocks_duplicate_application(self):
        message = {"id": "email-in-progress", "subject": "Vaga", "sender": "x", "date": "today"}
        self.repository.enqueue([message])
        self.repository.mark_processing(message["id"])
        self.repository.complete(message, {
            "is_job_opportunity": True,
            "company": "Empresa",
            "position": "Cargo",
            "application_url": "https://jobs.example.com/vacancy/789",
        })
        self.repository.mark_application_processing(message["id"])
        self.repository.finish_application(message["id"], "in_progress")

        self.assertEqual(
            self.repository.blocking_status_for_url(
                "https://JOBS.EXAMPLE.COM:443/vacancy/789/", "another-message"
            ),
            "in_progress",
        )

    def test_only_one_worker_can_claim_pending_application(self):
        message = {"id": "email-claim", "subject": "Vaga", "sender": "x", "date": "today"}
        self.repository.enqueue([message])
        self.repository.mark_processing(message["id"])
        self.repository.complete(message, {
            "is_job_opportunity": True,
            "company": "Empresa",
            "position": "Cargo",
            "application_url": "https://jobs.example.com/vacancy/claim",
        })

        self.assertTrue(self.repository.mark_application_processing(message["id"]))
        self.assertFalse(self.repository.mark_application_processing(message["id"]))
        self.assertEqual(self.repository.application_stats(), {"processing": 1})

    def test_atomic_claim_prevents_two_emails_for_same_url_running_together(self):
        url = "https://jobs.example.com/vacancy/shared"
        for message_id in ("email-shared-1", "email-shared-2", "email-other"):
            message = {
                "id": message_id,
                "subject": "Vaga",
                "sender": "alerts@example.com",
                "date": "today",
            }
            self.repository.enqueue([message])
            self.repository.mark_processing(message_id)
            self.repository.complete(message, {
                "is_job_opportunity": True,
                "company": "Empresa",
                "position": message_id,
                "application_url": (
                    url if message_id != "email-other"
                    else "https://jobs.example.com/vacancy/other"
                ),
            })

        first = self.repository.claim_next_pending_application()
        self.assertEqual(first["message_id"], "email-shared-1")

        # The duplicate is moved to needs_review; the unrelated vacancy is
        # still claimed instead of being blocked by the duplicate.
        second = self.repository.claim_next_pending_application()
        self.assertEqual(second["message_id"], "email-other")

        self.assertEqual(
            self.repository.application_stats(),
            {"needs_review": 1, "processing": 2},
        )

    def test_atomic_claim_propagates_registered_duplicate_state(self):
        for message_id in ("email-registered-1", "email-registered-2"):
            message = {
                "id": message_id,
                "subject": "Vaga",
                "sender": "alerts@example.com",
                "date": "today",
            }
            self.repository.enqueue([message])
            self.repository.mark_processing(message_id)
            self.repository.complete(message, {
                "is_job_opportunity": True,
                "company": "Empresa",
                "position": "Analista",
                "application_url": "https://jobs.example.com/vacancy/registered",
            })

        first = self.repository.claim_next_pending_application()
        self.assertEqual(first["message_id"], "email-registered-1")
        self.repository.finish_application(
            first["message_id"],
            "registered_in_progress",
            report="Candidatura registrada no portal.",
        )

        self.assertIsNone(self.repository.claim_next_pending_application())
        self.assertEqual(
            self.repository.application_stats(),
            {"registered_in_progress": 2},
        )

    def test_uncertain_application_blocks_duplicate_url(self):
        for message_id in ("email-uncertain-1", "email-uncertain-2"):
            message = {
                "id": message_id,
                "subject": "Vaga",
                "sender": "alerts@example.com",
                "date": "today",
            }
            self.repository.enqueue([message])
            self.repository.mark_processing(message_id)
            self.repository.complete(message, {
                "is_job_opportunity": True,
                "company": "Empresa",
                "position": "Analista",
                "application_url": "https://jobs.example.com/vacancy/uncertain",
            })

        first = self.repository.claim_next_pending_application()
        self.assertEqual(first["message_id"], "email-uncertain-1")
        self.repository.finish_application(
            first["message_id"],
            "uncertain",
            report="Erro depois do início da navegação; verificar portal.",
        )

        self.assertIsNone(self.repository.claim_next_pending_application())
        self.assertEqual(
            self.repository.application_stats(),
            {"needs_review": 1, "uncertain": 1},
        )

    def test_interrupted_application_requires_review_not_automatic_replay(self):
        message = {"id": "email-3", "subject": "Vaga", "sender": "x", "date": "today"}
        self.repository.enqueue([message])
        self.repository.mark_processing("email-3")
        self.repository.complete(message, {
            "is_job_opportunity": True,
            "company": "Empresa",
            "position": "Cargo",
            "application_url": "https://jobs.example.com/123",
        })
        self.repository.mark_application_processing("email-3")

        # A newly claimed process is not considered interrupted.
        self.assertEqual(self.repository.recover_interrupted_applications(), 0)
        self.assertEqual(self.repository.application_stats(), {"processing": 1})

        with self.repository._connect() as connection:
            connection.execute(
                """
                UPDATE application_queue
                SET updated_at = datetime('now', '-31 minutes')
                WHERE message_id = ?
                """,
                ("email-3",),
            )

        recovered = self.repository.recover_interrupted_applications()

        self.assertEqual(recovered, 1)
        self.assertIsNone(self.repository.next_pending_application())
        self.assertEqual(self.repository.application_stats(), {"needs_review": 1})

    def test_non_job_email_does_not_create_application(self):
        message = {"id": "email-4", "subject": "Marketing", "sender": "x", "date": "today"}
        self.repository.enqueue([message])
        self.repository.mark_processing("email-4")
        self.repository.complete(message, {"is_job_opportunity": False, "confidence": 100})
        self.assertEqual(self.repository.application_stats(), {})


if __name__ == "__main__":
    unittest.main()
