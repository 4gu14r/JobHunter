import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.browser.stagehand_inspector import (
    PageFieldInventory,
    StagehandInspector,
)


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
        inspector = StagehandInspector()
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            worker_script = root / "worker.py"
            worker_script.write_text(
                "import json\\n"
                "import time\\n"
                "print(json.dumps({\"available\": True, "
                "\"cdp_url\": \"http://127.0.0.1:9222\"}), flush=True)\\n"
                "while True:\\n"
                "    time.sleep(1)\\n",
                encoding="utf-8",
            )

            with (
                patch.object(
                    StagehandInspector,
                    "_python",
                    return_value=Path(sys.executable),
                ),
                patch(
                    "app.browser.stagehand_inspector.STAGEHAND_WORKER",
                    worker_script,
                ),
            ):
                cdp_url = inspector.launch_browser(root)

                self.assertEqual(cdp_url, "http://127.0.0.1:9222")
                process = inspector._browser_worker
                self.assertIsNotNone(process)
                self.assertIsNone(process.poll())

                inspector.close_browser_worker()

                self.assertIsNotNone(process.poll())
                self.assertIsNone(inspector._browser_worker)


if __name__ == "__main__":
    unittest.main()
