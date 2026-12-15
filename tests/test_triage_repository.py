import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.database.repository import JobHunterRepository


FIT_APPLY = {
    "decision": "apply",
    "match_score": 90,
    "confidence": 0.9,
    "seniority": "junior",
    "reasons": ["Compatível."],
    "matched_skills": ["Python"],
    "missing_requirements": [],
}
FIT_SKIP = {
    "decision": "skip",
    "match_score": 35,
    "confidence": 0.9,
    "seniority": "senior",
    "reasons": ["Vaga sênior fora do nível autorizado."],
    "matched_skills": [],
    "missing_requirements": ["Experiência sênior"],
}


class TriageRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.repository = JobHunterRepository(
            Path(self.temp_dir.name) / "triage-test.sqlite3"
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def _process(self, message_id, result):
        message = {
            "id": message_id,
            "thread_id": f"thread-{message_id}",
            "sender": "jobs@example.com",
            "subject": "Alerta de vaga",
            "date": "today",
        }
        self.repository.enqueue([message])
        self.repository.mark_processing(message_id)
        self.repository.complete(message, result)

    def test_duplicate_alert_emails_count_as_one_distinct_opportunity(self):
        result = {
            "is_job_opportunity": True,
            "company": "Empresa",
            "position": "Desenvolvedor Python Pleno",
            "application_url": "https://jobs.example.com/vacancy/42?trackingId=one",
            "fit_assessment": FIT_APPLY,
        }
        self._process("alert-one", result)
        second = dict(result)
        second["application_url"] = "https://jobs.example.com/vacancy/42?trackingId=two"
        self._process("alert-two", second)

        stats = self.repository.triage_stats()
        self.assertEqual(stats["emails_analyzed"], 2)
        self.assertEqual(stats["opportunity_alerts"], 2)
        self.assertEqual(stats["opportunities_identified"], 1)
        self.assertEqual(stats["fit_apply"], 1)
        self.assertEqual(stats["applications"], {"pending": 1})

    def test_senior_opportunity_is_counted_but_not_queued(self):
        self._process("senior-email", {
            "is_job_opportunity": True,
            "company": "Empresa",
            "position": "Desenvolvedor Sênior",
            "application_url": "https://jobs.example.com/senior",
            "fit_assessment": FIT_SKIP,
        })

        self.assertIsNone(self.repository.next_pending_application())
        stats = self.repository.triage_stats()
        self.assertEqual(stats["emails_analyzed"], 1)
        self.assertEqual(stats["opportunities_identified"], 1)
        self.assertEqual(stats["fit_skip"], 1)
        self.assertEqual(stats["applications"], {})
        events = self.repository.list_application_logs(
            message_id="senior-email",
            limit=5,
        )
        self.assertEqual(events[0]["reason_code"], "profile_fit_rejected")

    def test_existing_database_receives_trash_status_column(self):
        db_path = Path(self.temp_dir.name) / "legacy.sqlite3"
        with sqlite3.connect(db_path) as connection:
            connection.execute("""
                CREATE TABLE processed_emails (
                    message_id TEXT PRIMARY KEY,
                    thread_id TEXT,
                    sender TEXT,
                    subject TEXT,
                    email_date TEXT,
                    analyzed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    is_job_opportunity INTEGER NOT NULL,
                    confidence INTEGER,
                    result_json TEXT NOT NULL
                )
            """)
            connection.executemany("""
                INSERT INTO processed_emails (
                    message_id, is_job_opportunity, result_json
                ) VALUES (?, 0, ?)
            """, [
                (
                    "legacy-filtered",
                    json.dumps({"summary": "Descartado pelo filtro local: marketing."}),
                ),
                (
                    "legacy-analyzed",
                    json.dumps({"summary": "Não é uma oportunidade de emprego."}),
                ),
            ])

        migrated = JobHunterRepository(db_path)
        self.assertEqual(migrated.pending_email_trash(), [])
        self.assertEqual(
            [
                row["message_id"]
                for row in migrated.processed_non_opportunities_for_restore()
            ],
            ["legacy-filtered", "legacy-analyzed"],
        )
        with migrated._connect() as connection:
            statuses = {
                row["message_id"]: row["trash_status"]
                for row in connection.execute(
                    "SELECT message_id, trash_status FROM processed_emails"
                )
            }
        self.assertEqual(statuses["legacy-filtered"], "pending_restore")
        self.assertEqual(statuses["legacy-analyzed"], "pending_restore")

    def test_email_trash_is_pending_until_gmail_confirms_success(self):
        self._process("trash-email", {
            "is_job_opportunity": True,
            "company": "Empresa",
            "position": "Analista de dados",
            "application_url": "https://jobs.example.com/trash-email",
            "confidence": 100,
        })
        self.assertEqual(self.repository.pending_email_trash(), ["trash-email"])
        self.repository.mark_email_trashed("trash-email")
        self.assertEqual(self.repository.pending_email_trash(), [])
        self.assertEqual(self.repository.triage_stats()["emails_pending_trash"], 0)

    def test_old_opportunity_can_be_reassessed_and_queued_only_after_approval(self):
        self._process("old-job", {
            "is_job_opportunity": True,
            "company": "Empresa",
            "position": "Desenvolvedor Python",
            "application_url": "https://jobs.example.com/python",
        })
        self.assertIsNone(self.repository.next_pending_application())
        old = self.repository.unassessed_opportunities()
        self.assertEqual(len(old), 1)
        self.assertEqual(old[0]["message_id"], "old-job")

        assessed = dict(old[0]["result"])
        assessed["fit_assessment"] = FIT_APPLY
        self.repository.save_opportunity_assessment("old-job", assessed)

        pending = self.repository.next_pending_application()
        self.assertIsNotNone(pending)
        self.assertEqual(pending["message_id"], "old-job")
        self.assertEqual(pending["result"]["fit_assessment"]["decision"], "apply")
        self.assertEqual(self.repository.unassessed_opportunities(), [])

    def test_reassessment_removes_old_unassessed_pending_row_from_execution(self):
        self._process("legacy-pending", {
            "is_job_opportunity": True,
            "company": "Empresa",
            "position": "Desenvolvedor",
            "application_url": "https://jobs.example.com/legacy",
            "fit_assessment": FIT_APPLY,
        })
        with self.repository._connect() as connection:
            connection.execute(
                "UPDATE processed_emails SET result_json = ? WHERE message_id = ?",
                (json.dumps({
                    "is_job_opportunity": True,
                    "company": "Empresa",
                    "position": "Desenvolvedor",
                    "application_url": "https://jobs.example.com/legacy",
                }), "legacy-pending"),
            )
            connection.execute(
                "UPDATE application_queue SET result_json = ? WHERE message_id = ?",
                (json.dumps({
                    "is_job_opportunity": True,
                    "company": "Empresa",
                    "position": "Desenvolvedor",
                    "application_url": "https://jobs.example.com/legacy",
                }), "legacy-pending"),
            )

        old = self.repository.unassessed_opportunities()
        self.assertEqual(old[0]["message_id"], "legacy-pending")
        assessed = dict(old[0]["result"])
        assessed["fit_assessment"] = FIT_SKIP
        self.repository.save_opportunity_assessment("legacy-pending", assessed)

        self.assertIsNone(self.repository.next_pending_application())
        self.assertEqual(self.repository.application_stats(), {"not_eligible": 1})


if __name__ == "__main__":
    unittest.main()
