import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

import pytest
from oauthlib.oauth2 import InvalidGrantError

from study_planner.calendar_api import LocalCalendar
from study_planner.web import Application, read_profile, simulations
from study_planner.web_google import WebGoogle

CLIENT = {
    "installed": {
        "client_id": "test.apps.googleusercontent.com",
        "client_secret": "sample",
        "auth_uri": "https://example.invalid",
    }
}
REDIRECT = "http://127.0.0.1:8765/oauth/callback"


def form_data():
    data = json.loads(Path("examples/student.json").read_text())
    data["timezone"] = "UTC"
    data["availability"] = {"start": "00:00", "end": "23:59", "max_study_hours": 5}
    data["exams"][0]["exam_at"] = (datetime.now(UTC) + timedelta(days=4)).strftime("%Y-%m-%dT%H:%M")
    return data


def test_preview_persists_only_after_apply_and_replans(tmp_path):
    # Fix planning time and use an isolated calendar to exercise the whole workflow.
    now = datetime(2026, 11, 30, 8, tzinfo=UTC)
    profile = form_data()
    profile["availability"]["start"] = "09:00"
    profile["exams"][0]["exam_at"] = "2026-12-04T09:00"
    app = Application(tmp_path)
    with (
        patch("study_planner.web.datetime", wraps=datetime) as clock,
        patch("study_planner.planner.datetime", wraps=datetime) as planner_clock,
    ):
        clock.now.return_value = planner_clock.now.return_value = now
        first = app.preview({"profile": profile})
        assert first["plan"]["items"][0]["action"] == "intense"
        assert not app.calendar_path.exists()
        assert app.practice_events("UTC") == []
        saved = app.apply(first["key"])
        assert saved["plan"]["calendar_changes"][0]["operation"] == "create"
        assert len(LocalCalendar(app.calendar_path).events) == 1
        assert app.practice_events("UTC") == [
            {
                "title": "Intensive study — COSC 329 Final",
                "start": "2026-11-30T09:00:00+00:00",
                "end": "2026-11-30T14:00:00+00:00",
                "all_day": False,
            }
        ]
        with pytest.raises(ValueError, match="expired"):
            app.apply(first["key"])

        profile["stress"] = "high"
        for concept in profile["exams"][0]["concepts"]:
            concept["mastery"] = "high"
        second = app.preview({"profile": profile})
        assert second["plan"]["items"][0]["action"] == "rest"
        removed = app.apply(second["key"])
        assert removed["plan"]["calendar_changes"][0]["operation"] == "delete"
        assert LocalCalendar(app.calendar_path).events == []
        assert app.practice_events("UTC") == []


def test_form_interprets_exam_time_in_selected_timezone():
    data = form_data()
    data["timezone"] = "Asia/Tokyo"
    data["exams"][0]["exam_at"] = "2026-12-04T09:00"
    exam = read_profile(data).exams[0]
    assert exam.at.astimezone(UTC) == datetime(2026, 12, 4, tzinfo=UTC)


@pytest.mark.parametrize("value", ["2027-03-14T02:30", "2027-11-07T01:30"])
def test_form_rejects_nonexistent_or_ambiguous_clock_change_times(value):
    data = form_data()
    data["timezone"] = "America/Los_Angeles"
    data["exams"][0]["exam_at"] = value
    with pytest.raises(ValueError, match="clock change"):
        read_profile(data)


def test_demo_endpoint_produces_all_actions_and_controlled_difficulty_pair():
    cases = {case["id"]: case for case in simulations()}
    decisions = {name: case["plan"]["items"][0]["action"] for name, case in cases.items()}
    assert decisions == {
        "struggling": "intense",
        "steady": "light",
        "advanced": "rest",
        "easy-unknown": "light",
        "hard-unknown": "intense",
        "replanning": "rest",
    }
    easy, hard = cases["easy-unknown"], cases["hard-unknown"]
    assert easy["days"] == hard["days"] and easy["stress"] == hard["stress"]
    assert all(c["mastery"] is None for c in easy["concepts"] + hard["concepts"])
    assert cases["replanning"]["plan"]["calendar_changes"][0]["operation"] == "delete"


def test_google_desktop_flow_uses_pkce_state_and_private_tokens(tmp_path):
    google = WebGoogle(tmp_path)
    google.configure(CLIENT)
    url = urlsplit(google.start(REDIRECT))
    query = parse_qs(url.query)
    assert url.netloc == "accounts.google.com"
    assert query["redirect_uri"] == [REDIRECT]
    assert query["code_challenge_method"] == ["S256"]
    assert google.finish({"state": ["wrong"], "code": ["example"]}) == "expired"
    flow = google.pending[2]
    fetch_token = Mock()
    credentials = Mock(refresh_token="sample-refresh", granted_scopes=None)
    credentials.to_json.return_value = '{"refresh_token": "sample-refresh"}'
    with (
        patch.object(flow, "fetch_token", fetch_token),
        patch.object(type(flow), "credentials", credentials),
    ):
        assert google.finish({"state": query["state"], "code": ["example"]}) == "connected"
        fetch_token.assert_called_once_with(code="example", timeout=15)
    assert google.status() == {"configured": True, "connected": True}
    assert google.token_path.stat().st_mode & 0o777 == 0o600
    google.disconnect()
    assert google.status() == {"configured": True, "connected": False}


def test_google_token_rejection_returns_to_the_browser(tmp_path):
    google = WebGoogle(tmp_path)
    google.configure(CLIENT)
    query = parse_qs(urlsplit(google.start(REDIRECT)).query)
    flow = google.pending[2]
    with patch.object(flow, "fetch_token", side_effect=InvalidGrantError()):
        assert google.finish({"state": query["state"], "code": ["expired"]}) == "failed"
    assert not google.token_path.exists()
    assert google.finish({"state": query["state"], "code": ["replayed"]}) == "expired"
