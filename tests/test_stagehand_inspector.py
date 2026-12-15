import io
import selectors
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from app.browser.stagehand_inspector import (
    PageFieldInventory,
    StagehandInspector,
)


class ImmediateSelector:
    def __init__(self):
        self.registered = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def register(self, fileobj, events):
        self.registered = (fileobj, events)

    def select(self, timeout=None):
        if self.registered is None:
            return []
        return [(self.registered[0], self.registered[1])]


class StagehandInspectorTests(unittest.TestCase):
    def test_inventory_schema_keeps_requiredness_and_options(self):
        inventory = PageFieldInventory.model_validate({
            "page_title": "Candidatura",
            "page_url": "https://jobs.example.com/apply",
            "page_purpose": "Formulário de candidatura",
            "fields": [{
                "label": "Estado",
                "field_type": "select",
                "required": True,
                "name": "state",
                "placeholder": "Selecione",
                "value_present": False,
                "options": ["Distrito Federal", "Goiás"],
            }],
            "visible_validation_errors": [],
            "primary_actions": ["Continuar"],
        })

        self.assertTrue(inventory.fields[0].required)
        self.assertEqual(inventory.fields[0].options, ["Distrito Federal", "Goiás"])

    def test_missing_isolated_environment_keeps_browser_use_fallback(self):
        inspector = StagehandInspector()
        with patch.object(StagehandInspector, "_python", return_value=None):
            self.assertIsNone(inspector.launch_browser(Path("/tmp/profile")))
            result = inspector.inspect_fields("http://127.0.0.1:9222")

        self.assertFalse(result["available"])
        self.assertIn("não instalado", result["reason"])

    def test_missing_cdp_endpoint_does_not_request_stagehand_worker(self):
        inspector = StagehandInspector()
        with patch.object(inspector, "_run_worker") as worker:
            result = inspector.inspect_fields(None)

        worker.assert_not_called()
        self.assertFalse(result["available"])

    def test_launch_keeps_worker_and_close_stops_it(self):
        process = Mock()
        process.stdout = io.StringIO(
            '{"available": true, "cdp_url": "http://127.0.0.1:9222"}\\n'
        )
        process.poll.return_value = None

        inspector = StagehandInspector()
        with (
            patch.object(
                StagehandInspector,
                "_python",
                return_value=Path("/fake/stagehand-python"),
            ),
            patch(
                "app.browser.stagehand_inspector.STAGEHAND_WORKER",
                Path("/fake/stagehand_worker.py"),
            ),
            patch(
                "app.browser.stagehand_inspector.subprocess.Popen",
                return_value=process,
            ) as popen,
            patch(
                "app.browser.stagehand_inspector.selectors.DefaultSelector",
                return_value=ImmediateSelector(),
            ),
            tempfile.TemporaryDirectory() as profile,
        ):
            cdp_url = inspector.launch_browser(Path(profile))

            self.assertEqual(cdp_url, "http://127.0.0.1:9222")
            self.assertIs(inspector._browser_worker, process)
            self.assertIn("--keep-process", popen.call_args.args[0])

            inspector.close_browser_worker()

        process.terminate.assert_called_once()
        process.wait.assert_called_once_with(timeout=5)
        self.assertIsNone(inspector._browser_worker)


if __name__ == "__main__":
    unittest.main()
