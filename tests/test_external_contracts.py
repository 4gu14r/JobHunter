import sys
import types
import unittest


# The sandbox test image does not include OAuth client libraries. Stub only the
# imports needed to exercise deterministic Gmail pagination and schema checks.
def _install_gmail_import_stubs():
    dotenv = types.ModuleType("dotenv")
    dotenv.load_dotenv = lambda *args, **kwargs: None
    sys.modules.setdefault("dotenv", dotenv)

    gemini = types.ModuleType("app.ai.gemini")
    gemini.GeminiClient = object
    sys.modules.setdefault("app.ai.gemini", gemini)

    google = types.ModuleType("google")
    google_auth = types.ModuleType("google.auth")
    google_auth_transport = types.ModuleType("google.auth.transport")
    google_auth_requests = types.ModuleType("google.auth.transport.requests")
    google_auth_requests.Request = object
    google_auth_exceptions = types.ModuleType("google.auth.exceptions")
    google_auth_exceptions.RefreshError = RuntimeError
    google_oauth2 = types.ModuleType("google.oauth2")
    google_credentials = types.ModuleType("google.oauth2.credentials")
    google_credentials.Credentials = object
    google_auth_oauthlib = types.ModuleType("google_auth_oauthlib")
    google_auth_oauthlib_flow = types.ModuleType("google_auth_oauthlib.flow")
    google_auth_oauthlib_flow.InstalledAppFlow = object
    googleapiclient = types.ModuleType("googleapiclient")
    googleapiclient_discovery = types.ModuleType("googleapiclient.discovery")
    googleapiclient_discovery.build = lambda *args, **kwargs: None

    modules = {
        "google": google,
        "google.auth": google_auth,
        "google.auth.transport": google_auth_transport,
        "google.auth.transport.requests": google_auth_requests,
        "google.auth.exceptions": google_auth_exceptions,
        "google.oauth2": google_oauth2,
        "google.oauth2.credentials": google_credentials,
        "google_auth_oauthlib": google_auth_oauthlib,
        "google_auth_oauthlib.flow": google_auth_oauthlib_flow,
        "googleapiclient": googleapiclient,
        "googleapiclient.discovery": googleapiclient_discovery,
    }
    for name, module in modules.items():
        sys.modules.setdefault(name, module)


_install_gmail_import_stubs()

from app.ai.vacancy_analyzer import validate_analysis_result
from app.email.gmail import GmailConnector


class FakeRequest:
    def __init__(self, response):
        self.response = response

    def execute(self):
        return self.response


class FakeMessages:
    def __init__(self):
        self.calls = []
        self.responses = [
            {"messages": [{"id": "1"}, {"id": "2"}], "nextPageToken": "next"},
            {"messages": [{"id": "3"}, {"id": "4"}]},
        ]

    def list(self, **kwargs):
        self.calls.append(kwargs)
        return FakeRequest(self.responses.pop(0))


class FakeUsers:
    def __init__(self, messages):
        self._messages = messages

    def messages(self):
        return self._messages


class FakeService:
    def __init__(self, messages):
        self._users = FakeUsers(messages)

    def users(self):
        return self._users


class ExternalContractTests(unittest.TestCase):
    def test_gmail_list_message_ids_follows_pages_and_honors_limit(self):
        messages = FakeMessages()
        connector = GmailConnector()
        connector._service = FakeService(messages)

        result = connector.list_message_ids(query="newer_than:30d", max_results=3)

        self.assertEqual(result, [{"id": "1"}, {"id": "2"}, {"id": "3"}])
        self.assertEqual(messages.calls[0]["maxResults"], 3)
        self.assertNotIn("pageToken", messages.calls[0])
        self.assertEqual(messages.calls[1]["pageToken"], "next")
        self.assertEqual(messages.calls[1]["maxResults"], 1)

    def test_gemini_result_requires_complete_safe_schema(self):
        valid = {
            "is_job_opportunity": True,
            "confidence": 90,
            "company": "Empresa",
            "position": "Cargo",
            "location": None,
            "salary": None,
            "employment_type": None,
            "requirements": [],
            "benefits": [],
            "application_url": "https://example.com/job/1",
            "application_deadline": None,
            "summary": "Resumo",
            "missing_information": [],
        }
        self.assertIs(validate_analysis_result(valid), valid)

        invalid = dict(valid)
        invalid.pop("application_url")
        with self.assertRaisesRegex(ValueError, "campos obrigatórios"):
            validate_analysis_result(invalid)

    def test_gemini_result_rejects_invalid_types(self):
        valid = {
            "is_job_opportunity": True,
            "confidence": 101,
            "company": None,
            "position": None,
            "location": None,
            "salary": None,
            "employment_type": None,
            "requirements": [],
            "benefits": [],
            "application_url": None,
            "application_deadline": None,
            "summary": "",
            "missing_information": [],
        }
        with self.assertRaisesRegex(ValueError, "confidence"):
            validate_analysis_result(valid)


if __name__ == "__main__":
    unittest.main()
