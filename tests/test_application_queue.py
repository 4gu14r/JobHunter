import tempfile
import unittest
from pathlib import Path

from app.database.repository import JobHunterRepository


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
