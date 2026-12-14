import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from scripts.doctor import _database_check, _profile_is_valid, _read_env_file


class DoctorTests(unittest.TestCase):
    def test_profile_validator_accepts_minimum_required_structure(self):
        profile = {
            "candidate": {},
            "education": [],
            "experience": [],
            "skills": [],
            "resumes": {},
        }
        valid, detail = _profile_is_valid(profile)
        self.assertTrue(valid)
        self.assertEqual(detail, "estrutura básica válida")

    def test_profile_validator_rejects_missing_sections(self):
        valid, detail = _profile_is_valid({"candidate": {}})
        self.assertFalse(valid)
        self.assertEqual(detail, "estrutura incompleta")

    def test_env_reader_returns_keys_without_logging_values(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            env_file = Path(temp_dir) / ".env"
            env_file.write_text(
                "# comment\nGOOGLE_API_KEY=super-secret-value\n"
                "export JOBHUNTER_ALLOW_GEMINI=true\n",
                encoding="utf-8",
            )
            values = _read_env_file(env_file)

        self.assertEqual(values["GOOGLE_API_KEY"], "super-secret-value")
        self.assertEqual(values["JOBHUNTER_ALLOW_GEMINI"], "true")

    def test_database_check_uses_existing_schema_without_writing(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "jobhunter.sqlite3"
            connection = sqlite3.connect(path)
            for table in ("email_queue", "processed_emails", "application_queue"):
                connection.execute(f"CREATE TABLE {table} (id TEXT)")
            connection.commit()
            connection.close()

            state, detail = _database_check(path)

            self.assertEqual(state, "OK")
            self.assertIn("somente leitura", detail.lower())
            connection = sqlite3.connect(path)
            tables = {
                row[0] for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            connection.close()
            self.assertEqual(
                tables,
                {"email_queue", "processed_emails", "application_queue"},
            )

    def test_database_check_does_not_create_missing_file(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "missing.sqlite3"
            state, detail = _database_check(path)
            self.assertEqual(state, "INFO")
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
