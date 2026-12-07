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

    def enqueue(self, messages: list[dict[str, Any]]) -> int:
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
                    message.get("threadId"),
                    message.get("from", ""),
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
                SET status = 'pending',
                    updated_at = CURRENT_TIMESTAMP
                WHERE status = 'processing'
            """)
            return cursor.rowcount

    def next_pending(self) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute("""
                SELECT *
                FROM email_queue
                WHERE status = 'pending'
                ORDER BY enqueued_at ASC
                LIMIT 1
            """).fetchone()

        return dict(row) if row else None

    def mark_processing(self, message_id: str) -> None:
        with self._connect() as connection:
            connection.execute("""
                UPDATE email_queue
                SET status = 'processing',
                    attempts = attempts + 1,
                    updated_at = CURRENT_TIMESTAMP
                WHERE message_id = ?
            """, (message_id,))

    def complete(
        self,
        message: dict[str, Any],
        result: dict[str, Any],
    ) -> None:
        with self._connect() as connection:
            connection.execute("""
                INSERT OR REPLACE INTO processed_emails (
                    message_id, thread_id, sender, subject,
                    email_date, is_job_opportunity,
                    confidence, result_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                message["id"],
                message.get("thread_id"),
                message.get("sender", ""),
                message.get("subject", ""),
                message.get("date", ""),
                int(result.get("is_job_opportunity") is True),
                result.get("confidence"),
                json.dumps(result, ensure_ascii=False),
            ))

            connection.execute("""
                UPDATE email_queue
                SET status = 'completed',
                    last_error = NULL,
                    updated_at = CURRENT_TIMESTAMP
                WHERE message_id = ?
            """, (message["id"],))

    def mark_failed(
        self,
        message_id: str,
        error: str,
        retry: bool = True,
    ) -> None:
        with self._connect() as connection:
            connection.execute("""
                UPDATE email_queue
                SET status = ?,
                    last_error = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE message_id = ?
            """, (
                "pending" if retry else "failed",
                error[:2000],
                message_id,
            ))

    def queue_stats(self) -> dict[str, int]:
        with self._connect() as connection:
            rows = connection.execute("""
                SELECT status, COUNT(*) AS total
                FROM email_queue
                GROUP BY status
            """).fetchall()

        return {row["status"]: row["total"] for row in rows}

    def list_opportunities(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute("""
                SELECT *
                FROM processed_emails
                WHERE is_job_opportunity = 1
                ORDER BY analyzed_at DESC
            """).fetchall()

        results = []
        for row in rows:
            item = dict(row)
            item["result"] = json.loads(item.pop("result_json"))
            results.append(item)

        return results
