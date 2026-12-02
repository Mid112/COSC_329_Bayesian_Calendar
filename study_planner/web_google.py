"""Desktop Google OAuth flow for the local browser interface."""

from __future__ import annotations

import json
import secrets
import time
from pathlib import Path

from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from oauthlib.oauth2 import OAuth2Error
from requests.exceptions import RequestException

from .calendar_api import SCOPES, CalendarError, GoogleCalendar, atomic_write

AUTH_URI = "https://accounts.google.com/o/oauth2/auth"
TOKEN_URI = "https://oauth2.googleapis.com/token"


class WebGoogle:
    def __init__(self, directory: Path):
        self.client_path = directory / "credentials.json"
        self.token_path = directory / "token.json"
        self.pending: tuple[float, str, Flow] | None = None

    def client_config(self) -> dict:
        path = self.client_path if self.client_path.exists() else Path("credentials.json")
        if not path.exists():
            raise CalendarError("Add your Google Desktop OAuth file before connecting.")
        try:
            return self.valid_config(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError) as exc:
            raise CalendarError("Upload a valid Google Desktop OAuth client file.") from exc

    @staticmethod
    def valid_config(data: object) -> dict:
        installed = data.get("installed") if isinstance(data, dict) else None
        if isinstance(installed, dict):
            client_id, secret = installed.get("client_id"), installed.get("client_secret")
            if (
                isinstance(client_id, str)
                and client_id.endswith(".apps.googleusercontent.com")
                and isinstance(secret, str)
                and secret.strip()
            ):
                return {
                    "installed": {
                        "client_id": client_id,
                        "client_secret": secret,
                        "auth_uri": AUTH_URI,
                        "token_uri": TOKEN_URI,
                    }
                }
        raise ValueError("Choose the JSON file downloaded for a Google Desktop OAuth client.")

    def configure(self, config: object) -> None:
        validated = self.valid_config(config)
        atomic_write(self.client_path, json.dumps(validated), private=True)
        self.disconnect()

    def status(self) -> dict:
        try:
            self.client_config()
            configured = True
        except CalendarError:
            configured = False
        return {"configured": configured, "connected": self.token_path.is_file()}

    def start(self, redirect_uri: str) -> str:
        flow = Flow.from_client_config(
            self.client_config(),
            scopes=SCOPES,
            autogenerate_code_verifier=True,
        )
        flow.redirect_uri = redirect_uri
        url, state = flow.authorization_url(access_type="offline", prompt="consent select_account")
        self.pending = (time.monotonic(), state, flow)
        return url

    def finish(self, query: dict[str, list[str]]) -> str:
        pending = self.pending
        state = query.get("state", [""])[0]
        if not pending or not state.isascii() or not secrets.compare_digest(pending[1], state):
            return "expired"
        self.pending = None
        if time.monotonic() - pending[0] > 600:
            return "expired"
        if "error" in query:
            return "denied"
        code = query.get("code", [""])[0]
        if not code:
            return "failed"
        flow = pending[2]
        try:
            flow.fetch_token(code=code, timeout=15)
            credentials = flow.credentials
            granted = credentials.granted_scopes
            if not credentials.refresh_token or (granted and not set(SCOPES) <= set(granted)):
                return "failed"
            atomic_write(self.token_path, credentials.to_json(), private=True)
        except (GoogleAuthError, OAuth2Error, RequestException, ValueError, OSError, Warning):
            return "failed"
        return "connected"

    def disconnect(self) -> None:
        self.token_path.unlink(missing_ok=True)
        self.pending = None

    def calendar(self) -> GoogleCalendar:
        if not self.token_path.exists():
            raise CalendarError("Connect Google Calendar first, or choose the practice calendar.")
        try:
            credentials = Credentials.from_authorized_user_file(str(self.token_path), SCOPES)
            if not credentials.valid:
                credentials.refresh(Request())
                atomic_write(self.token_path, credentials.to_json(), private=True)
            service = build("calendar", "v3", credentials=credentials, cache_discovery=False)
        except (GoogleAuthError, RequestException, OSError, ValueError) as exc:
            raise CalendarError(
                "Google authorization could not be used. Reconnect and retry."
            ) from exc
        return GoogleCalendar(service)
