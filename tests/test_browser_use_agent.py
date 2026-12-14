import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.browser.browser_use_agent import BrowserUseAgent, validate_application_url


class BrowserUseAgentTests(unittest.TestCase):
    def test_application_agent_uses_visual_browser_and_persistent_profile(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            profile_dir = Path(temp_dir) / "browser-profile"
            browser = Mock()
            history = Mock()
            history.final_result.return_value = (
                "STATUS: registered_in_progress\n"
                "Candidatura registrada no histórico do portal."
            )
            agent_instance = Mock()
            agent_instance.run_sync.return_value = history

            with patch.dict(os.environ, {
                "GOOGLE_API_KEY": "test-key-not-a-real-secret",
                "GEMINI_MODEL": "gemini-test",
                "JOBHUNTER_HEADLESS": "true",
                "JOBHUNTER_APPLY_MAX_STEPS": "7",
                "JOBHUNTER_APPLY_TIMEOUT": "60",
            }, clear=True):
                with (
                    patch("app.browser.browser_use_agent.PROFILE_DIR", profile_dir),
                    patch("app.browser.browser_use_agent.load_profile", return_value={
                        "candidate": {},
                        "education": [],
                        "experience": [],
                        "skills": [],
                    }),
                    patch("app.browser.browser_use_agent.select_resume", return_value=SimpleNamespace(
                        path=None,
                        reason="Nenhum currículo de teste selecionado.",
                    )),
                    patch("app.browser.browser_use_agent.Browser", return_value=browser) as browser_factory,
                    patch("app.browser.browser_use_agent.Agent", return_value=agent_instance) as agent_factory,
                    patch("app.browser.browser_use_agent.create_rate_limited_google_model", return_value="fake-llm"),
                    patch("app.browser.browser_use_agent.create_application_tools", return_value="fake-tools"),
                ):
                    worker = BrowserUseAgent()
                    result = worker.apply_to_vacancy(
                        "https://jobs.example.com/vacancy/123",
                        {
                            "company": "Empresa de teste",
                            "position": "Analista",
                            "summary": "Vaga de teste.",
                            "requirements": [],
                        },
                    )

            self.assertEqual(result["status"], "registered_in_progress")
            browser_kwargs = browser_factory.call_args.kwargs
            self.assertTrue(browser_kwargs["headless"])
            self.assertEqual(browser_kwargs["user_data_dir"], str(profile_dir))
            self.assertIn("localhost", browser_kwargs["prohibited_domains"])
            self.assertTrue(browser_kwargs["block_ip_addresses"])

            agent_kwargs = agent_factory.call_args.kwargs
            self.assertTrue(agent_kwargs["use_vision"])
            self.assertEqual(agent_kwargs["browser"], browser)
            self.assertIn("LINK ORIGINAL:", agent_kwargs["task"])
            self.assertIn("https://jobs.example.com/vacancy/123", agent_kwargs["task"])
            self.assertEqual(
                agent_instance.run_sync.call_args.kwargs,
                {"max_steps": 7, "timeout": 60},
            )

    def test_application_agent_can_open_visible_browser_for_assisted_run(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.dict(os.environ, {
                "GOOGLE_API_KEY": "test-key",
                "JOBHUNTER_HEADLESS": "false",
            }, clear=True):
                with (
                    patch("app.browser.browser_use_agent.PROFILE_DIR", Path(temp_dir) / "profile"),
                    patch("app.browser.browser_use_agent.load_profile", return_value={
                        "candidate": {}, "education": [], "experience": [], "skills": [],
                    }),
                    patch("app.browser.browser_use_agent.select_resume", return_value=SimpleNamespace(
                        path=None, reason="teste"
                    )),
                    patch("app.browser.browser_use_agent.Browser") as browser_factory,
                    patch("app.browser.browser_use_agent.Agent") as agent_factory,
                    patch("app.browser.browser_use_agent.create_rate_limited_google_model"),
                    patch("app.browser.browser_use_agent.create_application_tools"),
                ):
                    agent_factory.return_value.run_sync.return_value.final_result.return_value = (
                        "STATUS: needs_intervention\nLogin pendente."
                    )
                    worker = BrowserUseAgent()
                    worker.apply_to_vacancy(
                        "https://jobs.example.com/vacancy/456",
                        {"company": "Empresa", "position": "Auxiliar"},
                    )

            self.assertFalse(browser_factory.call_args.kwargs["headless"])

    def test_application_url_rejects_local_and_non_https_destinations(self):
        for url in (
            "http://jobs.example.com/vacancy/1",
            "https://localhost/login",
            "https://127.0.0.1/admin",
            "https://user:password@jobs.example.com/vacancy/1",
        ):
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    validate_application_url(url)


if __name__ == "__main__":
    unittest.main()
