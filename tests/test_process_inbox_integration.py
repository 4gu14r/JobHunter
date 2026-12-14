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

    def test_apply_flag_runs_agent_without_per_vacancy_confirmation_token(self):
        import types

        from scripts.process_inbox import process_pending_applications

        calls = []

        class FakeAgent:
            def __init__(self):
                pass

            def apply_to_vacancy(self, url, vacancy):
                calls.append((url, vacancy["position"]))
                return {
                    "status": "registered_in_progress",
                    "report": "STATUS: registered_in_progress\\nCandidatura registrada no portal.",
                }

        fake_browser_module = types.ModuleType("app.browser.browser_use_agent")
        fake_browser_module.BrowserUseAgent = FakeAgent
        previous_module = sys.modules.get("app.browser.browser_use_agent")
        sys.modules["app.browser.browser_use_agent"] = fake_browser_module

        with tempfile.TemporaryDirectory() as temp_dir:
            repository = JobHunterRepository(
                Path(temp_dir) / "jobhunter-apply.sqlite3"
            )
            message = {
                "id": "gmail-apply-1",
                "thread_id": "thread-apply-1",
                "sender": "jobs@example.com",
                "subject": "Analista",
                "date": "Mon, 14 Dec 2026 09:00:00 -0300",
            }
            repository.enqueue([message])
            repository.mark_processing(message["id"])
            repository.complete(message, {
                "is_job_opportunity": True,
                "confidence": 96,
                "company": "Empresa Exemplo",
                "position": "Analista de operações",
                "application_url": "https://jobs.example.com/vacancy/42",
            })

            # The explicit --apply operation is the one-time opt-in.
            # No second per-vacancy confirmation token is required.
            process_pending_applications(repository, limit=1)

            self.assertEqual(
                calls,
                [("https://jobs.example.com/vacancy/42", "Analista de operações")],
            )
            self.assertEqual(
                repository.application_stats(),
                {"registered_in_progress": 1},
            )

        if previous_module is None:
            sys.modules.pop("app.browser.browser_use_agent", None)
        else:
            sys.modules["app.browser.browser_use_agent"] = previous_module

    def test_browser_exception_after_start_is_uncertain_not_retryable(self):
        import types

        from scripts.process_inbox import process_pending_applications

        class BrokenAgent:
            def __init__(self):
                pass

            def apply_to_vacancy(self, url, vacancy):
                raise TimeoutError("browser connection lost after an action")

        fake_browser_module = types.ModuleType("app.browser.browser_use_agent")
        fake_browser_module.BrowserUseAgent = BrokenAgent
        previous_module = sys.modules.get("app.browser.browser_use_agent")
        sys.modules["app.browser.browser_use_agent"] = fake_browser_module

        try:
            with tempfile.TemporaryDirectory() as temp_dir:
                repository = JobHunterRepository(
                    Path(temp_dir) / "jobhunter-uncertain.sqlite3"
                )
                message = {
                    "id": "gmail-uncertain-1",
                    "thread_id": "thread-uncertain-1",
                    "sender": "jobs@example.com",
                    "subject": "Analista",
                    "date": "Mon, 14 Dec 2026 09:00:00 -0300",
                }
                repository.enqueue([message])
                repository.mark_processing(message["id"])
                repository.complete(message, {
                    "is_job_opportunity": True,
                    "confidence": 96,
                    "company": "Empresa Exemplo",
                    "position": "Analista de operações",
                    "application_url": "https://jobs.example.com/vacancy/uncertain",
                })

                process_pending_applications(repository, limit=1)

                self.assertEqual(
                    repository.application_stats(),
                    {"uncertain": 1},
                )
                self.assertEqual(
                    repository.blocking_status_for_url(
                        "https://jobs.example.com/vacancy/uncertain",
                        "another-email",
                    ),
                    "uncertain",
                )
        finally:
            if previous_module is None:
                sys.modules.pop("app.browser.browser_use_agent", None)
            else:
                sys.modules["app.browser.browser_use_agent"] = previous_module


if __name__ == "__main__":
    unittest.main()
