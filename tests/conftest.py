from dataclasses import replace
from datetime import datetime

import pytest

from study_planner.calendar_api import LocalCalendar
from study_planner.demo import sample_profile


@pytest.fixture
def now():
    return datetime.fromisoformat("2026-11-30T08:00:00-07:00")


@pytest.fixture
def profile():
    return sample_profile("low", "hard", "low", 4)


@pytest.fixture
def advanced(profile):
    exam = replace(
        profile.exams[0],
        concepts=tuple(replace(c, mastery="high") for c in profile.exams[0].concepts),
    )
    return replace(profile, stress="high", exams=(exam,))


@pytest.fixture
def calendar(tmp_path):
    return LocalCalendar(tmp_path / "calendar.json")


def event(start="2026-11-30T09:00:00-07:00", end="2026-11-30T10:00:00-07:00", **extra):
    return {
        "summary": "Existing commitment",
        "start": {"dateTime": start},
        "end": {"dateTime": end},
        **extra,
    }
