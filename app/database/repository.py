from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.database.application_logs import (
    diagnose_application_result,
    fetch_application_failure_insights,
    fetch_application_logs,
    initialize_application_logs,
    insert_application_log,
)


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATABASE_PATH = PROJECT_ROOT / "data" / "jobhunter.sqlite3"


_TRACKING_QUERY_KEYS = {
    "fbclid", "gclid", "lipi", "midtoken", "refid",
    "trackingid", "trk", "trkemail", "source",
}


def canonicalize_application_url(url: str) -> str:
    """Remove rastreamento de URL sem descartar parâmetros funcionais do ATS."""
    value = str(url or "").strip()
    parsed = urlsplit(value)
    scheme = parsed.scheme.lower()

    if scheme not in {"http", "https"} or not parsed.hostname:
        return value

    host = parsed.hostname.lower().rstrip(".")
    try:
        port = parsed.port
    except ValueError:
        return value

    default_port = (scheme == "https" and port == 443) or (
        scheme == "http" and port == 80
    )
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    netloc = host if not port or default_port else f"{host}:{port}"

    path = parsed.path.rstrip("/") or "/"
    query_items = [
        (key, item)
        for key, item in parse_qsl(parsed.query, keep_blank_values=True)
        if key.casefold() not in _TRACKING_QUERY_KEYS
        and not key.casefold().startswith("utm_")
    ]
    query_items.sort()
    return urlunsplit((scheme, netloc, path, urlencode(query_items), ""))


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
            initialize_application_logs(connection)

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
        """Move execuções interrompidas para revisão e registra cada ocorrência."""
        with self._connect() as connection:
            interrupted = connection.execute("""
                SELECT message_id, application_url, company, position, attempts
                FROM application_queue
                WHERE status = 'processing'
            """).fetchall()
            connection.execute("""
                UPDATE application_queue
                SET status = 'needs_review',
                    last_error = 'Execução interrompida; verificar o portal antes de tentar novamente.',
                    updated_at = CURRENT_TIMESTAMP
                WHERE status = 'processing'
            """)
            for row in interrupted:
                insert_application_log(
                    connection,
                    message_id=row["message_id"],
                    company=row["company"],
                    position=row["position"],
                    application_url=row["application_url"],
                    attempt=row["attempts"],
                    event_type="intervention",
                    stage="recovery",
                    status="needs_review",
                    reason_code="execution_interrupted",
                    reason="A execução foi interrompida enquanto a candidatura estava em processamento.",
                    suggested_action=(
                        "Verificar o histórico do portal antes de qualquer nova tentativa; "
                        "não reenviar automaticamente."
                    ),
                )
            return len(interrupted)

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
        """Claim atômico de mensagem: somente um worker pode processá-la."""
        with self._connect() as connection:
            cursor = connection.execute("""
                UPDATE email_queue
                SET status = 'processing', attempts = attempts + 1,
                    updated_at = CURRENT_TIMESTAMP
                WHERE message_id = ? AND status = 'pending'
            """, (message_id,))
            return cursor.rowcount == 1

    @staticmethod
    def _standalone_application_status(
        connection: sqlite3.Connection,
        application_url: str,
    ) -> str | None:
        """Procura a URL em históricos legados fora de application_queue.

        O executor Senior legado grava resultados em application_runs. Outros
        executores antigos podem usar application_progress. Qualquer registro
        para a mesma URL impede uma nova submissão automática.
        """
        target = canonicalize_application_url(application_url)
        tables = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }

        for table in ("application_runs", "application_progress"):
            if table not in tables:
                continue

            columns = {
                row["name"]
                for row in connection.execute(f'PRAGMA table_info("{table}")')
            }
            if not {"application_url", "status"}.issubset(columns):
                continue

            order_by = " ORDER BY id DESC" if "id" in columns else ""
            rows = connection.execute(
                f'SELECT application_url, status FROM "{table}"{order_by}'
            ).fetchall()
            for row in rows:
                if canonicalize_application_url(row["application_url"]) == target:
                    return str(row["status"] or "previously_recorded")

        return None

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
                application_url = canonicalize_application_url(application_url)
                duplicate = None
                existing_rows = connection.execute("""
                    SELECT message_id, application_url, status
                    FROM application_queue
                    WHERE message_id != ?
                """, (message["id"],)).fetchall()

                for existing in existing_rows:
                    if canonicalize_application_url(existing["application_url"]) == application_url:
                        duplicate = existing
                        break

                standalone_status = (
                    None
                    if duplicate is not None
                    else self._standalone_application_status(connection, application_url)
                )
                if duplicate is not None or standalone_status is not None:
                    prior_status = (
                        str(duplicate["status"])
                        if duplicate is not None
                        else str(standalone_status)
                    )
                    reason_code = (
                        "duplicate_application_url"
                        if duplicate is not None
                        else "prior_standalone_application"
                    )
                    source = (
                        "fila central de candidaturas"
                        if duplicate is not None
                        else "histórico de execução anterior"
                    )
                    insert_application_log(
                        connection,
                        message_id=message["id"],
                        company=result.get("company"),
                        position=result.get("position"),
                        application_url=application_url,
                        attempt=0,
                        event_type="skipped",
                        stage="queue_deduplication",
                        status="skipped",
                        reason_code=reason_code,
                        reason=(
                            "O link da oportunidade já possui registro na "
                            + source
                            + " com status "
                            + prior_status
                            + "."
                        ),
                        suggested_action=(
                            "Não reenviar. Consultar o histórico existente antes "
                            "de qualquer nova tentativa."
                        ),
                    )
                else:
                    cursor = connection.execute("""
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
                    if cursor.rowcount:
                        insert_application_log(
                            connection,
                            message_id=message["id"],
                            company=result.get("company"),
                            position=result.get("position"),
                            application_url=application_url,
                            attempt=0,
                            event_type="queued",
                            stage="queue",
                            status="pending",
                            reason_code="application_queued",
                            reason="Oportunidade adicionada à fila de candidaturas.",
                            suggested_action="Aguardar a execução da candidatura.",
                        )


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

    def mark_application_processing(self, message_id: str) -> bool:
        """Claim atômico: somente um worker pode iniciar a mesma candidatura."""
        with self._connect() as connection:
            cursor = connection.execute("""
                UPDATE application_queue
                SET status = 'processing', attempts = attempts + 1,
                    last_error = NULL, updated_at = CURRENT_TIMESTAMP
                WHERE message_id = ? AND status = 'pending'
            """, (message_id,))
            if cursor.rowcount != 1:
                return False

            row = connection.execute("""
                SELECT message_id, application_url, company, position, attempts
                FROM application_queue
                WHERE message_id = ?
            """, (message_id,)).fetchone()
            if row:
                insert_application_log(
                    connection,
                    message_id=row["message_id"],
                    company=row["company"],
                    position=row["position"],
                    application_url=row["application_url"],
                    attempt=row["attempts"],
                    event_type="attempt_started",
                    stage="application_start",
                    status="processing",
                    reason_code="application_attempt_started",
                    reason="O worker assumiu a candidatura para esta tentativa.",
                    suggested_action="Registrar o resultado final e a evidência do portal.",
                )
            return True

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
            row = connection.execute("""
                SELECT message_id, application_url, company, position, attempts
                FROM application_queue
                WHERE message_id = ?
            """, (message_id,)).fetchone()
            connection.execute("""
                UPDATE application_queue
                SET status = ?, report = ?, last_error = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE message_id = ?
            """, (status, report[:12000], error[:2000] if error else None, message_id))

            if row:
                diagnosis = diagnose_application_result(status, report, error)
                insert_application_log(
                    connection,
                    message_id=row["message_id"],
                    company=row["company"],
                    position=row["position"],
                    application_url=row["application_url"],
                    attempt=row["attempts"],
                    event_type=diagnosis["event_type"],
                    stage=diagnosis["stage"],
                    status=status,
                    reason_code=diagnosis["reason_code"],
                    reason=diagnosis["reason"],
                    error_type=diagnosis["error_type"],
                    error_message=diagnosis["error_message"],
                    evidence=diagnosis["evidence"],
                    suggested_action=diagnosis["suggested_action"],
                    report=report,
                )

    def list_application_logs(
        self,
        message_id: str | None = None,
        limit: int = 30,
    ) -> list[dict[str, Any]]:
        with self._connect() as connection:
            return fetch_application_logs(
                connection,
                message_id=message_id,
                limit=limit,
            )

    def application_failure_insights(self, limit: int = 20) -> list[dict[str, Any]]:
        """Agrupa falhas e intervenções para orientar correções recorrentes."""
        with self._connect() as connection:
            return fetch_application_failure_insights(connection, limit=limit)

    def blocking_status_for_url(
        self,
        application_url: str,
        exclude_message_id: str | None = None,
    ) -> str | None:
        """Retorna o estado de outra candidatura com a mesma URL normalizada."""
        target = canonicalize_application_url(application_url)
        with self._connect() as connection:
            rows = connection.execute("""
                SELECT message_id, application_url, status
                FROM application_queue
                ORDER BY updated_at DESC
            """).fetchall()

            for row in rows:
                if exclude_message_id and row["message_id"] == exclude_message_id:
                    continue
                if canonicalize_application_url(row["application_url"]) == target:
                    return str(row["status"])

            return self._standalone_application_status(connection, target)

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
                canonicalize_application_url(row["application_url"])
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

                url = canonicalize_application_url(url)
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
                    insert_application_log(
                        connection,
                        message_id=row["message_id"],
                        company=company,
                        position=position,
                        application_url=url,
                        attempt=0,
                        event_type="queued",
                        stage="queue_recovery",
                        status="pending",
                        reason_code="previous_opportunity_recovered",
                        reason="Oportunidade anteriormente analisada foi recuperada para a fila.",
                        suggested_action="Aguardar a execução da candidatura.",
                    )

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
