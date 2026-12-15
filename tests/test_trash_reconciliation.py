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
        self.restore_calls: list[str] = []

    def get_message_labels(self, message_id: str) -> set[str]:
        return set(self.labels[message_id])

    def trash_message(self, message_id: str) -> dict:
        self.trash_calls.append(message_id)
        self.labels[message_id] = {"TRASH"}
        return {"id": message_id, "labelIds": ["TRASH"]}

    def restore_message_to_inbox(self, message_id: str) -> dict:
        self.restore_calls.append(message_id)
        self.labels[message_id] = {"INBOX"}
        return {"id": message_id, "labelIds": ["INBOX"]}


class TrashReconciliationTests(unittest.TestCase):
    def _repository(self, directory: str) -> JobHunterRepository:
        return JobHunterRepository(Path(directory) / "jobhunter.sqlite3")

    def _add_processed_email(
        self,
        repository: JobHunterRepository,
        message_id: str,
        subject: str,
        is_job_opportunity: bool = False,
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
                "is_job_opportunity": is_job_opportunity,
                "confidence": 100,
                "summary": "Mensagem processada para teste.",
                "application_url": (
                    "https://jobs.example.com/vaga/1" if is_job_opportunity else None
                ),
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
                [("old-filter", "pending_restore"), ("old-gemini", "pending")],
            )

            gmail = FakeGmail({
                "old-filter": {"TRASH"},
                "old-gemini": {"INBOX"},
            })
            totals = repair_processed_email_trash(gmail, repository)
            self.assertEqual(totals["non_jobs_restored_to_inbox"], 1)
            self.assertEqual(totals["eligible_moved_to_trash"], 1)
            self.assertEqual(gmail.labels["old-filter"], {"INBOX"})

    def test_repair_trashes_only_vacancies_and_restores_non_vacancies(self):
        with tempfile.TemporaryDirectory() as directory:
            repository = self._repository(directory)
            self._add_processed_email(
                repository, "job-inbox", "Alerta de vaga", is_job_opportunity=True
            )
            self._add_processed_email(
                repository, "job-trash", "Outra vaga", is_job_opportunity=True
            )
            self._add_processed_email(repository, "promo-trash", "Promoção de passagens")
            self._add_processed_email(repository, "newsletter-inbox", "Newsletter")
            repository.mark_email_trashed("promo-trash")

            gmail = FakeGmail({
                "job-inbox": {"INBOX"},
                "job-trash": {"TRASH"},
                "promo-trash": {"TRASH"},
                "newsletter-inbox": {"INBOX"},
            })

            totals = repair_processed_email_trash(gmail, repository)

            self.assertEqual(
                totals,
                {
                    "eligible_already_in_trash": 1,
                    "eligible_moved_to_trash": 1,
                    "eligible_failed": 0,
                    "non_jobs_restored_to_inbox": 1,
                    "non_jobs_already_safe": 0,
                    "non_jobs_restore_failed": 0,
                },
            )
            self.assertEqual(gmail.trash_calls, ["job-inbox"])
            self.assertEqual(gmail.restore_calls, ["promo-trash"])
            self.assertEqual(gmail.labels["promo-trash"], {"INBOX"})
            self.assertEqual(gmail.labels["newsletter-inbox"], {"INBOX"})
            self.assertEqual(repository.pending_email_trash(), [])
            stats = repository.triage_stats()
            self.assertEqual(stats["emails_trashed_confirmed"], 2)
            self.assertEqual(stats["emails_pending_trash"], 0)
            self.assertEqual(stats["emails_non_opportunities_awaiting_restore"], 0)

    def test_professional_notification_is_eligible_for_trash_but_not_a_vacancy(self):
        with tempfile.TemporaryDirectory() as directory:
            repository = self._repository(directory)
            self._add_processed_email(
                repository, "linkedin-invitation", "You have 1 new invitation"
            )
            self.assertTrue(
                repository.mark_professional_notification(
                    "linkedin-invitation", "Convite de conexão do LinkedIn"
                )
            )
            gmail = FakeGmail({"linkedin-invitation": {"INBOX"}})

            from scripts.process_inbox import move_processed_email_to_trash
            moved = move_processed_email_to_trash(
                gmail, repository, "linkedin-invitation"
            )

            self.assertTrue(moved)
            self.assertEqual(gmail.trash_calls, ["linkedin-invitation"])
            self.assertEqual(gmail.labels["linkedin-invitation"], {"TRASH"})
            with repository._connect() as connection:
                row = connection.execute(
                    "SELECT is_job_opportunity, email_category, trash_status "
                    "FROM processed_emails WHERE message_id = 'linkedin-invitation'"
                ).fetchone()
            self.assertEqual(row["is_job_opportunity"], 0)
            self.assertEqual(row["email_category"], "professional_notification")
            self.assertEqual(row["trash_status"], "trashed")
            self.assertEqual(repository.pending_email_trash(), [])
            self.assertEqual(
                repository.processed_non_opportunities_for_restore(),
                [],
            )

    def test_failed_transient_recovery_requires_explicit_message_selection(self):
        with tempfile.TemporaryDirectory() as directory:
            repository = self._repository(directory)
            repository.enqueue([
                {
                    "id": "amcom-failed",
                    "subject": "AMcom Sistemas de Informação Pessoa Analista de Dados Júnior",
                    "sender": "forwarder@example.com",
                },
                {
                    "id": "personal-failed",
                    "subject": "Minha conta pessoal",
                    "sender": "personal@example.com",
                },
            ])
            for message_id in ("amcom-failed", "personal-failed"):
                repository.mark_processing(message_id)
                repository.mark_failed(message_id, "503 UNAVAILABLE", retry=False)

            from app.ai.local_filter import detect_specific_job_alert
            candidates = repository.transient_failed_emails()
            selected = [
                row for row in candidates
                if detect_specific_job_alert(row["subject"], row["sender"])
            ]
            self.assertEqual(
                {row["message_id"] for row in selected},
                {"amcom-failed"},
            )
            self.assertTrue(repository.requeue_transient_failed_email("amcom-failed"))
            pending = repository.next_pending(message_ids=["amcom-failed"])
            self.assertEqual(pending["message_id"], "amcom-failed")
            self.assertIsNone(repository.next_pending(message_ids=[]))
            with repository._connect() as connection:
                personal = connection.execute(
                    "SELECT status FROM email_queue WHERE message_id = 'personal-failed'"
                ).fetchone()
            self.assertEqual(personal["status"], "failed")

    def test_move_does_not_mark_success_without_gmail_trash_confirmation(self):
        with tempfile.TemporaryDirectory() as directory:
            repository = self._repository(directory)
            self._add_processed_email(
                repository, "not-confirmed", "Alerta pendente", is_job_opportunity=True
            )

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

    def test_non_job_email_is_never_moved_to_trash(self):
        with tempfile.TemporaryDirectory() as directory:
            repository = self._repository(directory)
            self._add_processed_email(repository, "promo", "Promoção de passagens")
            gmail = FakeGmail({"promo": {"INBOX"}})

            moved = move_processed_email_to_trash(gmail, repository, "promo")

            self.assertFalse(moved)
            self.assertEqual(gmail.trash_calls, [])
            self.assertEqual(repository.pending_email_trash(), [])
            with repository._connect() as connection:
                status = connection.execute(
                    "SELECT trash_status FROM processed_emails WHERE message_id = 'promo'"
                ).fetchone()["trash_status"]
            self.assertEqual(status, "not_required")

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
