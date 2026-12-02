"""Validated inputs and shared decision types. Dates always carry a timezone."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

MASTERY_STATES = ("low", "medium", "high")
STRESS_STATES = ("low", "medium", "high")
DIFFICULTY_STATES = ("easy", "hard")


def parse_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"Timestamp must include a UTC offset: {value!r}")
    return parsed


def nonempty(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a nonempty string")
    return value.strip()


def choice(value: object, states: tuple[str, ...], label: str) -> str:
    if value not in states:
        raise ValueError(f"{label} must be one of {', '.join(states)}")
    return str(value)


def finite_number(value: object, label: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a number")
    result = float(value)
    if not math.isfinite(result) or not minimum <= result <= maximum:
        raise ValueError(f"{label} must be between {minimum} and {maximum}")
    return result


@dataclass(frozen=True)
class Concept:
    name: str
    difficulty: str
    mastery: str | None = None

    def __post_init__(self):
        nonempty(self.name, "Concept name")
        choice(self.difficulty, DIFFICULTY_STATES, "Concept difficulty")
        if self.mastery is not None:
            choice(self.mastery, MASTERY_STATES, "Concept mastery")


@dataclass(frozen=True)
class Exam:
    id: str
    title: str
    at: datetime
    concepts: tuple[Concept, ...]

    def __post_init__(self):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", self.id):
            raise ValueError("Exam id must contain 1–80 letters, digits, underscores or hyphens")
        nonempty(self.title, "Exam title")
        if self.at.tzinfo is None or self.at.utcoffset() is None:
            raise ValueError("Exam datetime must include a UTC offset")
        if len(self.concepts) != 3:
            raise ValueError("Each exam must have exactly three concepts (the 10-node model)")
        if len({c.name.casefold() for c in self.concepts}) != 3:
            raise ValueError("Concept names must be unique within an exam")


@dataclass(frozen=True)
class Preferences:
    success_reward: float = 100.0
    medium_stress_cost: float = 12.0
    high_stress_cost: float = 40.0
    hourly_cost: float = 3.0

    def __post_init__(self):
        for name in self.__dataclass_fields__:
            finite_number(getattr(self, name), name, 0, 1000)
        if self.success_reward <= 0:
            raise ValueError("success_reward must be positive")
        if self.high_stress_cost < self.medium_stress_cost:
            raise ValueError("high_stress_cost must be at least medium_stress_cost")


@dataclass(frozen=True)
class Profile:
    timezone: str
    stress: str
    exams: tuple[Exam, ...]
    day_start: time = time(9)
    day_end: time = time(20)
    max_study_hours: float = 5.0
    preferences: Preferences = Preferences()

    def __post_init__(self):
        ZoneInfo(self.timezone)
        choice(self.stress, STRESS_STATES, "stress")
        if self.day_start >= self.day_end:
            raise ValueError("availability.start must be earlier than availability.end")
        if self.day_start.tzinfo is not None or self.day_end.tzinfo is not None:
            raise ValueError("Availability times must be local HH:MM values without offsets")
        finite_number(self.max_study_hours, "max_study_hours", 0, 12)
        if not self.exams:
            raise ValueError("Provide at least one exam")
        if len({e.id for e in self.exams}) != len(self.exams):
            raise ValueError("Exam ids must be unique")

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @classmethod
    def from_dict(cls, data: dict) -> Profile:
        if not isinstance(data, dict):
            raise ValueError("Profile must be a JSON object")
        allowed = {"timezone", "stress", "exams", "availability", "preferences"}
        if extra := set(data) - allowed:
            raise ValueError(f"Unknown profile field(s): {', '.join(sorted(extra))}")
        try:
            exams = tuple(
                Exam(
                    id=nonempty(e["id"], "Exam id"),
                    title=nonempty(e["title"], "Exam title"),
                    at=parse_datetime(e["exam_at"]),
                    concepts=tuple(Concept(**c) for c in e["concepts"]),
                )
                for e in data["exams"]
            )
            availability = data.get("availability", {})
            if set(availability) - {"start", "end", "max_study_hours"}:
                raise ValueError("Unknown availability field")
            start = time.fromisoformat(availability.get("start", "09:00"))
            end = time.fromisoformat(availability.get("end", "20:00"))
            return cls(
                timezone=data["timezone"],
                stress=data["stress"],
                exams=exams,
                day_start=start,
                day_end=end,
                max_study_hours=availability.get("max_study_hours", 5),
                preferences=Preferences(**data.get("preferences", {})),
            )
        except (KeyError, TypeError, AttributeError) as exc:
            raise ValueError(f"Invalid profile structure: {exc}") from exc


def load_profile(path: Path) -> Profile:
    return Profile.from_dict(json.loads(path.read_text(encoding="utf-8")))


@dataclass(frozen=True)
class Action:
    id: str
    label: str
    hours: int
    learning_gain: float


# Declaration order is also the tie-break: prefer the lower time commitment.
ACTIONS = (
    Action("rest", "Rest day", 0, 0.0),
    Action("light", "Light review · 1 hour", 1, 0.20),
    Action("intense", "Intensive study · 5 hours", 5, 0.65),
)
