from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.database.repository import JobHunterRepository, canonicalize_application_url
from scripts.process_inbox import (
    move_processed_email_to_trash,
    repair_processed_email_trash,
)


class FakeGmail:
    def __init__(self, labels: dict[str, set[str]]):
        self.labels = labels
        self.trash_calls: list[str] = []

    def get_message_labels(self, message_id: str) -> set[str]:
        return set(self.labels[message_id])

    def trash_message(self, message_id: str) -> dict:
        self.trash_calls.append(message_id)
        self.labels[message_id] = {"TRASH"}
        return {"id": message_id, "labelIds": ["TRASH"]}


class TrashReconciliationTests(unittest.TestCase):
    def _repository(self, directory: str) -> JobHunterRepository:
        return JobHunterRepository(Path(directory) / "jobhunter.sqlite3")

    def _add_processed_email(
        self,
        repository: JobHunterRepository,
        message_id: str,
        subject: str,
    ) -> None:
        repository.complete(
            {
                "id": message_id,
                "thread_id": f"thread-{message_id}",
                "sender": "alerts@example.com",
                "subject": subject,
                "date": "Tue, 15 Dec 2026 10:00:00 -0300",
            },
            {
                "is_job_opportunity": False,
                "confidence": 100,
                "summary": "Mensagem processada para teste.",
            },
        )

    def test_legacy_migration_never_assumes_messages_are_trashed(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "legacy.sqlite3"
            with sqlite3.connect(database) as connection:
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
                        message_id, subject, is_job_opportunity, result_json
                    ) VALUES (?, ?, ?, ?)
                """, [
                    (
                        "old-gemini",
                        "Alerta de vaga",
                        1,
                        json.dumps({"summary": "Analisado pelo Gemini."}),
                    ),
                    (
                        "old-filter",
                        "Newsletter",
                        0,
                        json.dumps({"summary": "Descartado pelo filtro local: marketing."}),
                    ),
                ])

            repository = JobHunterRepository(database)
            with repository._connect() as connection:
                rows = connection.execute("""
                    SELECT message_id, trash_status
                    FROM processed_emails
                    ORDER BY message_id
                """).fetchall()

            self.assertEqual(
                [(row["message_id"], row["trash_status"]) for row in rows],
                [("old-filter", "pending"), ("old-gemini", "pending")],
            )

    def test_repair_moves_non_trashed_messages_and_confirms_existing_trash(self):
        with tempfile.TemporaryDirectory() as directory:
            repository = self._repository(directory)
            self._add_processed_email(repository, "inbox-1", "Alerta ainda na caixa")
            self._add_processed_email(repository, "trash-1", "Alerta já na lixeira")
            gmail = FakeGmail({
                "inbox-1": {"INBOX"},
                "trash-1": {"TRASH"},
            })

            totals = repair_processed_email_trash(gmail, repository)

            self.assertEqual(
                totals,
                {"already_in_trash": 1, "moved_to_trash": 1, "failed": 0},
            )
            self.assertEqual(gmail.trash_calls, ["inbox-1"])
            self.assertEqual(
                repository.pending_email_trash(),
                [],
            )
            stats = repository.triage_stats()
            self.assertEqual(stats["emails_trashed_confirmed"], 2)
            self.assertEqual(stats["emails_pending_trash"], 0)

    def test_move_does_not_mark_success_without_gmail_trash_confirmation(self):
        with tempfile.TemporaryDirectory() as directory:
            repository = self._repository(directory)
            self._add_processed_email(repository, "not-confirmed", "Alerta pendente")

            class UnconfirmedGmail:
                def trash_message(self, message_id: str) -> dict:
                    return {"id": message_id, "labelIds": ["INBOX"]}

                def get_message_labels(self, message_id: str) -> set[str]:
                    return {"INBOX"}

            success = move_processed_email_to_trash(
                UnconfirmedGmail(),
                repository,
                "not-confirmed",
            )

            self.assertFalse(success)
            self.assertEqual(
                repository.pending_email_trash(),
                ["not-confirmed"],
            )

    def test_opportunity_report_deduplicates_alerts_and_exposes_review_reasons(self):
        with tempfile.TemporaryDirectory() as directory:
            repository = self._repository(directory)
            messages = [
                (
                    "alert-1",
                    "Desenvolvedor Júnior",
                    {
                        "is_job_opportunity": True,
                        "company": "Empresa Exemplo",
                        "position": "Desenvolvedor Júnior",
                        "application_url": "https://www.linkedin.com/comm/jobs/view/4498601288/?trackingId=one&otpToken=secret-one&midSig=sig-one&eid=email-one",
                        "fit_assessment": {
                            "decision": "review",
                            "match_score": 60,
                            "confidence": 0.8,
                            "seniority": "junior",
                            "reasons": ["Pontuação abaixo do limite automático."],
                            "missing_requirements": ["Experiência com Java"],
                        },
                    },
                ),
                (
                    "alert-2",
                    "Outra notificação da mesma vaga",
                    {
                        "is_job_opportunity": True,
                        "company": "Empresa Exemplo",
                        "position": "Desenvolvedor Júnior",
                        "application_url": "https://www.linkedin.com/comm/jobs/view/4498601288/?midToken=token-two&ssid=ssid-two&trackingId=two",
                        "fit_assessment": {
                            "decision": "review",
                            "match_score": 60,
                            "confidence": 0.8,
                            "seniority": "junior",
                            "reasons": ["Pontuação abaixo do limite automático."],
                            "missing_requirements": ["Experiência com Java"],
                        },
                    },
                ),
            ]
            for message_id, subject, result in messages:
                repository.complete(
                    {
                        "id": message_id,
                        "subject": subject,
                        "sender": "jobs@example.com",
                    },
                    result,
                )

            self.assertEqual(
                canonicalize_application_url("https://www.linkedin.com/comm/jobs/view/4498601288/?trackingId=one&otpToken=secret-one&midSig=sig-one&eid=email-one"),
                canonicalize_application_url("https://www.linkedin.com/comm/jobs/view/4498601288/?midToken=token-two&ssid=ssid-two&trackingId=two"),
            )
            opportunities = repository.list_opportunities()

            self.assertEqual(
                len(opportunities),
                1,
                msg=f"O relatório não agrupou alertas da mesma URL: {opportunities!r}",
            )
            self.assertEqual(opportunities[0]["email_count"], 2)
            self.assertEqual(opportunities[0]["application_url"], "https://www.linkedin.com/comm/jobs/view/4498601288")
            self.assertNotIn("otpToken", opportunities[0]["application_url"])
            self.assertEqual(repository.triage_stats()["opportunities_identified"], 1)
            self.assertEqual(opportunities[0]["decision"], "review")
            self.assertIn(
                "Pontuação abaixo do limite automático.",
                opportunities[0]["reasons"],
            )


if __name__ == "__main__":
    unittest.main()
