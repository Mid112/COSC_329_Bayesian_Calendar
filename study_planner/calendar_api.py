"""Calendar adapters: a persistent offline API and the real Google Calendar API."""

from __future__ import annotations

import copy
import json
import os
import tempfile
import uuid
from datetime import UTC, datetime, time
from pathlib import Path
from typing import Protocol
from zoneinfo import ZoneInfo

from icalendar import Calendar, Event

OWNER = "bayesian-study-planner-v1"
SCOPES = ["https://www.googleapis.com/auth/calendar.events"]


class CalendarError(RuntimeError):
    """An unavailable or invalid calendar must never look like an empty calendar."""


class CalendarAPI(Protocol):
    def list_events(self, start: datetime, end: datetime, timezone: str) -> list[dict]: ...
    def save_event(self, body: dict, event_id: str | None = None) -> dict: ...
    def delete_event(self, event_id: str) -> None: ...


def atomic_write(path: Path, content: str, private: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        if private:
            os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def event_bounds(event: dict, timezone: str) -> tuple[datetime, datetime]:
    """Return UTC bounds; all-day end dates are exclusive, as in Google's API."""
    # Google matches all-day events using the calendar's zone, which can differ
    # from the student's zone. The adapter preserves that collection metadata.
    default_timezone = event.get("_calendar_timezone", timezone)
    zone = ZoneInfo(default_timezone)

    def endpoint(data: dict) -> datetime:
        if "dateTime" in data:
            value = data["dateTime"]
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=ZoneInfo(data.get("timeZone", default_timezone)))
            return parsed.astimezone(UTC)
        return datetime.combine(
            datetime.fromisoformat(data["date"]).date(), time(), zone
        ).astimezone(UTC)

    try:
        start, end = endpoint(event["start"]), endpoint(event["end"])
        if start >= end:
            raise ValueError("event end is not after start")
        return start, end
    except (KeyError, TypeError, ValueError) as exc:
        raise CalendarError(
            f"Invalid bounds on calendar event {event.get('id', '(no id)')}: {exc}"
        ) from exc


def owned_for(event: dict, exam_id: str, day: str) -> bool:
    private = event.get("extendedProperties", {}).get("private", {})
    return (
        private.get("planner") == OWNER
        and private.get("examId") == exam_id
        and private.get("planDay") == day
    )


class LocalCalendar:
    """Google-shaped events persisted to JSON, useful without an account or network.

    A local file is intended for one CLI process at a time. Methods return copies
    so a preview cannot mutate the underlying calendar through object aliasing.
    """

    def __init__(self, path: Path):
        self.path = path
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                self.events = data["events"]
                if not isinstance(self.events, list) or any(
                    not isinstance(e, dict) or not isinstance(e.get("id"), str) for e in self.events
                ):
                    raise ValueError("events must be a list of objects with string ids")
                ids = [e["id"] for e in self.events]
                if len(ids) != len(set(ids)):
                    raise ValueError("event ids must be unique")
            except (KeyError, TypeError, ValueError) as exc:
                raise CalendarError(f"Invalid local calendar {path}: {exc}") from exc
        else:
            self.events = []

    def _persist(self) -> None:
        atomic_write(self.path, json.dumps({"events": self.events}, indent=2) + "\n")

    def list_events(self, start: datetime, end: datetime, timezone: str) -> list[dict]:
        start, end = start.astimezone(UTC), end.astimezone(UTC)
        result = []
        for event in self.events:
            if event.get("status") == "cancelled":
                continue
            begins, ends = event_bounds(event, timezone)
            if begins < end and ends > start:
                result.append(copy.deepcopy(event))
        return result

    def save_event(self, body: dict, event_id: str | None = None) -> dict:
        saved = copy.deepcopy(body)
        saved["id"] = event_id or uuid.uuid4().hex
        for index, event in enumerate(self.events):
            if event["id"] == saved["id"]:
                self.events[index] = saved
                break
        else:
            self.events.append(saved)
        self._persist()
        return copy.deepcopy(saved)

    def delete_event(self, event_id: str) -> None:
        self.events = [e for e in self.events if e["id"] != event_id]
        self._persist()


class GoogleCalendar:
    def __init__(self, service, calendar_id: str = "primary"):
        self.service = service
        self.calendar_id = calendar_id

    @classmethod
    def connect(cls, credentials_path: Path, token_path: Path, calendar_id: str):
        from google.auth.exceptions import RefreshError
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build

        credentials = None
        if token_path.exists():
            credentials = Credentials.from_authorized_user_file(str(token_path), SCOPES)
            if not credentials.has_scopes(SCOPES):
                raise CalendarError(
                    "OAuth token has insufficient scopes; remove it and authorize again"
                )
        if not credentials or not credentials.valid:
            if credentials and credentials.expired and credentials.refresh_token:
                try:
                    credentials.refresh(Request())
                except RefreshError as exc:
                    raise CalendarError(
                        "OAuth token refresh failed; remove token.json and reconnect"
                    ) from exc
            else:
                if not credentials_path.exists():
                    raise CalendarError(
                        f"Missing Google OAuth client file: {credentials_path}. See README.md."
                    )
                flow = InstalledAppFlow.from_client_secrets_file(str(credentials_path), SCOPES)
                credentials = flow.run_local_server(port=0)
            atomic_write(token_path, credentials.to_json(), private=True)
        return cls(
            build("calendar", "v3", credentials=credentials, cache_discovery=False), calendar_id
        )

    def list_events(self, start: datetime, end: datetime, timezone: str) -> list[dict]:
        result, page_token = [], None
        try:
            while True:
                page = (
                    self.service.events()
                    .list(
                        calendarId=self.calendar_id,
                        timeMin=start.isoformat(),
                        timeMax=end.isoformat(),
                        timeZone=timezone,
                        singleEvents=True,
                        orderBy="startTime",
                        maxResults=2500,
                        pageToken=page_token,
                    )
                    .execute(num_retries=3)
                )
                for event in page.get("items", []):
                    if event.get("status") != "cancelled":
                        result.append(
                            {**event, "_calendar_timezone": page.get("timeZone", timezone)}
                        )
                page_token = page.get("nextPageToken")
                if not page_token:
                    return result
        except Exception as exc:
            raise CalendarError(f"Could not read Google Calendar: {exc}") from exc

    def save_event(self, body: dict, event_id: str | None = None) -> dict:
        try:
            if event_id:
                return (
                    self.service.events()
                    .patch(
                        calendarId=self.calendar_id,
                        eventId=event_id,
                        body=body,
                        sendUpdates="none",
                    )
                    .execute(num_retries=3)
                )
            # A random API-valid id makes retrying an uncertain insert safe.
            payload = {**body, "id": uuid.uuid4().hex}
            try:
                return (
                    self.service.events()
                    .insert(
                        calendarId=self.calendar_id,
                        body=payload,
                        sendUpdates="none",
                    )
                    .execute(num_retries=3)
                )
            except Exception as exc:
                if getattr(getattr(exc, "resp", None), "status", None) != 409:
                    raise
                existing = (
                    self.service.events()
                    .get(
                        calendarId=self.calendar_id,
                        eventId=payload["id"],
                    )
                    .execute(num_retries=3)
                )
                if existing.get("extendedProperties") != payload.get("extendedProperties"):
                    raise CalendarError("Insert id collision with an unrelated event") from exc
                return existing
        except Exception as exc:
            raise CalendarError(f"Could not save Google Calendar event: {exc}") from exc

    def delete_event(self, event_id: str) -> None:
        try:
            self.service.events().delete(
                calendarId=self.calendar_id,
                eventId=event_id,
                sendUpdates="none",
            ).execute(num_retries=3)
        except Exception as exc:
            if getattr(getattr(exc, "resp", None), "status", None) not in (404, 410):
                raise CalendarError(f"Could not remove Google Calendar event: {exc}") from exc


def export_ics(events: list[dict], path: Path, timezone: str, generated_at: datetime) -> None:
    calendar = Calendar()
    calendar.add("prodid", "-//Bayesian Study Planner//EN")
    calendar.add("version", "2.0")
    for event in events:
        start, end = event_bounds(event, timezone)
        item = Event()
        item.add("uid", f"{event['id']}@bayesian-study-planner.local")
        item.add("dtstamp", generated_at.astimezone(UTC))
        item.add("dtstart", start)
        item.add("dtend", end)
        item.add("summary", event.get("summary", "Study session"))
        item.add("description", event.get("description", ""))
        calendar.add_component(item)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(calendar.to_ical())
