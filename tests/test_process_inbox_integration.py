import tempfile
import sys
import types
import unittest
from unittest.mock import patch
from pathlib import Path

from app.database.repository import JobHunterRepository


# The integration test exercises process_cycle, not OAuth or Gemini clients.
# Keep those optional production dependencies out of this local test.
dotenv_module = types.ModuleType("dotenv")
dotenv_module.load_dotenv = lambda *args, **kwargs: None
sys.modules.setdefault("dotenv", dotenv_module)

gmail_module = types.ModuleType("app.email.gmail")
gmail_module.GmailConnector = object
sys.modules.setdefault("app.email.gmail", gmail_module)

analyzer_module = types.ModuleType("app.ai.vacancy_analyzer")
analyzer_module.VacancyAnalyzer = object
sys.modules.setdefault("app.ai.vacancy_analyzer", analyzer_module)

local_filter_module = types.ModuleType("app.ai.local_filter")
local_filter_module.classify_email = lambda **kwargs: None
sys.modules.setdefault("app.ai.local_filter", local_filter_module)

links_module = types.ModuleType("app.email.links")
links_module.choose_application_url = lambda gemini_url, links, body: gemini_url
sys.modules.setdefault("app.email.links", links_module)

routing_module = types.ModuleType("app.applications.routing")
routing_module.decide_application = lambda *args, **kwargs: {"action": "apply"}
sys.modules.setdefault("app.applications.routing", routing_module)

from scripts.process_inbox import process_cycle


class FakeGmail:
    def __init__(self):
        self.message = {
            "id": "gmail-integration-1",
            "thread_id": "thread-integration-1",
            "sender": "jobs@example.com",
            "subject": "Analista de operações",
            "date": "Mon, 14 Dec 2026 09:00:00 -0300",
            "body": "Confira a oportunidade: https://jobs.example.com/vacancy/42",
            "links": [{"url": "https://jobs.example.com/vacancy/42"}],
        }
        self.content_requests = []
        self.trash_calls = []
        self.on_trash = None

    def trash_message(self, message_id):
        if self.on_trash is not None:
            self.on_trash(message_id)
        self.trash_calls.append(message_id)
        return {"id": message_id, "labelIds": ["TRASH"]}

    def list_recent_messages(self, query, max_results):
        return [{key: self.message[key] for key in (
            "id", "thread_id", "sender", "subject", "date"
        )}]

    def get_message_content(self, message_id):
        self.content_requests.append(message_id)
        return dict(self.message)


class FakeAnalyzer:
    def __init__(self):
        self.requests = []

    def analyze_email(self, *, subject, sender, body, candidate_profile=None):
        self.requests.append((subject, sender, body, candidate_profile))
        return {
            "is_job_opportunity": True,
            "confidence": 96,
            "company": "Empresa Exemplo",
            "position": "Analista de operações",
            "application_url": "https://jobs.example.com/vacancy/42",
            "fit_assessment": {
                "decision": "apply",
                "match_score": 92,
                "confidence": 0.95,
                "seniority": "pleno",
                "reasons": ["Experiência e competências compatíveis."],
                "matched_skills": ["Excel", "Python"],
                "missing_requirements": [],
            },
        }


class ProcessInboxIntegrationTests(unittest.TestCase):
    def test_gmail_analysis_and_application_queue_contract(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            repository = JobHunterRepository(
                Path(temp_dir) / "jobhunter-integration.sqlite3"
            )
            gmail = FakeGmail()
            analyzer = FakeAnalyzer()

            candidate_profile = {
                "skills": ["Excel avançado", "Python"],
                "experience": [{"role": "Analista de dados"}],
            }

            def verify_result_was_saved_before_trash(message_id):
                with repository._connect() as connection:
                    saved = connection.execute(
                        "SELECT is_job_opportunity, trash_status FROM processed_emails WHERE message_id = ?",
                        (message_id,),
                    ).fetchone()
                self.assertIsNotNone(saved)
                self.assertEqual(saved["is_job_opportunity"], 1)
                self.assertEqual(saved["trash_status"], "pending")

            gmail.on_trash = verify_result_was_saved_before_trash
            process_cycle(
                gmail,
                analyzer,
                repository,
                query="from:jobs@example.com",
                max_results=10,
                candidate_profile=candidate_profile,
            )

            self.assertEqual(gmail.content_requests, ["gmail-integration-1"])
            self.assertEqual(analyzer.requests[0][3], candidate_profile)
            self.assertEqual(gmail.trash_calls, ["gmail-integration-1"])
            self.assertEqual(repository.pending_email_trash(), [])
            self.assertEqual(len(analyzer.requests), 1)
            self.assertEqual(
                repository.queue_stats(),
                {"completed": 1},
            )
            application = repository.next_pending_application()
            self.assertIsNotNone(application)
            self.assertEqual(application["message_id"], "gmail-integration-1")
            self.assertEqual(
                application["application_url"],
                "https://jobs.example.com/vacancy/42",
            )
            self.assertEqual(application["company"], "Empresa Exemplo")
            self.assertEqual(application["position"], "Analista de operações")
            stats = repository.triage_stats()
            self.assertEqual(stats["emails_analyzed"], 1)
            self.assertEqual(stats["opportunities_identified"], 1)
            self.assertEqual(stats["fit_apply"], 1)

    def test_locally_filtered_email_is_saved_before_being_trashed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            repository = JobHunterRepository(
                Path(temp_dir) / "jobhunter-filter-test.sqlite3"
            )
            gmail = FakeGmail()
            analyzer = FakeAnalyzer()

            def verify_local_filter_was_saved_before_trash(message_id):
                with repository._connect() as connection:
                    saved = connection.execute(
                        "SELECT is_job_opportunity, trash_status FROM processed_emails WHERE message_id = ?",
                        (message_id,),
                    ).fetchone()
                self.assertIsNotNone(saved)
                self.assertEqual(saved["is_job_opportunity"], 0)
                self.assertEqual(saved["trash_status"], "pending")

            gmail.on_trash = verify_local_filter_was_saved_before_trash
            with patch("scripts.process_inbox.classify_email", return_value="Marketing explícito"):
                process_cycle(
                    gmail,
                    analyzer,
                    repository,
                    query="from:jobs@example.com",
                    max_results=10,
                )

            self.assertEqual(gmail.trash_calls, ["gmail-integration-1"])
            self.assertEqual(analyzer.requests, [])
            self.assertEqual(repository.queue_stats(), {"completed": 1})
            self.assertEqual(repository.application_stats(), {})
            self.assertEqual(repository.triage_stats()["non_opportunities"], 1)
            self.assertEqual(repository.pending_email_trash(), [])

if __name__ == "__main__":
    unittest.main()
