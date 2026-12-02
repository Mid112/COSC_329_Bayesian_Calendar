"""Reproducible, independent students plus a real same-day replanning demonstration."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

from .calendar_api import LocalCalendar, atomic_write
from .domain import Concept, Exam, Profile
from .model import export_cpts
from .planner import apply_plan, create_plan
from .report import write_html, write_plan_artifacts

DEMO_NOW = datetime.fromisoformat("2026-11-30T08:00:00-07:00")


def sample_profile(mastery: str | None, difficulty: str, stress: str, days: int) -> Profile:
    return Profile(
        timezone="America/Vancouver",
        stress=stress,
        exams=(
            Exam(
                id="cosc329-final",
                title="COSC 329 · Bayesian reasoning",
                at=(DEMO_NOW + timedelta(days=days)).replace(hour=9),
                concepts=tuple(
                    Concept(name, difficulty, mastery)
                    for name in (
                        "Conditional probability",
                        "Bayesian networks",
                        "Expected utility",
                    )
                ),
            ),
        ),
    )


def demo_profiles() -> list[tuple[str, str, str, Profile]]:
    return [
        (
            "struggling",
            "Struggling student",
            "Low mastery, hard concepts, low stress; exam in four days.",
            sample_profile("low", "hard", "low", 4),
        ),
        (
            "steady",
            "Steady student",
            "Medium mastery, easy concepts, low stress; exam in ten days.",
            sample_profile("medium", "easy", "low", 10),
        ),
        (
            "advanced",
            "Advanced student",
            "High mastery and high stress; exam in four days. Recovery has more value.",
            sample_profile("high", "easy", "high", 4),
        ),
        (
            "easy-unknown",
            "Easy concepts · unknown mastery",
            "Difficulty-only comparison: all mastery observations are withheld; "
            "low stress, four days left.",
            sample_profile(None, "easy", "low", 4),
        ),
        (
            "hard-unknown",
            "Hard concepts · unknown mastery",
            "Only difficulty changes from the preceding scenario. "
            "Inference integrates unknown mastery using its CPT.",
            sample_profile(None, "hard", "low", 4),
        ),
    ]


def demo_lecture() -> dict:
    return {
        "id": "lecture",
        "summary": "Existing lecture (preserved)",
        "start": {"dateTime": "2026-11-30T09:00:00-07:00"},
        "end": {"dateTime": "2026-11-30T10:00:00-07:00"},
    }


def updated_demo_profile(before: Profile) -> Profile:
    exam = before.exams[0]
    improved = replace(exam, concepts=tuple(replace(c, mastery="high") for c in exam.concepts))
    return replace(before, stress="high", exams=(improved,))


def run_demo(directory: Path) -> list[dict]:
    scenarios = []
    for slug, name, description, profile in demo_profiles():
        folder = directory / slug
        folder.mkdir(parents=True, exist_ok=True)
        # Reset only this explicitly generated demo fixture, making reruns reproducible.
        atomic_write(
            folder / "calendar.json",
            json.dumps({"events": [demo_lecture()]}, indent=2) + "\n",
        )
        calendar = LocalCalendar(folder / "calendar.json")
        plan = apply_plan(create_plan(profile, calendar, DEMO_NOW), calendar, DEMO_NOW)
        write_plan_artifacts(plan, folder)
        scenarios.append({"name": name, "description": description, "plan": plan})
    # A separate account fixture: update observed evidence, rerun, and clear the old block.
    folder = directory / "replanning"
    folder.mkdir(parents=True, exist_ok=True)
    atomic_write(folder / "calendar.json", '{"events": []}\n')
    calendar = LocalCalendar(folder / "calendar.json")
    before_profile = sample_profile("low", "hard", "low", 4)
    before = apply_plan(create_plan(before_profile, calendar, DEMO_NOW), calendar, DEMO_NOW)
    write_plan_artifacts(before, folder / "before")
    after_profile = updated_demo_profile(before_profile)
    after = apply_plan(create_plan(after_profile, calendar, DEMO_NOW), calendar, DEMO_NOW)
    write_plan_artifacts(after, folder / "after")
    scenarios.append(
        {
            "name": "Updated mastery · same calendar",
            "description": "Observed mastery changes from low to high and stress rises. "
            "Replanning changes the intensive block to rest and removes that future study event.",
            "plan": after,
        }
    )
    atomic_write(directory / "scenarios.json", json.dumps(scenarios, indent=2) + "\n")
    write_html(scenarios, directory / "report.html")
    export_cpts(directory / "cpts")
    return scenarios
