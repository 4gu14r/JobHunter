from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATABASE_PATH = PROJECT_ROOT / "data" / "jobhunter.sqlite3"


def canonicalize_application_url(application_url: str) -> str:
    """Return a stable identity for an application URL."""
    value = (application_url or "").strip()
    parsed = urlsplit(value)
    if not parsed.scheme or not parsed.netloc:
        return value

    scheme = parsed.scheme.lower()
    hostname = (parsed.hostname or "").lower()
    try:
        port = parsed.port
    except ValueError:
        port = None

    userinfo = ""
    if parsed.username is not None:
        userinfo = parsed.username
        if parsed.password is not None:
            userinfo += f":{parsed.password}"
        userinfo += "@"

    host = f"[{hostname}]" if ":" in hostname and not hostname.startswith("[") else hostname
    authority = f"{userinfo}{host}"
    is_default_port = (scheme == "https" and port == 443) or (scheme == "http" and port == 80)
    if port is not None and not is_default_port:
        authority += f":{port}"

    path = parsed.path or "/"
    if len(path) > 1:
        path = path.rstrip("/")

    # Remove only well-known analytics/tracking parameters. Vacancy IDs and
    # functional application parameters remain part of the URL identity.
    tracking_names = {
        "trk", "trackingid", "refid", "lipi", "licu", "midtoken",
        "midsig", "originalsubdomain", "campaignid", "sourceid",
        "eBP".casefold(),
    }
    query_items = [
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if not key.casefold().startswith("utm_")
        and key.casefold() not in tracking_names
    ]
    canonical_query = urlencode(query_items, doseq=True)

    return urlunsplit((scheme, authority, path, canonical_query, ""))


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
            self._canonicalize_existing_application_urls(connection)

    @staticmethod
    def _canonicalize_existing_application_urls(connection: sqlite3.Connection) -> None:
        rows = connection.execute(
            "SELECT message_id, application_url FROM application_queue"
        ).fetchall()
        for row in rows:
            canonical = canonicalize_application_url(row["application_url"])
            if canonical != row["application_url"]:
                connection.execute(
                    "UPDATE application_queue SET application_url = ? WHERE message_id = ?",
                    (canonical, row["message_id"]),
                )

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
                    message.get("thread_id") or message.get("threadId"),
                    message.get("sender") or message.get("from", ""),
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

    def recover_interrupted_applications(self, stale_after_minutes: int = 30) -> int:
        """Move only stale processing rows to review; never replay an uncertain send.

        The agent may legitimately spend several minutes in a multi-step portal.
        A timestamp threshold prevents another watch cycle/worker from treating
        a still-running browser session as abandoned.
        """
        if stale_after_minutes < 1:
            raise ValueError("stale_after_minutes deve ser maior que zero.")

        with self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE application_queue
                SET status = 'needs_review',
                    last_error = 'Execução interrompida; verificar o portal antes de tentar novamente.',
                    updated_at = CURRENT_TIMESTAMP
                WHERE status = 'processing'
                  AND updated_at <= datetime('now', ?)
                """,
                (f"-{stale_after_minutes} minutes",),
            )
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

    def mark_processing(self, message_id: str) -> bool:
        with self._connect() as connection:
            cursor = connection.execute("""
                UPDATE email_queue
                SET status = 'processing', attempts = attempts + 1,
                    updated_at = CURRENT_TIMESTAMP
                WHERE message_id = ?
                  AND status = 'pending'
            """, (message_id,))
        return cursor.rowcount == 1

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
            if result.get("is_job_opportunity") is True and isinstance(application_url, str) and application_url.strip():
                application_url = canonicalize_application_url(application_url)
                connection.execute("""
                    INSERT OR IGNORE INTO application_queue (
                        message_id, application_url, company, position, result_json
                    ) VALUES (?, ?, ?, ?, ?)
                """, (
                    message["id"],
                    application_url.strip(),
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

    def blocking_status_for_url(self, application_url: str, exclude_message_id: str) -> str | None:
        application_url = canonicalize_application_url(application_url)
        with self._connect() as connection:
            row = connection.execute("""
                SELECT status FROM application_queue
                WHERE application_url = ?
                  AND message_id != ?
                  AND status IN (
                    'registered_in_progress', 'submitted_confirmed',
                    'processing', 'in_progress', 'needs_review', 'draft_saved',
                    'needs_intervention', 'uncertain'
                  )
                ORDER BY updated_at DESC
                LIMIT 1
            """, (application_url, exclude_message_id)).fetchone()
        return row["status"] if row else None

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

    def claim_next_pending_application(self) -> dict[str, Any] | None:
        """Atomically claim one URL and prevent concurrent duplicate applications.

        The write lock covers both duplicate detection and the transition to
        processing, so separate workers cannot claim two emails for the same URL.
        """
        blocking = (
            "registered_in_progress",
            "submitted_confirmed",
            "processing",
            "in_progress",
            "needs_review",
            "draft_saved",
            "needs_intervention",
            "uncertain",
        )
        placeholders = ", ".join("?" for _ in blocking)

        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")

            while True:
                row = connection.execute(
                    """
                    SELECT * FROM application_queue
                    WHERE status = 'pending'
                    ORDER BY enqueued_at ASC
                    LIMIT 1
                    """
                ).fetchone()

                if row is None:
                    return None

                prior = connection.execute(
                    f"""
                    SELECT message_id, status
                    FROM application_queue
                    WHERE application_url = ?
                      AND message_id != ?
                      AND status IN ({placeholders})
                    ORDER BY updated_at DESC
                    LIMIT 1
                    """,
                    (row["application_url"], row["message_id"], *blocking),
                ).fetchone()

                if prior is not None:
                    prior_status = prior["status"]
                    duplicate_status = (
                        prior_status
                        if prior_status in {
                            "registered_in_progress",
                            "submitted_confirmed",
                        }
                        else "needs_review"
                    )
                    reason = (
                        "URL duplicada bloqueada atomicamente. "
                        f"Registro relacionado: {prior['message_id']} "
                        f"(estado: {prior_status}). Nenhum segundo envio foi iniciado."
                    )
                    connection.execute(
                        """
                        UPDATE application_queue
                        SET status = ?, report = ?, updated_at = CURRENT_TIMESTAMP
                        WHERE message_id = ? AND status = 'pending'
                        """,
                        (duplicate_status, reason, row["message_id"]),
                    )
                    continue

                cursor = connection.execute(
                    """
                    UPDATE application_queue
                    SET status = 'processing', attempts = attempts + 1,
                        last_error = NULL, updated_at = CURRENT_TIMESTAMP
                    WHERE message_id = ? AND status = 'pending'
                    """,
                    (row["message_id"],),
                )
                if cursor.rowcount != 1:
                    continue

                item = dict(row)
                item["result"] = json.loads(item.pop("result_json"))
                return item

    def mark_application_processing(self, message_id: str) -> bool:
        with self._connect() as connection:
            cursor = connection.execute("""
                UPDATE application_queue
                SET status = 'processing', attempts = attempts + 1,
                    last_error = NULL, updated_at = CURRENT_TIMESTAMP
                WHERE message_id = ? AND status = 'pending'
            """, (message_id,))
        return cursor.rowcount == 1

    def finish_application(
        self,
        message_id: str,
        status: str,
        report: str = "",
        error: str | None = None,
    ) -> None:
        allowed = {
            "submitted_confirmed", "needs_intervention", "draft_saved",
            "registered_in_progress", "in_progress", "uncertain", "failed",
            "needs_review",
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
