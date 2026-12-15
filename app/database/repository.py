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
    path_segments = [segment for segment in path.split("/") if segment]
    linkedin_job_url = (
        (host == "linkedin.com" or host.endswith(".linkedin.com"))
        and len(path_segments) >= 3
        and path_segments[-3:-1] == ["jobs", "view"]
        and path_segments[-1].isdigit()
    )
    query_items = [] if linkedin_job_url else [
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
                    result_json TEXT NOT NULL,
                    email_category TEXT NOT NULL DEFAULT 'unknown'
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

            processed_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(processed_emails)").fetchall()
            }
            if "email_category" not in processed_columns:
                connection.execute("""
                    ALTER TABLE processed_emails
                    ADD COLUMN email_category TEXT NOT NULL DEFAULT 'unknown'
                """)
                connection.execute("""
                    UPDATE processed_emails
                    SET email_category = CASE
                        WHEN is_job_opportunity = 1 THEN 'job_opportunity'
                        ELSE 'unknown'
                    END
                """)
                processed_columns.add("email_category")

            new_trash_column = "trash_status" not in processed_columns
            if new_trash_column:
                connection.execute("""
                    ALTER TABLE processed_emails
                    ADD COLUMN trash_status TEXT NOT NULL DEFAULT 'pending'
                """)
                # The database cannot prove Gmail state. Every historical row
                # must be reconciled against the real TRASH label before being
                # marked as completed.
                connection.execute("""
                    UPDATE processed_emails
                    SET trash_status = CASE
                        WHEN is_job_opportunity = 1 THEN 'pending'
                        ELSE 'pending_restore'
                    END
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

    def next_pending(self, message_ids: list[str] | None = None) -> dict[str, Any] | None:
        with self._connect() as connection:
            if message_ids is not None:
                allowed_ids = list(dict.fromkeys(str(item) for item in message_ids if item))
                if not allowed_ids:
                    return None
                placeholders = ",".join("?" for _ in allowed_ids)
                row = connection.execute(
                    f"""
                    SELECT * FROM email_queue
                    WHERE status = 'pending' AND message_id IN ({placeholders})
                    ORDER BY enqueued_at ASC
                    LIMIT 1
                    """,
                    allowed_ids,
                ).fetchone()
            else:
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
        """Persist vacancy and professional-notification classification independently."""
        is_job_opportunity = result.get("is_job_opportunity") is True
        category = str(
            result.get("email_category")
            or ("job_opportunity" if is_job_opportunity else "unknown")
        ).strip().casefold()
        if is_job_opportunity:
            category = "job_opportunity"
        if category not in {
            "job_opportunity", "professional_notification", "unrelated", "unknown",
        }:
            category = "unknown"
        result["email_category"] = category
        trash_eligible = is_job_opportunity or category == "professional_notification"
        trash_status = "pending" if trash_eligible else "not_required"

        with self._connect() as connection:
            connection.execute("""
                INSERT OR REPLACE INTO processed_emails (
                    message_id, thread_id, sender, subject, email_date,
                    is_job_opportunity, confidence, result_json, email_category, trash_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                message["id"],
                message.get("thread_id") or message.get("threadId"),
                message.get("sender") or message.get("from", ""),
                message.get("subject", ""),
                message.get("date", ""),
                int(is_job_opportunity),
                result.get("confidence"),
                json.dumps(result, ensure_ascii=False),
                category,
                trash_status,
            ))

            connection.execute("""
                UPDATE email_queue
                SET status = 'completed', last_error = NULL,
                    updated_at = CURRENT_TIMESTAMP
                WHERE message_id = ?
            """, (message["id"],))

            if result.get("is_job_opportunity") is not True:
                return

            fit = result.get("fit_assessment")
            decision = fit.get("decision") if isinstance(fit, dict) else "review"
            company = result.get("company")
            position = result.get("position")
            application_url = result.get("application_url")

            if decision != "apply":
                skipped_status = "not_eligible" if decision == "skip" else "needs_review"
                reason_code = (
                    "profile_fit_rejected"
                    if decision == "skip"
                    else "profile_fit_not_approved"
                )
                reasons = fit.get("reasons", []) if isinstance(fit, dict) else []
                reason_text = "; ".join(str(item) for item in reasons[:3]) or (
                    "A avaliação de compatibilidade não aprovou a vaga para candidatura."
                )
                insert_application_log(
                    connection,
                    message_id=message["id"],
                    company=company,
                    position=position,
                    application_url=application_url,
                    attempt=0,
                    event_type="skipped",
                    stage="profile_fit",
                    status=skipped_status,
                    reason_code=reason_code,
                    reason=reason_text,
                    suggested_action=(
                        "Não abrir o portal. A vaga foi mantida no histórico de oportunidades."
                    ),
                )
                return

            if not isinstance(application_url, str) or not application_url.strip():
                insert_application_log(
                    connection,
                    message_id=message["id"],
                    company=company,
                    position=position,
                    application_url=None,
                    attempt=0,
                    event_type="skipped",
                    stage="profile_fit",
                    status="needs_review",
                    reason_code="opportunity_without_application_link",
                    reason="A vaga combina com o perfil, mas o e-mail não contém um link de candidatura válido.",
                    suggested_action="Manter a oportunidade no histórico; não inventar nem pesquisar outro link nesta etapa.",
                )
                return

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
                    company=company,
                    position=position,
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
                        "Não reenviar. Consultar o registro original antes de qualquer nova tentativa."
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
                    company,
                    position,
                    json.dumps(result, ensure_ascii=False),
                ))
                if cursor.rowcount:
                    insert_application_log(
                        connection,
                        message_id=message["id"],
                        company=company,
                        position=position,
                        application_url=application_url,
                        attempt=0,
                        event_type="queued",
                        stage="queue",
                        status="pending",
                        reason_code="application_queued_after_profile_fit",
                        reason="Oportunidade compatível com o perfil; aprovada na etapa 5 e adicionada à fila.",
                        suggested_action="A candidatura somente poderá começar em uma etapa posterior, após validação do fluxo de navegação.",
                    )

    def is_job_opportunity(self, message_id: str) -> bool:
        with self._connect() as connection:
            row = connection.execute("""
                SELECT is_job_opportunity
                FROM processed_emails
                WHERE message_id = ?
            """, (message_id,)).fetchone()
        return bool(row and row["is_job_opportunity"])

    def processed_emails_for_trash_audit(self, limit: int = 5000) -> list[dict[str, Any]]:
        """Return only jobs and explicitly classified professional notifications."""
        with self._connect() as connection:
            rows = connection.execute("""
                SELECT message_id, subject, email_category, trash_status
                FROM processed_emails
                WHERE is_job_opportunity = 1
                   OR email_category = 'professional_notification'
                ORDER BY analyzed_at ASC
                LIMIT ?
            """, (max(1, min(int(limit), 10000)),)).fetchall()
        return [dict(row) for row in rows]

    def processed_non_opportunity_emails_for_triage(self, limit: int = 5000) -> list[dict[str, Any]]:
        """Return processed non-vacancy emails for narrowly-scoped local reclassification."""
        with self._connect() as connection:
            rows = connection.execute("""
                SELECT message_id, subject, sender, email_category
                FROM processed_emails
                WHERE is_job_opportunity = 0
                  AND email_category <> 'professional_notification'
                ORDER BY analyzed_at DESC
                LIMIT ?
            """, (max(1, min(int(limit), 10000)),)).fetchall()
        return [dict(row) for row in rows]

    def mark_professional_notification(self, message_id: str, reason: str) -> bool:
        """Mark a clear professional notification for trash, without turning it into a vacancy."""
        with self._connect() as connection:
            row = connection.execute("""
                SELECT result_json FROM processed_emails
                WHERE message_id = ? AND is_job_opportunity = 0
            """, (message_id,)).fetchone()
            if not row:
                return False
            try:
                result = json.loads(row["result_json"])
            except (TypeError, json.JSONDecodeError):
                result = {}
            result["email_category"] = "professional_notification"
            result["summary"] = reason
            cursor = connection.execute("""
                UPDATE processed_emails
                SET email_category = 'professional_notification',
                    trash_status = 'pending',
                    result_json = ?
                WHERE message_id = ? AND is_job_opportunity = 0
            """, (json.dumps(result, ensure_ascii=False), message_id))
        return cursor.rowcount == 1

    def requeue_processed_email_for_reanalysis(self, message_id: str) -> bool:
        """Requeue one known false-negative job alert, without ingesting other Inbox mail."""
        with self._connect() as connection:
            cursor = connection.execute("""
                UPDATE email_queue
                SET status = 'pending', attempts = 0, last_error = NULL,
                    updated_at = CURRENT_TIMESTAMP
                WHERE message_id = ? AND status = 'completed'
                  AND EXISTS (
                      SELECT 1 FROM processed_emails
                      WHERE processed_emails.message_id = email_queue.message_id
                        AND processed_emails.is_job_opportunity = 0
                  )
            """, (message_id,))
        return cursor.rowcount == 1

    def transient_failed_emails(self, limit: int = 5000) -> list[dict[str, Any]]:
        """Find only queue failures that clearly came from transient Gemini provider errors."""
        with self._connect() as connection:
            rows = connection.execute("""
                SELECT message_id, subject, sender, last_error
                FROM email_queue
                WHERE status = 'failed'
                  AND (
                    UPPER(COALESCE(last_error, '')) LIKE '%503%'
                    OR UPPER(COALESCE(last_error, '')) LIKE '%UNAVAILABLE%'
                    OR UPPER(COALESCE(last_error, '')) LIKE '%429%'
                    OR UPPER(COALESCE(last_error, '')) LIKE '%RESOURCE_EXHAUSTED%'
                    OR UPPER(COALESCE(last_error, '')) LIKE '%QUOTA EXCEEDED%'
                  )
                ORDER BY updated_at ASC
                LIMIT ?
            """, (max(1, min(int(limit), 10000)),)).fetchall()
        return [dict(row) for row in rows]

    def requeue_transient_failed_email(self, message_id: str) -> bool:
        """Reset one specifically selected transient failure for a bounded new run."""
        with self._connect() as connection:
            cursor = connection.execute("""
                UPDATE email_queue
                SET status = 'pending', attempts = 0, last_error = NULL,
                    updated_at = CURRENT_TIMESTAMP
                WHERE message_id = ? AND status = 'failed'
                  AND (
                    UPPER(COALESCE(last_error, '')) LIKE '%503%'
                    OR UPPER(COALESCE(last_error, '')) LIKE '%UNAVAILABLE%'
                    OR UPPER(COALESCE(last_error, '')) LIKE '%429%'
                    OR UPPER(COALESCE(last_error, '')) LIKE '%RESOURCE_EXHAUSTED%'
                    OR UPPER(COALESCE(last_error, '')) LIKE '%QUOTA EXCEEDED%'
                  )
            """, (message_id,))
        return cursor.rowcount == 1

    def processed_non_opportunities_for_restore(self, limit: int = 5000) -> list[dict[str, Any]]:
        """Return non-vacancy emails previously marked pending/trashed by older code."""
        with self._connect() as connection:
            rows = connection.execute("""
                SELECT message_id, subject, trash_status
                FROM processed_emails
                WHERE is_job_opportunity = 0
                  AND email_category <> 'professional_notification'
                  AND trash_status IN ('pending_restore', 'pending', 'trashed')
                ORDER BY analyzed_at ASC
                LIMIT ?
            """, (max(1, min(int(limit), 10000)),)).fetchall()
        return [dict(row) for row in rows]

    def mark_email_trash_not_required(self, message_id: str) -> None:
        with self._connect() as connection:
            connection.execute("""
                UPDATE processed_emails
                SET trash_status = 'not_required'
                WHERE message_id = ? AND is_job_opportunity = 0
                  AND email_category <> 'professional_notification'
            """, (message_id,))

    def mark_email_trash_pending(self, message_id: str) -> None:
        with self._connect() as connection:
            connection.execute("""
                UPDATE processed_emails
                SET trash_status = 'pending'
                WHERE message_id = ?
            """, (message_id,))

    def mark_email_trashed(self, message_id: str) -> None:
        with self._connect() as connection:
            connection.execute("""
                UPDATE processed_emails
                SET trash_status = 'trashed'
                WHERE message_id = ?
            """, (message_id,))

    def pending_email_trash(self, limit: int = 100) -> list[str]:
        with self._connect() as connection:
            rows = connection.execute("""
                SELECT message_id
                FROM processed_emails
                WHERE (is_job_opportunity = 1 OR email_category = 'professional_notification')
                  AND trash_status = 'pending'
                ORDER BY analyzed_at ASC
                LIMIT ?
            """, (max(1, min(int(limit), 500)),)).fetchall()
        return [str(row["message_id"]) for row in rows]

    def is_email_trash_eligible(self, message_id: str) -> bool:
        with self._connect() as connection:
            row = connection.execute("""
                SELECT is_job_opportunity, email_category
                FROM processed_emails
                WHERE message_id = ?
            """, (message_id,)).fetchone()
        return bool(
            row and (
                row["is_job_opportunity"]
                or row["email_category"] == "professional_notification"
            )
        )

    def triage_stats(self) -> dict[str, Any]:
        """Return analyzed email counts and deduplicated opportunity counts."""
        with self._connect() as connection:
            rows = connection.execute("""
                SELECT message_id, is_job_opportunity, result_json, email_category, trash_status
                FROM processed_emails
            """).fetchall()
            app_rows = connection.execute("""
                SELECT status, COUNT(*) AS total
                FROM application_queue
                GROUP BY status
            """).fetchall()

        stats: dict[str, Any] = {
            "emails_analyzed": len(rows),
            "non_opportunities": 0,
            "opportunity_alerts": 0,
            "opportunities_identified": 0,
            "fit_apply": 0,
            "fit_skip": 0,
            "fit_review": 0,
            "fit_unassessed": 0,
            "opportunities_without_link": 0,
            "emails_pending_trash": 0,
            "professional_notifications": sum(
                1 for row in rows
                if row["email_category"] == "professional_notification"
            ),
            "emails_trashed_confirmed": sum(
                1 for row in rows
                if (
                    row["is_job_opportunity"]
                    or row["email_category"] == "professional_notification"
                ) and row["trash_status"] == "trashed"
            ),
            "emails_non_opportunities_awaiting_restore": sum(
                1 for row in rows
                if not row["is_job_opportunity"]
                and row["email_category"] != "professional_notification"
                and row["trash_status"] in {"pending_restore", "pending", "trashed"}
            ),
            "applications": {row["status"]: row["total"] for row in app_rows},
            "applications_confirmed": sum(
                row["total"]
                for row in app_rows
                if row["status"] in {"submitted_confirmed", "registered_in_progress"}
            ),
        }

        opportunities: dict[tuple[str, ...], dict[str, Any]] = {}
        for row in rows:
            if (
                row["is_job_opportunity"]
                or row["email_category"] == "professional_notification"
            ) and row["trash_status"] == "pending":
                stats["emails_pending_trash"] += 1
            if not row["is_job_opportunity"]:
                stats["non_opportunities"] += 1
                continue

            stats["opportunity_alerts"] += 1
            try:
                result = json.loads(row["result_json"])
            except (TypeError, json.JSONDecodeError):
                result = {}

            url = result.get("application_url")
            company = " ".join(str(result.get("company") or "").casefold().split())
            position = " ".join(str(result.get("position") or "").casefold().split())
            if isinstance(url, str) and url.strip():
                key = ("url", canonicalize_application_url(url))
                has_link = True
            elif company and position:
                key = ("role", company, position)
                has_link = False
            else:
                key = ("message", str(row["message_id"]))
                has_link = False

            fit = result.get("fit_assessment")
            decision = fit.get("decision") if isinstance(fit, dict) else None
            entry = opportunities.setdefault(
                key,
                {"decisions": set(), "has_link": False},
            )
            if decision in {"apply", "skip", "review"}:
                entry["decisions"].add(decision)
            entry["has_link"] = entry["has_link"] or has_link

        stats["opportunities_identified"] = len(opportunities)
        for opportunity in opportunities.values():
            decisions = opportunity["decisions"]
            # If duplicate alerts disagree, prefer the safer classification.
            if "skip" in decisions:
                stats["fit_skip"] += 1
            elif "review" in decisions:
                stats["fit_review"] += 1
            elif "apply" in decisions:
                stats["fit_apply"] += 1
            else:
                stats["fit_unassessed"] += 1

            if not opportunity["has_link"]:
                stats["opportunities_without_link"] += 1

        return stats


    def list_opportunities(self) -> list[dict[str, Any]]:
        """Return one diagnostic row per distinct vacancy, not per alert email."""
        with self._connect() as connection:
            rows = connection.execute("""
                SELECT message_id, result_json
                FROM processed_emails
                WHERE is_job_opportunity = 1
                ORDER BY analyzed_at ASC
            """).fetchall()

        grouped: dict[tuple[str, ...], dict[str, Any]] = {}
        priority = {"skip": 0, "review": 1, "apply": 2, "unassessed": 3}
        for row in rows:
            try:
                result = json.loads(row["result_json"])
            except (TypeError, json.JSONDecodeError):
                continue

            url = result.get("application_url")
            canonical_url = (
                canonicalize_application_url(url)
                if isinstance(url, str) and url.strip()
                else None
            )
            company = str(result.get("company") or "Empresa não identificada").strip()
            position = str(result.get("position") or "Cargo não identificado").strip()
            if canonical_url:
                key = ("url", canonical_url)
            elif company != "Empresa não identificada" and position != "Cargo não identificado":
                key = ("role", " ".join(company.casefold().split()), " ".join(position.casefold().split()))
            else:
                key = ("message", str(row["message_id"]))

            fit = result.get("fit_assessment")
            fit = fit if isinstance(fit, dict) else {}
            decision = fit.get("decision") if fit.get("decision") in priority else "unassessed"
            score = fit.get("match_score", 0)
            confidence = fit.get("confidence", 0)
            try:
                score = max(0, min(100, int(score)))
            except (TypeError, ValueError):
                score = 0
            try:
                confidence = max(0.0, min(1.0, float(confidence)))
            except (TypeError, ValueError):
                confidence = 0.0

            item = grouped.setdefault(key, {
                "company": company,
                "position": position,
                "application_url": canonical_url,
                "seniority": str(fit.get("seniority") or "unknown"),
                "decision": decision,
                "match_score": score,
                "confidence": confidence,
                "reasons": [],
                "missing_requirements": [],
                "email_count": 0,
            })
            item["email_count"] += 1
            if priority[decision] < priority[item["decision"]]:
                item["decision"] = decision
            if score >= item["match_score"]:
                item["match_score"] = score
                item["confidence"] = confidence
                item["seniority"] = str(fit.get("seniority") or "unknown")
                item["company"] = company
                item["position"] = position
                item["application_url"] = canonical_url or item["application_url"]

            for field in ("reasons", "missing_requirements"):
                values = fit.get(field, [])
                if isinstance(values, str):
                    values = [values]
                if isinstance(values, list):
                    for value in values:
                        cleaned = str(value).strip()
                        if cleaned and cleaned not in item[field]:
                            item[field].append(cleaned)

        return sorted(
            grouped.values(),
            key=lambda item: (item["company"].casefold(), item["position"].casefold()),
        )

    def unassessed_opportunities(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute("""
                SELECT message_id, result_json
                FROM processed_emails
                WHERE is_job_opportunity = 1
                ORDER BY analyzed_at ASC
            """).fetchall()

        items = []
        for row in rows:
            try:
                result = json.loads(row["result_json"])
            except (TypeError, json.JSONDecodeError):
                continue
            fit = result.get("fit_assessment")
            if isinstance(fit, dict) and fit.get("decision") in {"apply", "skip", "review"}:
                continue
            items.append({"message_id": row["message_id"], "result": result})
            if len(items) >= max(1, min(int(limit), 500)):
                break
        return items

    def save_opportunity_assessment(
        self,
        message_id: str,
        result: dict[str, Any],
    ) -> None:
        fit = result.get("fit_assessment") or {}
        decision = fit.get("decision")
        if decision not in {"apply", "skip", "review"}:
            raise ValueError("A avaliação de compatibilidade precisa ter uma decisão válida.")

        with self._connect() as connection:
            connection.execute("""
                UPDATE processed_emails
                SET result_json = ?
                WHERE message_id = ? AND is_job_opportunity = 1
            """, (json.dumps(result, ensure_ascii=False), message_id))

            queue_row = connection.execute("""
                SELECT application_url, company, position, status
                FROM application_queue
                WHERE message_id = ?
            """, (message_id,)).fetchone()

            if queue_row and queue_row["status"] == "pending":
                if decision == "apply":
                    connection.execute("""
                        UPDATE application_queue
                        SET result_json = ?, updated_at = CURRENT_TIMESTAMP
                        WHERE message_id = ?
                    """, (json.dumps(result, ensure_ascii=False), message_id))
                else:
                    new_status = "not_eligible" if decision == "skip" else "needs_review"
                    reason = "; ".join(str(item) for item in fit.get("reasons", [])[:3])
                    connection.execute("""
                        UPDATE application_queue
                        SET status = ?, last_error = ?, updated_at = CURRENT_TIMESTAMP
                        WHERE message_id = ?
                    """, (new_status, reason[:2000], message_id))
                    insert_application_log(
                        connection,
                        message_id=message_id,
                        company=queue_row["company"],
                        position=queue_row["position"],
                        application_url=queue_row["application_url"],
                        attempt=0,
                        event_type="skipped",
                        stage="profile_fit",
                        status=new_status,
                        reason_code="profile_fit_rejected" if decision == "skip" else "profile_fit_review",
                        reason=reason or "A vaga não recebeu aprovação automática na etapa de compatibilidade.",
                        suggested_action="Não abrir o portal nem iniciar candidatura.",
                    )
            elif not queue_row and decision == "apply":
                application_url = result.get("application_url")
                if isinstance(application_url, str) and application_url.strip():
                    application_url = canonicalize_application_url(application_url)
                    existing_urls = connection.execute("""
                        SELECT application_url FROM application_queue
                        WHERE application_url IS NOT NULL
                    """).fetchall()
                    duplicate = any(
                        canonicalize_application_url(row["application_url"]) == application_url
                        for row in existing_urls
                    )
                    prior = self._standalone_application_status(connection, application_url)
                    if not duplicate and prior is None:
                        connection.execute("""
                            INSERT OR IGNORE INTO application_queue (
                                message_id, application_url, company, position, result_json
                            ) VALUES (?, ?, ?, ?, ?)
                        """, (
                            message_id,
                            application_url,
                            result.get("company"),
                            result.get("position"),
                            json.dumps(result, ensure_ascii=False),
                        ))

    def email_summary(self) -> dict[str, int]:
        with self._connect() as connection:
            rows = connection.execute("""
                SELECT status, COUNT(*) AS total
                FROM email_queue GROUP BY status
            """).fetchall()
        return {row["status"]: row["total"] for row in rows}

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

    def requeue_browser_startup_failures(self) -> int:
        """Reabre somente falhas em que o agente não chegou a obter estado da página."""
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT message_id, application_url, company, position, attempts
                FROM application_queue
                WHERE status = 'failed'
                  AND (
                    UPPER(COALESCE(report, '')) LIKE '%BROWSER_STARTUP_FAILED: YES%'
                    OR UPPER(COALESCE(report, '')) LIKE '%EXECUTOR ANTERIOR%'
                    AND UPPER(COALESCE(report, '')) LIKE '%RETORNOU INVENT%'
                  )
                ORDER BY updated_at ASC
                """
            ).fetchall()

            recovered = 0
            for row in rows:
                cursor = connection.execute(
                    """
                    UPDATE application_queue
                    SET status = 'pending',
                        last_error = NULL,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE message_id = ? AND status = 'failed'
                    """,
                    (row["message_id"],),
                )
                if cursor.rowcount != 1:
                    continue
                recovered += 1
                insert_application_log(
                    connection,
                    message_id=row["message_id"],
                    company=row["company"],
                    position=row["position"],
                    application_url=row["application_url"],
                    attempt=row["attempts"],
                    event_type="retried",
                    stage="browser_startup",
                    status="pending",
                    reason_code="browser_startup_retry",
                    reason=(
                        "Falha anterior ocorreu antes de o agente obter inventário/estado "
                        "da página; liberada nova tentativa após corrigir o ciclo do Chromium."
                    ),
                    suggested_action="Iniciar uma nova sessão limpa do navegador.",
                )
            return recovered

    def blocking_status_for_vacancy(
        self,
        application_url: str,
        *,
        company: str,
        position: str,
        exclude_message_id: str | None = None,
    ) -> str | None:
        """Bloqueia repetição por URL e por identidade empresa+cargo nos históricos legados."""
        url_status = self.blocking_status_for_url(
            application_url,
            exclude_message_id=exclude_message_id,
        )
        if url_status is not None:
            return url_status

        import unicodedata

        def normalize(value: Any) -> str:
            text = unicodedata.normalize("NFKD", str(value or ""))
            text = "".join(char for char in text if not unicodedata.combining(char))
            return " ".join(text.casefold().split())

        target_company = normalize(company)
        target_position = normalize(position)
        if not target_company or not target_position:
            return None

        with self._connect() as connection:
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
                if not {"company", "position"}.issubset(columns):
                    continue

                selected = ["company", "position"]
                if "status" in columns:
                    selected.append("status")
                rows = connection.execute(
                    f'SELECT {", ".join(selected)} FROM "{table}"'
                ).fetchall()

                for row in rows:
                    if (
                        normalize(row["company"]) == target_company
                        and normalize(row["position"]) == target_position
                    ):
                        status = row["status"] if "status" in selected else None
                        return str(status or "previously_recorded")

        return None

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

                fit = result.get("fit_assessment")
                if not isinstance(fit, dict) or fit.get("decision") != "apply":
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


    def list_opportunity_email_records(self) -> list[dict[str, Any]]:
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
