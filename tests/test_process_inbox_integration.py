import tempfile
import sys
import types
import unittest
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
        self.trashed_messages = []

    def list_recent_messages(self, query, max_results):
        return [{key: self.message[key] for key in (
            "id", "thread_id", "sender", "subject", "date"
        )}]

    def get_message_content(self, message_id):
        self.content_requests.append(message_id)
        return dict(self.message)

    def trash_message(self, message_id):
        self.trashed_messages.append(message_id)


class FakeAnalyzer:
    def __init__(self):
        self.requests = []

    def analyze_email(self, *, subject, sender, body):
        self.requests.append((subject, sender, body))
        return {
            "is_job_opportunity": True,
            "confidence": 96,
            "company": "Empresa Exemplo",
            "position": "Analista de operações",
            "application_url": "https://jobs.example.com/vacancy/42",
        }


class ProcessInboxIntegrationTests(unittest.TestCase):
    def test_gmail_analysis_and_application_queue_contract(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            repository = JobHunterRepository(
                Path(temp_dir) / "jobhunter-integration.sqlite3"
            )
            gmail = FakeGmail()
            analyzer = FakeAnalyzer()

            process_cycle(
                gmail,
                analyzer,
                repository,
                query="from:jobs@example.com",
                max_results=10,
            )

            self.assertEqual(gmail.content_requests, ["gmail-integration-1"])
            self.assertEqual(gmail.trashed_messages, ["gmail-integration-1"])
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


if __name__ == "__main__":
    unittest.main()
