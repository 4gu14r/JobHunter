import unittest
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

    def test_inspection_without_gemini_key_degrades_without_blocking(self):
        inspector = StagehandInspector()
        inspector.api_key = ""

        result = inspector.inspect_fields("http://127.0.0.1:9222")

        self.assertFalse(result["available"])
        self.assertIn("Chave Gemini", result["reason"])

    def test_missing_stagehand_sdk_is_reported_before_launch(self):
        with patch(
            "app.browser.stagehand_inspector.self_api_available",
            return_value=False,
        ):
            with self.assertRaisesRegex(RuntimeError, "SDK Stagehand"):
                StagehandInspector.launch_browser.__func__(None, None)


if __name__ == "__main__":
    unittest.main()
