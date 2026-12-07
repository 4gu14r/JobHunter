from __future__ import annotations

import os
import base64
import html
import re
from pathlib import Path
from typing import Any

from google.auth.transport.requests import Request
from google.auth.exceptions import RefreshError
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build


BASE_DIR = Path(__file__).resolve().parents[2]

CREDENTIALS_PATH = BASE_DIR / "secrets" / "gmail_oauth_client.json"
TOKEN_PATH = BASE_DIR / "secrets" / "gmail_token.json"

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]


class GmailConnector:
    """Conector de leitura do Gmail via OAuth 2.0."""

    def __init__(self) -> None:
        self._service = None

    def connect(self):
        credentials = None

        if TOKEN_PATH.exists():
            try:
                credentials = Credentials.from_authorized_user_file(
                    str(TOKEN_PATH), SCOPES
                )
            except (ValueError, OSError):
                TOKEN_PATH.unlink(missing_ok=True)

        if credentials and credentials.expired and credentials.refresh_token:
            try:
                credentials.refresh(Request())
            except RefreshError:
                TOKEN_PATH.unlink(missing_ok=True)
                credentials = None

        if not credentials or not credentials.valid:
            if not CREDENTIALS_PATH.is_file():
                raise FileNotFoundError(
                    f"Credenciais OAuth não encontradas: {CREDENTIALS_PATH}"
                )

            flow = InstalledAppFlow.from_client_secrets_file(
                str(CREDENTIALS_PATH), SCOPES
            )

            credentials = flow.run_local_server(
                host="localhost",
                port=0,
                open_browser=False,
                access_type="offline",
                prompt="consent",
                authorization_prompt_message=(
                    "\nAbra este endereço no navegador:\n\n{url}\n"
                ),
            )

        TOKEN_PATH.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = TOKEN_PATH.with_suffix(".tmp")
        temporary_path.write_text(credentials.to_json(), encoding="utf-8")
        os.chmod(temporary_path, 0o600)
        temporary_path.replace(TOKEN_PATH)

        self._service = build(
            "gmail",
            "v1",
            credentials=credentials,
            cache_discovery=False,
        )

        return self._service

    def _get_service(self):
        if self._service is None:
            return self.connect()
        return self._service

    def get_profile(self) -> dict[str, Any]:
        return (
            self._get_service()
            .users()
            .getProfile(userId="me")
            .execute()
        )

    def list_message_ids(
        self,
        query: str = "newer_than:30d",
        max_results: int = 20,
    ) -> list[dict[str, str]]:

        if not 1 <= max_results <= 100:
            raise ValueError("max_results deve estar entre 1 e 100.")

        response = (
            self._get_service()
            .users()
            .messages()
            .list(
                userId="me",
                q=query,
                maxResults=max_results,
            )
            .execute()
        )

        return response.get("messages", [])

    def list_recent_messages(self, query="newer_than:30d", max_results=100):
        """Lista metadados de mensagens, sem acessar corpos ou anexos."""
        message_ids = self.list_message_ids(
            query=query,
            max_results=max_results,
        )

        messages = []
        for item in message_ids:
            message = (
                self._get_service()
                .users()
                .messages()
                .get(
                    userId="me",
                    id=item["id"],
                    format="metadata",
                    metadataHeaders=["From", "Subject", "Date"],
                )
                .execute()
            )

            headers = {
                header["name"].lower(): header["value"]
                for header in message.get("payload", {}).get("headers", [])
            }

            messages.append({
                "id": message["id"],
                "thread_id": message.get("threadId"),
                "sender": headers.get("from", ""),
                "subject": headers.get("subject", ""),
                "date": headers.get("date", ""),
                "internal_date": message.get("internalDate"),
                "labels": message.get("labelIds", []),
            })

        return messages

    def get_message_content(self, message_id: str) -> dict[str, Any]:
        """Obtém o texto da mensagem, sem baixar anexos ou abrir links."""
        message = (
            self._get_service()
            .users()
            .messages()
            .get(
                userId="me",
                id=message_id,
                format="full",
            )
            .execute()
        )

        headers = {
            header["name"].lower(): header["value"]
            for header in message.get("payload", {}).get("headers", [])
        }

        plain_text_parts = []
        html_parts = []

        def extract_parts(payload: dict[str, Any]) -> None:
            if payload.get("filename"):
                return

            mime_type = payload.get("mimeType", "")
            body_data = payload.get("body", {}).get("data")

            if body_data and mime_type in ("text/plain", "text/html"):
                decoded = base64.urlsafe_b64decode(
                    body_data + "=" * (-len(body_data) % 4)
                ).decode("utf-8", errors="replace")

                if mime_type == "text/plain":
                    plain_text_parts.append(decoded)
                else:
                    html_parts.append(decoded)

            for part in payload.get("parts", []):
                extract_parts(part)

        extract_parts(message.get("payload", {}))

        if plain_text_parts:
            body = "\n".join(plain_text_parts)
        else:
            body = "\n".join(html_parts)
            body = re.sub(r"(?i)<br\s*/?>", "\n", body)
            body = re.sub(r"(?i)</p\s*>", "\n", body)
            body = re.sub(r"<[^>]+>", " ", body)
            body = html.unescape(body)

        return {
            "id": message["id"],
            "thread_id": message.get("threadId"),
            "sender": headers.get("from", ""),
            "subject": headers.get("subject", ""),
            "date": headers.get("date", ""),
            "body": body.strip(),
        }
