import copy
from dataclasses import replace
from datetime import UTC, datetime, time, timedelta

import pytest
from conftest import event

from study_planner.calendar_api import OWNER, CalendarError, event_bounds
from study_planner.planner import apply_plan, create_plan, find_slot


def test_preview_is_read_only_and_study_avoids_existing_events(profile, calendar, now):
    calendar.save_event(event())
    original = calendar.path.read_bytes()
    plan = create_plan(profile, calendar, now)
    chosen = plan["items"][0]
    assert chosen["action"] == "intense"
    assert chosen["event"]["start"]["dateTime"] == "2026-11-30T10:00:00-07:00"
    assert calendar.path.read_bytes() == original
    assert not plan["applied"]


def test_repeat_planning_updates_existing_event_without_duplicates(profile, calendar, now):
    first = apply_plan(create_plan(profile, calendar, now), calendar, now)
    first_id = first["items"][0]["event"]["id"]
    second = apply_plan(create_plan(profile, calendar, now), calendar, now)
    assert len(calendar.events) == 1
    assert second["items"][0]["event"]["id"] == first_id
    assert second["calendar_changes"] == [{"operation": "update", "event_id": first_id}]
    with pytest.raises(ValueError, match="already been applied"):
        apply_plan(second, calendar, now)


def test_rest_removes_only_owned_future_sessions(profile, advanced, calendar, now):
    manual = calendar.save_event(
        event(
            "2026-11-30T19:00:00-07:00",
            "2026-11-30T20:00:00-07:00",
            summary="Intensive study — COSC 329",
        )
    )
    apply_plan(create_plan(profile, calendar, now), calendar, now)
    plan = apply_plan(create_plan(advanced, calendar, now), calendar, now)
    assert plan["items"][0]["action"] == "rest"
    assert calendar.events == [manual]


def test_another_exams_managed_events_are_preserved(advanced, calendar, now):
    other = calendar.save_event(
        event(
            extendedProperties={
                "private": {"planner": OWNER, "examId": "different-exam", "planDay": "2026-11-30"}
            }
        )
    )
    apply_plan(create_plan(advanced, calendar, now), calendar, now)
    assert calendar.events == [other]


def test_all_day_calendar_event_blocks_all_study(profile, calendar, now):
    calendar.save_event(
        {"summary": "Away", "start": {"date": "2026-11-30"}, "end": {"date": "2026-12-01"}}
    )
    item = create_plan(profile, calendar, now)["items"][0]
    assert item["action"] == "rest"
    assert item["unconstrained_action"] == "intense"
    assert all(not r["feasible"] for r in item["evaluations"] if r["hours"])


def test_transparent_events_do_not_block_study(profile, calendar, now):
    calendar.save_event(
        event("2026-11-30T09:00:00-07:00", "2026-11-30T20:00:00-07:00", transparency="transparent")
    )
    plan = create_plan(profile, calendar, now)
    assert plan["items"][0]["action"] == "intense"
    apply_plan(plan, calendar, now)


def test_budget_can_rule_out_intense_action(profile, calendar, now):
    profile = replace(profile, max_study_hours=1)
    item = create_plan(profile, calendar, now)["items"][0]
    intense = next(r for r in item["evaluations"] if r["action"] == "intense")
    assert not intense["feasible"]
    assert intense["infeasible_reason"] == "Daily study budget exceeded"
    assert item["action"] in ("light", "rest")


def test_overlapping_busy_events_do_not_leave_false_gaps(profile, calendar, now):
    calendar.save_event(event("2026-11-30T09:00:00-07:00", "2026-11-30T12:00:00-07:00"))
    calendar.save_event(event("2026-11-30T11:00:00-07:00", "2026-11-30T14:00:00-07:00"))
    item = create_plan(profile, calendar, now)["items"][0]
    assert item["event"]["start"]["dateTime"] == "2026-11-30T14:00:00-07:00"


def test_started_session_is_preserved_and_not_rescheduled(profile, calendar, now):
    applied = apply_plan(create_plan(profile, calendar, now), calendar, now)
    old = copy.deepcopy(calendar.events)
    later = now.replace(hour=11)
    item = create_plan(profile, calendar, later)["items"][0]
    assert item["action"] == "already_started"
    assert item["replace_event_ids"] == []
    apply_plan(create_plan(profile, calendar, later), calendar, later)
    assert calendar.events == old
    assert applied["items"][0]["event"]["id"] == old[0]["id"]


def test_expired_exam_does_not_get_a_session(profile, calendar, now):
    expired = replace(profile.exams[0], at=now - timedelta(minutes=1))
    plan = create_plan(replace(profile, exams=(expired,)), calendar, now)
    assert plan["items"][0]["action"] == "expired"


def test_no_scheduling_after_window_or_exam(profile, calendar, now):
    late = now.replace(hour=21)
    assert create_plan(profile, calendar, late)["items"][0]["action"] == "rest"
    exam = replace(profile.exams[0], at=now.replace(hour=9, minute=30))
    assert create_plan(replace(profile, exams=(exam,)), calendar, now)["items"][0]["event"] is None


def test_multi_exam_deadline_order_and_shared_budget(profile, calendar, now):
    exam = profile.exams[0]
    later = replace(exam, id="later", at=exam.at + timedelta(days=1))
    plan = create_plan(replace(profile, exams=(later, exam)), calendar, now)
    assert plan["items"][0]["exam_id"] == exam.id
    assert plan["items"][0]["action"] == "intense"
    assert plan["items"][1]["action"] == "rest"
    assert plan["remaining_study_hours"] == 0


def test_fresh_busy_conflict_aborts_before_writing(profile, calendar, now):
    plan = create_plan(profile, calendar, now)
    calendar.save_event(event())
    original = copy.deepcopy(calendar.events)
    with pytest.raises(CalendarError, match="now conflicts"):
        apply_plan(plan, calendar, now)
    assert calendar.events == original


def test_changed_managed_event_aborts_replanning(profile, calendar, now):
    apply_plan(create_plan(profile, calendar, now), calendar, now)
    plan = create_plan(profile, calendar, now)
    calendar.events[0]["end"]["dateTime"] = "2026-11-30T16:00:00-07:00"
    with pytest.raises(CalendarError, match="changed after preview"):
        apply_plan(plan, calendar, now)


def test_stale_plan_aborts(profile, calendar, now):
    plan = create_plan(profile, calendar, now)
    with pytest.raises(CalendarError, match="stale"):
        apply_plan(plan, calendar, now + timedelta(minutes=6))
    assert calendar.events == []


def test_ownership_check_rejects_tampered_delete(advanced, calendar, now):
    manual = calendar.save_event(event())
    plan = create_plan(advanced, calendar, now)
    plan["items"][0]["replace_event_ids"] = [manual["id"]]
    with pytest.raises(CalendarError, match="not owned"):
        apply_plan(plan, calendar, now)
    assert calendar.events == [manual]


def test_slot_rounding_and_timezone_offsets():
    start = datetime.fromisoformat("2026-11-30T17:01:00+00:00")
    end = start + timedelta(hours=5)
    busy = [
        (
            datetime.fromisoformat("2026-11-30T09:00:00-07:00"),
            datetime.fromisoformat("2026-11-30T10:07:00-07:00"),
        )
    ]
    slot = find_slot(start, end, 1, busy)
    assert slot[0] == datetime.fromisoformat("2026-11-30T17:15:00+00:00")
    assert (slot[1] - slot[0]).total_seconds() == 3600


def test_dst_all_day_interval_is_23_actual_hours():
    start, end = event_bounds(
        {"start": {"date": "2027-03-14"}, "end": {"date": "2027-03-15"}}, "America/Los_Angeles"
    )
    assert (end - start).total_seconds() == 23 * 3600


def test_nonexistent_dst_availability_is_rejected(profile, calendar):
    day = datetime.fromisoformat("2027-03-14T00:00:00-08:00")
    exam = replace(profile.exams[0], at=day + timedelta(days=4))
    invalid = replace(profile, timezone="America/Los_Angeles", day_start=time(2, 30), exams=(exam,))
    with pytest.raises(ValueError, match="does not exist"):
        create_plan(invalid, calendar, day)


def test_naive_planning_time_is_rejected(profile, calendar):
    with pytest.raises(ValueError, match="UTC offset"):
        create_plan(profile, calendar, datetime(2026, 11, 30))


def test_duplicate_managed_events_are_deduplicated(profile, calendar, now):
    apply_plan(create_plan(profile, calendar, now), calendar, now)
    duplicate = copy.deepcopy(calendar.events[0])
    duplicate.pop("id")
    calendar.save_event(duplicate)
    assert len(calendar.events) == 2
    apply_plan(create_plan(profile, calendar, now), calendar, now)
    assert len(calendar.events) == 1


def test_session_duration_is_absolute_across_dst():
    start = datetime.fromisoformat("2027-11-07T00:00:00-07:00")
    end = datetime.fromisoformat("2027-11-07T07:00:00-07:00")
    slot = find_slot(start, end, 5, [])
    assert slot[1] - slot[0] == timedelta(hours=5)
    assert slot[0].tzinfo == UTC


def test_slot_finder_matches_independent_exhaustive_search():
    import random

    rng = random.Random(329)
    start = datetime(2026, 11, 30, 9, tzinfo=UTC)
    end = start + timedelta(hours=11)
    for _ in range(100):
        busy = []
        for _ in range(rng.randrange(8)):
            left = rng.randrange(44)
            right = rng.randrange(left + 1, 49)
            busy.append(
                (start + timedelta(minutes=15 * left), start + timedelta(minutes=15 * right))
            )
        hours = rng.choice([1, 5])
        candidates = [start + timedelta(minutes=15 * step) for step in range(45)]
        expected = next(
            (
                (s, s + timedelta(hours=hours))
                for s in candidates
                if s + timedelta(hours=hours) <= end
                and all(not (s < b and s + timedelta(hours=hours) > a) for a, b in busy)
            ),
            None,
        )
        assert find_slot(start, end, hours, busy) == expected


def test_partial_api_failure_reports_completed_changes(profile, advanced, calendar, now):
    from unittest.mock import Mock

    apply_plan(create_plan(profile, calendar, now), calendar, now)
    another = replace(
        profile.exams[0], id="another-exam", at=profile.exams[0].at + timedelta(days=1)
    )
    plan = create_plan(
        replace(advanced, exams=(*advanced.exams, another), stress="low"), calendar, now
    )
    calendar.save_event = Mock(side_effect=CalendarError("network failure"))
    with pytest.raises(CalendarError, match="stopped after 1 change"):
        apply_plan(plan, calendar, now)
    assert calendar.events == []
