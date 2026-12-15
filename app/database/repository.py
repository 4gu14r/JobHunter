from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATABASE_PATH = PROJECT_ROOT / "data" / "jobhunter.sqlite3"


class JobHunterRepository:
    def __init__(self, database_path: Path = DATABASE_PATH) -> None:
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA busy_timeout=30000")
        return connection

    def initialize(self) -> None:
        with self._connect() as connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS processed_emails (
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

            connection.execute("""
                CREATE TABLE IF NOT EXISTS email_queue (
                    message_id TEXT PRIMARY KEY,
                    thread_id TEXT,
                    sender TEXT,
                    subject TEXT,
                    email_date TEXT,
                    status TEXT NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT,
                    enqueued_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
            """)

            # Separate application lifecycle from email-analysis lifecycle.
            # A processed email must not be mistaken for a submitted application.
            connection.execute("""
                CREATE TABLE IF NOT EXISTS application_queue (
                    message_id TEXT PRIMARY KEY,
                    application_url TEXT NOT NULL,
                    company TEXT,
                    position TEXT,
                    result_json TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    report TEXT,
                    last_error TEXT,
                    enqueued_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
            """)

    def enqueue(self, messages: list[dict[str, Any]]) -> int:
        """Queue Gmail message metadata, accepting both legacy and snake_case keys."""
        added = 0
        with self._connect() as connection:
            for message in messages:
                cursor = connection.execute("""
                    INSERT OR IGNORE INTO email_queue (
                        message_id, thread_id, sender, subject, email_date
                    )
                    SELECT ?, ?, ?, ?, ?
                    WHERE NOT EXISTS (
                        SELECT 1 FROM processed_emails WHERE message_id = ?
                    )
                """, (
                    message["id"],
                    message.get("thread_id") or message.get("thread_id") or message.get("threadId"),
                    message.get("sender") or message.get("sender") or message.get("from", ""),
                    message.get("subject", ""),
                    message.get("date", ""),
                    message["id"],
                ))
                added += cursor.rowcount
        return added

    def recover_interrupted(self) -> int:
        with self._connect() as connection:
            cursor = connection.execute("""
                UPDATE email_queue
                SET status = 'pending', updated_at = CURRENT_TIMESTAMP
                WHERE status = 'processing'
            """)
            return cursor.rowcount

    def recover_interrupted_applications(self) -> int:
        """Never blindly replay an application interrupted during submission."""
        with self._connect() as connection:
            cursor = connection.execute("""
                UPDATE application_queue
                SET status = 'needs_review',
                    last_error = 'Execução interrompida; verificar o portal antes de tentar novamente.',
                    updated_at = CURRENT_TIMESTAMP
                WHERE status = 'processing'
            """)
            return cursor.rowcount

    def next_pending(self) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute("""
                SELECT * FROM email_queue
                WHERE status = 'pending'
                ORDER BY enqueued_at ASC
                LIMIT 1
            """).fetchone()
        return dict(row) if row else None

    def mark_processing(self, message_id: str) -> None:
        with self._connect() as connection:
            connection.execute("""
                UPDATE email_queue
                SET status = 'processing', attempts = attempts + 1,
                    updated_at = CURRENT_TIMESTAMP
                WHERE message_id = ?
            """, (message_id,))

    def complete(self, message: dict[str, Any], result: dict[str, Any]) -> None:
        with self._connect() as connection:
            connection.execute("""
                INSERT OR REPLACE INTO processed_emails (
                    message_id, thread_id, sender, subject, email_date,
                    is_job_opportunity, confidence, result_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                message["id"],
                message.get("thread_id") or message.get("threadId"),
                message.get("sender") or message.get("from", ""),
                message.get("subject", ""),
                message.get("date", ""),
                int(result.get("is_job_opportunity") is True),
                result.get("confidence"),
                json.dumps(result, ensure_ascii=False),
            ))

            connection.execute("""
                UPDATE email_queue
                SET status = 'completed', last_error = NULL,
                    updated_at = CURRENT_TIMESTAMP
                WHERE message_id = ?
            """, (message["id"],))

            application_url = result.get("application_url")
            if (
                result.get("is_job_opportunity") is True
                and isinstance(application_url, str)
                and application_url.strip()
            ):
                application_url = application_url.strip()
                duplicate = connection.execute(
                    "SELECT 1 FROM application_queue "
                    "WHERE application_url = ? LIMIT 1",
                    (application_url,),
                ).fetchone()

                if duplicate is None:
                    connection.execute("""
                        INSERT OR IGNORE INTO application_queue (
                            message_id, application_url, company, position, result_json
                        ) VALUES (?, ?, ?, ?, ?)
                    """, (
                        message["id"],
                        application_url,
                        result.get("company"),
                        result.get("position"),
                        json.dumps(result, ensure_ascii=False),
                    ))


    def mark_failed(self, message_id: str, error: str, retry: bool = True) -> None:
        with self._connect() as connection:
            connection.execute("""
                UPDATE email_queue
                SET status = ?, last_error = ?, updated_at = CURRENT_TIMESTAMP
                WHERE message_id = ?
            """, ("pending" if retry else "failed", error[:2000], message_id))

    def next_pending_application(self) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute("""
                SELECT * FROM application_queue
                WHERE status = 'pending'
                ORDER BY enqueued_at ASC
                LIMIT 1
            """).fetchone()
        if not row:
            return None
        item = dict(row)
        item["result"] = json.loads(item.pop("result_json"))
        return item

    def mark_application_processing(self, message_id: str) -> None:
        with self._connect() as connection:
            connection.execute("""
                UPDATE application_queue
                SET status = 'processing', attempts = attempts + 1,
                    last_error = NULL, updated_at = CURRENT_TIMESTAMP
                WHERE message_id = ? AND status = 'pending'
            """, (message_id,))

    def finish_application(
        self,
        message_id: str,
        status: str,
        report: str = "",
        error: str | None = None,
    ) -> None:
        allowed = {
            "submitted_confirmed", "registered_in_progress",
            "needs_intervention", "draft_saved", "in_progress",
            "uncertain", "failed", "needs_review",
        }
        if status not in allowed:
            status = "uncertain"
        with self._connect() as connection:
            connection.execute("""
                UPDATE application_queue
                SET status = ?, report = ?, last_error = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE message_id = ?
            """, (status, report[:12000], error[:2000] if error else None, message_id))

    def application_stats(self) -> dict[str, int]:
        with self._connect() as connection:
            rows = connection.execute("""
                SELECT status, COUNT(*) AS total
                FROM application_queue GROUP BY status
            """).fetchall()
        return {row["status"]: row["total"] for row in rows}

    def queue_stats(self) -> dict[str, int]:
        with self._connect() as connection:
            rows = connection.execute("""
                SELECT status, COUNT(*) AS total
                FROM email_queue GROUP BY status
            """).fetchall()
        return {row["status"]: row["total"] for row in rows}

    def enqueue_existing_opportunities(self) -> int:
        """Move oportunidades já analisadas para a fila, sem duplicar candidaturas."""
        import unicodedata
        from urllib.parse import urlsplit

        def normalize(value: Any) -> str:
            text = unicodedata.normalize("NFKD", str(value or ""))
            text = "".join(c for c in text if not unicodedata.combining(c))
            return " ".join(text.casefold().split())

        added = 0

        with self._connect() as connection:
            rows = connection.execute("""
                SELECT p.message_id, p.result_json
                FROM processed_emails p
                LEFT JOIN application_queue q ON q.message_id = p.message_id
                WHERE p.is_job_opportunity = 1
                  AND q.message_id IS NULL
                ORDER BY p.confidence DESC, p.analyzed_at DESC
            """).fetchall()

            existing_urls = {
                row["application_url"]
                for row in connection.execute("""
                    SELECT application_url FROM application_queue
                    WHERE application_url IS NOT NULL
                """).fetchall()
            }

            tables = {
                row["name"]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }

            previous_applications = set()

            # Não repetir vagas que já possuem execução registrada.
            for table in ("application_runs", "application_progress"):
                if table not in tables:
                    continue

                previous_rows = connection.execute(
                    f'SELECT company, position FROM "{table}"'
                ).fetchall()

                for previous in previous_rows:
                    pair = (
                        normalize(previous["company"]),
                        normalize(previous["position"]),
                    )
                    if all(pair):
                        previous_applications.add(pair)

            for row in rows:
                try:
                    result = json.loads(row["result_json"])
                except (TypeError, json.JSONDecodeError):
                    continue

                if not isinstance(result, dict):
                    continue

                url = result.get("application_url")
                if not isinstance(url, str) or not url.strip():
                    continue

                url = url.strip()
                parsed = urlsplit(url)

                if parsed.scheme.lower() != "https" or not parsed.hostname:
                    continue

                company = str(result.get("company") or "").strip()
                position = str(result.get("position") or "").strip()

                if not company or not position:
                    continue

                pair = (normalize(company), normalize(position))

                # A vaga G4F já tem histórico próprio: não criar outra inscrição.
                if pair in previous_applications:
                    continue

                if url in existing_urls:
                    continue

                cursor = connection.execute("""
                    INSERT OR IGNORE INTO application_queue (
                        message_id, application_url, company, position, result_json
                    ) VALUES (?, ?, ?, ?, ?)
                """, (
                    row["message_id"],
                    url,
                    company,
                    position,
                    json.dumps(result, ensure_ascii=False),
                ))

                if cursor.rowcount:
                    added += 1
                    existing_urls.add(url)

        return added


    def list_opportunities(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute("""
                SELECT * FROM processed_emails
                WHERE is_job_opportunity = 1
                ORDER BY analyzed_at DESC
            """).fetchall()

        results = []
        for row in rows:
            item = dict(row)
            item["result"] = json.loads(item.pop("result_json"))
            results.append(item)
        return results
