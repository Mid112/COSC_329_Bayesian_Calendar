import json
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from conftest import event
from icalendar import Calendar

from study_planner.calendar_api import CalendarError, GoogleCalendar, LocalCalendar, event_bounds
from study_planner.planner import apply_plan, create_plan
from study_planner.report import write_plan_artifacts


def test_google_reads_all_pages_and_expands_recurrence(now):
    service = Mock()
    service.events.return_value.list.return_value.execute.side_effect = [
        {"items": [{"id": "1"}], "nextPageToken": "page2"},
        {"items": [{"id": "2"}, {"id": "cancelled", "status": "cancelled"}]},
    ]
    result = GoogleCalendar(service).list_events(now, now + timedelta(days=1), "America/Vancouver")
    assert [e["id"] for e in result] == ["1", "2"]
    calls = service.events.return_value.list.call_args_list
    assert calls[0].kwargs["singleEvents"] is True
    assert calls[1].kwargs["pageToken"] == "page2"
    assert calls[0].kwargs["timeMin"] == now.isoformat()


def test_google_errors_do_not_look_like_empty_calendar(now):
    service = Mock()
    service.events.return_value.list.return_value.execute.side_effect = RuntimeError("API offline")
    with pytest.raises(CalendarError, match="Could not read"):
        GoogleCalendar(service).list_events(now, now + timedelta(days=1), "America/Vancouver")


def test_google_integration_exercises_real_request_shapes(profile, advanced, tmp_path, now):
    service = Mock()
    service.events.return_value.list.return_value.execute.return_value = {"items": []}
    service.events.return_value.insert.return_value.execute.side_effect = lambda **kw: {
        **service.events.return_value.insert.call_args.kwargs["body"]
    }
    api = GoogleCalendar(service, "study-calendar")
    plan = apply_plan(create_plan(profile, api, now), api, now)
    inserted = service.events.return_value.insert.call_args.kwargs
    assert inserted["calendarId"] == "study-calendar"
    assert inserted["body"]["start"]["timeZone"] == "America/Vancouver"
    assert len(inserted["body"]["id"]) == 32
    saved = plan["items"][0]["event"]
    service.events.return_value.list.return_value.execute.return_value = {"items": [saved]}
    service.events.return_value.patch.return_value.execute.return_value = saved
    apply_plan(create_plan(profile, api, now), api, now)
    assert service.events.return_value.patch.call_args.kwargs["eventId"] == saved["id"]
    apply_plan(create_plan(advanced, api, now), api, now)
    assert service.events.return_value.delete.call_args.kwargs["eventId"] == saved["id"]
    write_plan_artifacts(plan, tmp_path)
    ics = Calendar.from_ical((tmp_path / "study-plan.ics").read_bytes())
    sessions = ics.walk("VEVENT")
    assert len(sessions) == 1
    assert sessions[0].decoded("dtend") - sessions[0].decoded("dtstart") == timedelta(hours=5)


def test_local_calendar_round_trip_and_copy_isolation(tmp_path, now):
    api = LocalCalendar(tmp_path / "calendar.json")
    saved = api.save_event(event())
    saved["summary"] = "mutated"
    reread = LocalCalendar(api.path)
    result = reread.list_events(now, now + timedelta(days=1), "America/Vancouver")
    assert result[0]["summary"] == "Existing commitment"
    result[0]["summary"] = "changed again"
    assert reread.events[0]["summary"] == "Existing commitment"
    reread.delete_event(result[0]["id"])
    assert json.loads(api.path.read_text())["events"] == []


@pytest.mark.parametrize(
    "content",
    ['{"events": "invalid"}', "invalid json", '{"events": [{"id":"same"}, {"id":"same"}]}'],
)
def test_corrupt_local_calendar_is_rejected(tmp_path, content):
    path = tmp_path / "calendar.json"
    path.write_text(content)
    with pytest.raises(CalendarError):
        LocalCalendar(path)


def test_malformed_calendar_interval_is_rejected():
    with pytest.raises(CalendarError):
        event_bounds(event(end="2026-11-30T08:00:00-07:00"), "America/Vancouver")


def test_offsetless_api_event_uses_explicit_timezone():
    raw = {
        "start": {"dateTime": "2026-11-30T09:00:00", "timeZone": "America/Vancouver"},
        "end": {"dateTime": "2026-11-30T10:00:00", "timeZone": "America/Vancouver"},
    }
    start, _ = event_bounds(raw, "Europe/London")
    assert start.hour == 16


def test_all_day_google_event_uses_calendar_zone_not_student_zone(now):
    service = Mock()
    service.events.return_value.list.return_value.execute.return_value = {
        "timeZone": "Asia/Tokyo",
        "items": [{"id": "away", "start": {"date": "2026-11-30"}, "end": {"date": "2026-12-01"}}],
    }
    events = GoogleCalendar(service).list_events(now, now + timedelta(days=1), "America/Vancouver")
    start, end = event_bounds(events[0], "America/Vancouver")
    assert start.isoformat() == "2026-11-29T15:00:00+00:00"
    assert end.isoformat() == "2026-11-30T15:00:00+00:00"


class APIError(Exception):
    def __init__(self, status):
        super().__init__(f"HTTP {status}")
        self.resp = SimpleNamespace(status=status)


def test_uncertain_google_insert_recovers_by_same_id():
    service = Mock()
    service.events.return_value.insert.return_value.execute.side_effect = APIError(409)
    service.events.return_value.get.return_value.execute.side_effect = lambda **kw: {
        **service.events.return_value.insert.call_args.kwargs["body"]
    }
    body = event(extendedProperties={"private": {"planner": "test-owner"}})
    saved = GoogleCalendar(service).save_event(body)
    assert service.events.return_value.get.call_args.kwargs["eventId"] == saved["id"]


def test_google_insert_id_collision_is_reported():
    service = Mock()
    service.events.return_value.insert.return_value.execute.side_effect = APIError(409)
    service.events.return_value.get.return_value.execute.return_value = {
        "extendedProperties": {"private": {"planner": "someone-else"}}
    }
    with pytest.raises(CalendarError, match="collision"):
        GoogleCalendar(service).save_event(event())


@pytest.mark.parametrize("status", [404, 410])
def test_delete_is_idempotent_for_already_deleted_google_event(status):
    service = Mock()
    service.events.return_value.delete.return_value.execute.side_effect = APIError(status)
    GoogleCalendar(service).delete_event("already-gone")


def test_delete_permission_failure_is_reported():
    service = Mock()
    service.events.return_value.delete.return_value.execute.side_effect = APIError(403)
    with pytest.raises(CalendarError, match="Could not remove"):
        GoogleCalendar(service).delete_event("private")


def test_oauth_refresh_is_persisted_privately(tmp_path):
    token = tmp_path / "token.json"
    token.write_text("{}")
    credentials = Mock(valid=False, expired=True, refresh_token="existing-refresh-token")
    credentials.to_json.return_value = '{"refreshed": true}'
    with (
        patch(
            "google.oauth2.credentials.Credentials.from_authorized_user_file",
            return_value=credentials,
        ),
        patch("googleapiclient.discovery.build"),
    ):
        GoogleCalendar.connect(tmp_path / "credentials.json", token, "primary")
    credentials.refresh.assert_called_once()
    assert json.loads(token.read_text()) == {"refreshed": True}
    assert token.stat().st_mode & 0o777 == 0o600


def test_oauth_insufficient_scope_is_rejected(tmp_path):
    token = tmp_path / "token.json"
    token.write_text("{}")
    credentials = Mock()
    credentials.has_scopes.return_value = False
    with (
        patch(
            "google.oauth2.credentials.Credentials.from_authorized_user_file",
            return_value=credentials,
        ),
        pytest.raises(CalendarError, match="insufficient scopes"),
    ):
        GoogleCalendar.connect(tmp_path / "credentials.json", token, "primary")


def test_first_oauth_authorization_uses_desktop_flow(tmp_path):
    client, token = tmp_path / "credentials.json", tmp_path / "token.json"
    client.write_text("{}")
    credentials = Mock()
    credentials.to_json.return_value = '{"authorized": true}'
    with (
        patch("google_auth_oauthlib.flow.InstalledAppFlow.from_client_secrets_file") as flow,
        patch("googleapiclient.discovery.build"),
    ):
        flow.return_value.run_local_server.return_value = credentials
        GoogleCalendar.connect(client, token, "primary")
        flow.return_value.run_local_server.assert_called_once_with(port=0)
    assert json.loads(token.read_text()) == {"authorized": True}
