import tempfile
import unittest
from pathlib import Path

from app.database.repository import JobHunterRepository, canonicalize_application_url


class ApplicationQueueTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.repository = JobHunterRepository(
            Path(self.temp_dir.name) / "jobhunter-test.sqlite3"
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_enqueue_accepts_gmail_snake_case_metadata(self):
        added = self.repository.enqueue([{
            "id": "email-1",
            "thread_id": "thread-1",
            "sender": "alerts@example.com",
            "subject": "Nova vaga",
            "date": "Mon, 07 Dec 2026 08:00:00 -0300",
        }])

        self.assertEqual(added, 1)
        item = self.repository.next_pending()
        self.assertEqual(item["thread_id"], "thread-1")
        self.assertEqual(item["sender"], "alerts@example.com")

    def test_only_one_worker_can_claim_pending_email(self):
        message = {
            "id": "email-claim",
            "thread_id": "thread-claim",
            "sender": "alerts@example.com",
            "subject": "Nova vaga",
            "date": "today",
        }
        self.repository.enqueue([message])

        self.assertTrue(self.repository.mark_processing(message["id"]))
        self.assertFalse(self.repository.mark_processing(message["id"]))
        self.assertEqual(self.repository.queue_stats(), {"processing": 1})

    def test_job_email_completion_creates_one_application(self):
        message = {
            "id": "email-2",
            "thread_id": "thread-2",
            "sender": "alerts@example.com",
            "subject": "Vaga de analista",
            "date": "Mon, 07 Dec 2026 08:00:00 -0300",
        }
        self.repository.enqueue([message])
        self.repository.mark_processing("email-2")

        result = {
            "is_job_opportunity": True,
            "fit_assessment": {
                "decision": "apply",
                "match_score": 90,
                "confidence": 0.95,
                "seniority": "pleno",
                "reasons": ["Compatível com o perfil de teste."],
                "matched_skills": ["Python"],
                "missing_requirements": [],
            },
            "confidence": 95,
            "company": "Empresa Exemplo",
            "position": "Analista",
            "application_url": "https://jobs.example.com/vacancy/123",
        }
        self.repository.complete(message, result)

        item = self.repository.next_pending_application()
        self.assertEqual(item["message_id"], "email-2")
        self.assertEqual(item["application_url"], result["application_url"])
        self.assertEqual(item["result"]["position"], "Analista")

        # Re-completing an email must not create a second application row.
        self.repository.complete(message, result)
        self.assertEqual(self.repository.application_stats(), {"pending": 1})

    def test_application_url_is_canonicalized_when_queued(self):
        message = {"id": "email-canonical", "subject": "Vaga", "sender": "x", "date": "today"}
        self.repository.enqueue([message])
        self.repository.mark_processing(message["id"])
        self.repository.complete(message, {
            "is_job_opportunity": True,
            "fit_assessment": {
                "decision": "apply",
                "match_score": 90,
                "confidence": 0.95,
                "seniority": "pleno",
                "reasons": ["Compatível com o perfil de teste."],
                "matched_skills": ["Python"],
                "missing_requirements": [],
            },
            "company": "Empresa",
            "position": "Cargo",
            "application_url": "HTTPS://JOBS.EXAMPLE.COM:443/vacancy/123/#apply",
        })

        item = self.repository.next_pending_application()
        self.assertEqual(item["application_url"], "https://jobs.example.com/vacancy/123")
        self.assertEqual(
            canonicalize_application_url("https://jobs.example.com/vacancy/123/"),
            item["application_url"],
        )

    def test_existing_noncanonical_url_is_migrated_and_blocks_duplicate(self):
        message = {"id": "email-legacy", "subject": "Vaga", "sender": "x", "date": "today"}
        self.repository.enqueue([message])
        self.repository.mark_processing(message["id"])
        self.repository.complete(message, {
            "is_job_opportunity": True,
            "fit_assessment": {
                "decision": "apply",
                "match_score": 90,
                "confidence": 0.95,
                "seniority": "pleno",
                "reasons": ["Compatível com o perfil de teste."],
                "matched_skills": ["Python"],
                "missing_requirements": [],
            },
            "company": "Empresa",
            "position": "Cargo",
            "application_url": "https://jobs.example.com/vacancy/123/",
        })
        self.repository.mark_application_processing(message["id"])
        self.repository.finish_application(message["id"], "in_progress")
        with self.repository._connect() as connection:
            connection.execute(
                "UPDATE application_queue SET application_url = ? WHERE message_id = ?",
                ("HTTPS://JOBS.EXAMPLE.COM:443/vacancy/123/#details", message["id"]),
            )

        self.repository.initialize()

        self.assertEqual(
            self.repository.blocking_status_for_url(
                "https://jobs.example.com/vacancy/123", "another-message"
            ),
            "in_progress",
        )

    def test_in_progress_blocks_duplicate_application(self):
        message = {"id": "email-in-progress", "subject": "Vaga", "sender": "x", "date": "today"}
        self.repository.enqueue([message])
        self.repository.mark_processing(message["id"])
        self.repository.complete(message, {
            "is_job_opportunity": True,
            "fit_assessment": {
                "decision": "apply",
                "match_score": 90,
                "confidence": 0.95,
                "seniority": "pleno",
                "reasons": ["Compatível com o perfil de teste."],
                "matched_skills": ["Python"],
                "missing_requirements": [],
            },
            "company": "Empresa",
            "position": "Cargo",
            "application_url": "https://jobs.example.com/vacancy/789",
        })
        self.repository.mark_application_processing(message["id"])
        self.repository.finish_application(message["id"], "in_progress")

        self.assertEqual(
            self.repository.blocking_status_for_url(
                "https://JOBS.EXAMPLE.COM:443/vacancy/789/", "another-message"
            ),
            "in_progress",
        )

    def test_only_one_worker_can_claim_pending_application(self):
        message = {"id": "email-claim", "subject": "Vaga", "sender": "x", "date": "today"}
        self.repository.enqueue([message])
        self.repository.mark_processing(message["id"])
        self.repository.complete(message, {
            "is_job_opportunity": True,
            "fit_assessment": {
                "decision": "apply",
                "match_score": 90,
                "confidence": 0.95,
                "seniority": "pleno",
                "reasons": ["Compatível com o perfil de teste."],
                "matched_skills": ["Python"],
                "missing_requirements": [],
            },
            "company": "Empresa",
            "position": "Cargo",
            "application_url": "https://jobs.example.com/vacancy/claim",
        })

        self.assertTrue(self.repository.mark_application_processing(message["id"]))
        self.assertFalse(self.repository.mark_application_processing(message["id"]))
        self.assertEqual(self.repository.application_stats(), {"processing": 1})

    def test_interrupted_application_requires_review_not_automatic_replay(self):
        message = {"id": "email-3", "subject": "Vaga", "sender": "x", "date": "today"}
        self.repository.enqueue([message])
        self.repository.mark_processing("email-3")
        self.repository.complete(message, {
            "is_job_opportunity": True,
            "fit_assessment": {
                "decision": "apply",
                "match_score": 90,
                "confidence": 0.95,
                "seniority": "pleno",
                "reasons": ["Compatível com o perfil de teste."],
                "matched_skills": ["Python"],
                "missing_requirements": [],
            },
            "company": "Empresa",
            "position": "Cargo",
            "application_url": "https://jobs.example.com/123",
        })
        self.repository.mark_application_processing("email-3")

        recovered = self.repository.recover_interrupted_applications()

        self.assertEqual(recovered, 1)
        self.assertIsNone(self.repository.next_pending_application())
        self.assertEqual(self.repository.application_stats(), {"needs_review": 1})

    def test_application_log_records_start_and_otp_intervention(self):
        message = {
            "id": "email-log-otp",
            "subject": "Vaga com verificação",
            "sender": "jobs@example.com",
            "date": "today",
        }
        self.repository.enqueue([message])
        self.repository.mark_processing(message["id"])
        self.repository.complete(message, {
            "is_job_opportunity": True,
            "fit_assessment": {
                "decision": "apply",
                "match_score": 90,
                "confidence": 0.95,
                "seniority": "pleno",
                "reasons": ["Compatível com o perfil de teste."],
                "matched_skills": ["Python"],
                "missing_requirements": [],
            },
            "company": "Empresa Exemplo",
            "position": "Analista",
            "application_url": "https://jobs.example.com/apply/123",
        })

        self.assertTrue(self.repository.mark_application_processing(message["id"]))
        self.repository.finish_application(
            message["id"],
            "needs_intervention",
            report=(
                "STATUS: needs_intervention\n"
                "Portal: https://jobs.example.com\n"
                "Pendências: O portal exige código de verificação enviado por e-mail."
            ),
        )

        events = self.repository.list_application_logs(
            message_id=message["id"],
            limit=10,
        )
        self.assertIn("attempt_started", [event["event_type"] for event in events])
        final_event = events[0]
        self.assertEqual(final_event["reason_code"], "otp_required")
        self.assertEqual(final_event["stage"], "authentication")
        self.assertIn("não ler otp automaticamente", final_event["suggested_action"].lower())

        insights = self.repository.application_failure_insights()
        self.assertEqual(insights[0]["reason_code"], "otp_required")
        self.assertEqual(insights[0]["occurrences"], 1)

    def test_application_log_redacts_secrets_and_email_addresses(self):
        message = {
            "id": "email-log-redaction",
            "subject": "Vaga",
            "sender": "jobs@example.com",
            "date": "today",
        }
        self.repository.enqueue([message])
        self.repository.mark_processing(message["id"])
        self.repository.complete(message, {
            "is_job_opportunity": True,
            "fit_assessment": {
                "decision": "apply",
                "match_score": 90,
                "confidence": 0.95,
                "seniority": "pleno",
                "reasons": ["Compatível com o perfil de teste."],
                "matched_skills": ["Python"],
                "missing_requirements": [],
            },
            "company": "Empresa Exemplo",
            "position": "Analista",
            "application_url": "https://jobs.example.com/apply/124",
        })
        self.assertTrue(self.repository.mark_application_processing(message["id"]))

        self.repository.finish_application(
            message["id"],
            "failed",
            report=(
                "STATUS: failed\n"
                "Pendências: token: TOP_SECRET_VALUE; contato joao@example.com."
            ),
        )

        event = self.repository.list_application_logs(
            message_id=message["id"],
            limit=1,
        )[0]
        stored = " ".join(str(event.get(key) or "") for key in (
            "reason", "error_message", "evidence", "suggested_action"
        ))
        self.assertNotIn("TOP_SECRET_VALUE", stored)
        self.assertNotIn("joao@example.com", stored)
        self.assertIn("[REDACTED]", stored)
        self.assertIn("[EMAIL REDACTED]", stored)

    def test_successful_application_is_logged_separately_from_selection_completion(self):
        message = {
            "id": "email-log-success",
            "subject": "Vaga",
            "sender": "jobs@example.com",
            "date": "today",
        }
        self.repository.enqueue([message])
        self.repository.mark_processing(message["id"])
        self.repository.complete(message, {
            "is_job_opportunity": True,
            "fit_assessment": {
                "decision": "apply",
                "match_score": 90,
                "confidence": 0.95,
                "seniority": "pleno",
                "reasons": ["Compatível com o perfil de teste."],
                "matched_skills": ["Python"],
                "missing_requirements": [],
            },
            "company": "Empresa Exemplo",
            "position": "Analista",
            "application_url": "https://jobs.example.com/apply/125",
        })
        self.assertTrue(self.repository.mark_application_processing(message["id"]))
        self.repository.finish_application(
            message["id"],
            "registered_in_progress",
            report="STATUS: registered_in_progress\nPortal: https://jobs.example.com",
        )

        event = self.repository.list_application_logs(
            message_id=message["id"],
            limit=1,
        )[0]
        self.assertEqual(event["event_type"], "success")
        self.assertEqual(event["reason_code"], "registered_in_progress")
        self.assertIn("Não reenviar", event["suggested_action"])

    def test_duplicate_tracking_url_is_blocked_and_logged(self):
        first = {"id": "email-duplicate-1", "subject": "Vaga", "sender": "x", "date": "today"}
        second = {"id": "email-duplicate-2", "subject": "Vaga", "sender": "x", "date": "today"}

        for message in (first, second):
            self.repository.enqueue([message])
            self.repository.mark_processing(message["id"])
            self.repository.complete(message, {
                "is_job_opportunity": True,
            "fit_assessment": {
                "decision": "apply",
                "match_score": 90,
                "confidence": 0.95,
                "seniority": "pleno",
                "reasons": ["Compatível com o perfil de teste."],
                "matched_skills": ["Python"],
                "missing_requirements": [],
            },
                "company": "Empresa",
                "position": "Analista",
                "application_url": (
                    "https://jobs.example.com/vacancy/123"
                    if message["id"] == "email-duplicate-1"
                    else "HTTPS://JOBS.EXAMPLE.COM:443/vacancy/123/?utm_source=alert#apply"
                ),
            })

        self.assertEqual(self.repository.application_stats(), {"pending": 1})
        events = self.repository.list_application_logs(
            message_id="email-duplicate-2",
            limit=5,
        )
        self.assertEqual(events[0]["reason_code"], "duplicate_application_url")
        self.assertEqual(events[0]["status"], "skipped")

    def test_log_uses_actual_ats_domain_when_report_identifies_it(self):
        message = {"id": "email-ats-domain", "subject": "Vaga", "sender": "x", "date": "today"}
        self.repository.enqueue([message])
        self.repository.mark_processing(message["id"])
        self.repository.complete(message, {
            "is_job_opportunity": True,
            "fit_assessment": {
                "decision": "apply",
                "match_score": 90,
                "confidence": 0.95,
                "seniority": "pleno",
                "reasons": ["Compatível com o perfil de teste."],
                "matched_skills": ["Python"],
                "missing_requirements": [],
            },
            "company": "EY",
            "position": "Analista",
            "application_url": "https://www.linkedin.com/comm/jobs/view/123",
        })
        self.assertTrue(self.repository.mark_application_processing(message["id"]))
        self.repository.finish_application(
            message["id"],
            "needs_intervention",
            report=(
                "STATUS: needs_intervention\n"
                "Portal: EY Careers (SuccessFactors)\n"
                "Pendências: Domínio career5.successfactors.eu não autorizado."
            ),
        )
        event = self.repository.list_application_logs(
            message_id=message["id"],
            limit=1,
        )[0]
        self.assertEqual(event["portal_host"], "career5.successfactors.eu")
        self.assertEqual(event["reason_code"], "domain_not_authorized")

    def test_non_job_email_does_not_create_application(self):
        message = {"id": "email-4", "subject": "Marketing", "sender": "x", "date": "today"}
        self.repository.enqueue([message])
        self.repository.mark_processing("email-4")
        self.repository.complete(message, {"is_job_opportunity": False, "confidence": 100})
        self.assertEqual(self.repository.application_stats(), {})


    def _record_standalone_application(self, application_url, status="registered_in_progress"):
        with self.repository._connect() as connection:
            connection.execute("""
                CREATE TABLE application_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    company TEXT NOT NULL,
                    position TEXT NOT NULL,
                    application_url TEXT NOT NULL,
                    status TEXT NOT NULL
                )
            """)
            connection.execute("""
                INSERT INTO application_runs (
                    company, position, application_url, status
                ) VALUES (?, ?, ?, ?)
            """, (
                "G4F",
                "Assistente Técnico Administrativo",
                application_url,
                status,
            ))

    def test_new_email_does_not_queue_vacancy_already_registered_by_legacy_executor(self):
        registered_url = (
            "https://g4f.portaldetalentos.senior.com.br/"
            "vacancy/73d73f62-91e4-45ad-8d2e-0851826d96ea"
        )
        self._record_standalone_application(
            registered_url + "/?utm_source=alert#details"
        )
        message = {
            "id": "email-g4f-alert-again",
            "thread_id": "thread-g4f-alert-again",
            "sender": "alerts@example.com",
            "subject": "Nova vaga G4F",
            "date": "Mon, 15 Dec 2026 08:00:00 -0300",
        }
        self.repository.enqueue([message])
        self.repository.mark_processing(message["id"])

        self.repository.complete(message, {
            "is_job_opportunity": True,
            "fit_assessment": {
                "decision": "apply",
                "match_score": 90,
                "confidence": 0.95,
                "seniority": "pleno",
                "reasons": ["Compatível com o perfil de teste."],
                "matched_skills": ["Python"],
                "missing_requirements": [],
            },
            "company": "G4F",
            "position": "Assistente Técnico Administrativo",
            "application_url": registered_url,
        })

        self.assertEqual(self.repository.application_stats(), {})
        events = self.repository.list_application_logs(
            message_id=message["id"],
            limit=5,
        )
        self.assertEqual(events[0]["reason_code"], "prior_standalone_application")
        self.assertEqual(events[0]["status"], "skipped")
        self.assertIn("Não reenviar", events[0]["suggested_action"])

    def test_pending_queue_row_is_blocked_by_legacy_application_history(self):
        registered_url = (
            "https://g4f.portaldetalentos.senior.com.br/"
            "vacancy/73d73f62-91e4-45ad-8d2e-0851826d96ea"
        )
        self._record_standalone_application(registered_url)

        with self.repository._connect() as connection:
            connection.execute("""
                INSERT INTO application_queue (
                    message_id, application_url, company, position, result_json
                ) VALUES (?, ?, ?, ?, ?)
            """, (
                "already-pending",
                registered_url + "?utm_source=old-email",
                "G4F",
                "Assistente Técnico Administrativo",
                "{}",
            ))

        self.assertEqual(
            self.repository.blocking_status_for_url(
                registered_url,
                exclude_message_id="already-pending",
            ),
            "registered_in_progress",
        )


if __name__ == "__main__":
    unittest.main()
