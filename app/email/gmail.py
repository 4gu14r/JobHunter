from __future__ import annotations

import os
import base64
import html
import re
from pathlib import Path
from typing import Any
from html.parser import HTMLParser

from google.auth.transport.requests import Request
from google.auth.exceptions import RefreshError
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build


BASE_DIR = Path(__file__).resolve().parents[2]

CREDENTIALS_PATH = BASE_DIR / "secrets" / "gmail_oauth_client.json"
TOKEN_PATH = BASE_DIR / "secrets" / "gmail_token.json"

SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]


class _EmailHTMLParser(HTMLParser):
    """Convert email HTML to text while preserving anchor destinations."""

    BLOCK_TAGS = {"br", "p", "div", "li", "tr", "h1", "h2", "h3", "section"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.links: list[dict[str, str]] = []
        self.anchor: dict[str, Any] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.BLOCK_TAGS:
            self.parts.append("\n")
        if tag == "a":
            href = dict(attrs).get("href") or ""
            self.anchor = {"url": href.strip(), "text": []}

    def handle_data(self, data: str) -> None:
        self.parts.append(data)
        if self.anchor is not None:
            self.anchor["text"].append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self.anchor is not None:
            url = self.anchor["url"]
            label = " ".join("".join(self.anchor["text"]).split())
            if url.lower().startswith(("https://", "http://")):
                self.links.append({"text": label or "Link", "url": url})
                self.parts.append(f" ({url}) ")
            self.anchor = None
        if tag in self.BLOCK_TAGS:
            self.parts.append("\n")

    def get_text(self) -> str:
        text = html.unescape("".join(self.parts))
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r" *\n *", "\n", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()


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

        # O token antigo pode ter apenas gmail.readonly. Nesse caso, solicitar
        # novo consentimento para gmail.modify sem apagar o token antes da troca.
        if credentials and not credentials.has_scopes(SCOPES):
            credentials = None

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

    def trash_message(self, message_id: str) -> dict[str, Any]:
        """Move uma mensagem para a Lixeira; não realiza exclusão permanente."""
        if not message_id or not str(message_id).strip():
            raise ValueError("message_id é obrigatório.")

        return (
            self._get_service()
            .users()
            .messages()
            .trash(userId="me", id=message_id)
            .execute()
        )

    def restore_message_to_inbox(self, message_id: str) -> dict[str, Any]:
        """Remove TRASH and restores a message to the Inbox."""
        if not message_id or not str(message_id).strip():
            raise ValueError("message_id é obrigatório.")

        return (
            self._get_service()
            .users()
            .messages()
            .modify(
                userId="me",
                id=message_id,
                body={"addLabelIds": ["INBOX"], "removeLabelIds": ["TRASH"]},
            )
            .execute()
        )

    def get_message_labels(self, message_id: str) -> set[str]:
        """Consulta as etiquetas atuais da mensagem diretamente no Gmail."""
        if not message_id or not str(message_id).strip():
            raise ValueError("message_id é obrigatório.")

        message = (
            self._get_service()
            .users()
            .messages()
            .get(
                userId="me",
                id=message_id,
                format="metadata",
            )
            .execute()
        )
        return set(message.get("labelIds", []))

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

        html_text_parts: list[str] = []
        extracted_links: list[dict[str, str]] = []

        for html_part in html_parts:
            parser = _EmailHTMLParser()
            parser.feed(html_part)
            html_text_parts.append(parser.get_text())
            extracted_links.extend(parser.links)

        if plain_text_parts:
            body = "\n".join(plain_text_parts).strip()
            # Some alert emails contain readable text/plain plus important hrefs
            # that only exist in the HTML alternative. Preserve those URLs.
            missing_links = [
                item for item in extracted_links
                if item["url"] not in body
            ]
            if missing_links:
                body += "\n\nLinks extraídos do HTML:\n" + "\n".join(
                    f"{item['text']}: {item['url']}" for item in missing_links
                )
        else:
            body = "\n\n".join(part for part in html_text_parts if part)

        # Also expose URLs already present in plain-text alerts.
        known_urls = {item["url"] for item in extracted_links}
        for url in re.findall(r"https?://[^\s<>\"']+", body, flags=re.I):
            cleaned = url.rstrip(".,);]>")
            if cleaned and cleaned not in known_urls:
                extracted_links.append({"text": "Link encontrado no e-mail", "url": cleaned})
                known_urls.add(cleaned)

        anchor_links = []

        for html_part in html_parts:
            pattern = re.compile(
                r"""<a\b[^>]*\bhref\s*=\s*(['"])(.*?)\1[^>]*>(.*?)</a\s*>""",
                re.IGNORECASE | re.DOTALL,
            )

            for match in pattern.finditer(html_part):
                url = html.unescape(match.group(2)).strip()
                label = html.unescape(
                    re.sub(r"<[^>]+>", " ", match.group(3))
                )
                label = " ".join(label.split()) or "Link do e-mail"

                if url.lower().startswith("https://"):
                    anchor_links.append((label, url))

        unique_links = list(dict.fromkeys(anchor_links))

        if unique_links:
            link_lines = [
                f"- {label}: {url}"
                for label, url in unique_links
            ]
            body = (
                body.rstrip()
                + "\\n\\nLinks extraídos dos botões e âncoras HTML:\\n"
                + "\\n".join(link_lines)
            )

        return {
            "id": message["id"],
            "thread_id": message.get("threadId"),
            "sender": headers.get("from", ""),
            "subject": headers.get("subject", ""),
            "date": headers.get("date", ""),
            "body": body.strip(),
            "links": extracted_links,
        }
