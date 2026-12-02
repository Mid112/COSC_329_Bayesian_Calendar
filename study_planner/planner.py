"""Receding-horizon daily planning, feasibility and safe calendar reconciliation."""

from __future__ import annotations

import math
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from .calendar_api import OWNER, CalendarAPI, CalendarError, event_bounds, owned_for
from .domain import Exam, Profile, parse_datetime
from .model import MASTERY_LEVEL, evaluate_actions


def local_boundary(day, clock, zone) -> datetime:
    value = datetime.combine(day, clock, zone)
    # Reject spring-forward wall times that never occur instead of silently shifting them.
    if value.astimezone(UTC).astimezone(zone).replace(tzinfo=None) != value.replace(tzinfo=None):
        raise ValueError(f"Availability time does not exist on this DST date: {value}")
    return value.astimezone(UTC)


def ceil_quarter(value: datetime) -> datetime:
    return datetime.fromtimestamp(math.ceil(value.timestamp() / 900) * 900, UTC)


def find_slot(
    start: datetime,
    end: datetime,
    hours: int,
    busy: list[tuple[datetime, datetime]],
) -> tuple[datetime, datetime] | None:
    cursor = ceil_quarter(start.astimezone(UTC))
    end = end.astimezone(UTC)
    duration = timedelta(hours=hours)
    for begins, ends in sorted(busy):
        begins, ends = begins.astimezone(UTC), ends.astimezone(UTC)
        if ends <= cursor:
            continue
        if cursor + duration <= min(begins, end):
            return cursor, cursor + duration
        if begins < cursor + duration:
            cursor = ceil_quarter(ends)
        if cursor + duration > end:
            return None
    return (cursor, cursor + duration) if cursor + duration <= end else None


def study_event(exam: Exam, selected: dict, slot: tuple, profile: Profile, day: str) -> dict:
    # Unknown mastery uses the same difficulty-conditioned prior as the BN.
    prior_mean = {
        "easy": 0.15 * 0.2 + 0.35 * 0.55 + 0.5 * 0.9,
        "hard": 0.45 * 0.2 + 0.4 * 0.55 + 0.15 * 0.9,
    }
    priorities = sorted(
        exam.concepts,
        key=lambda c: (
            MASTERY_LEVEL[c.mastery] if c.mastery else prior_mean[c.difficulty],
            c.difficulty != "hard",
        ),
    )
    concepts = ", ".join(c.name for c in priorities)
    description = (
        f"Exam: {exam.title} at {exam.at.isoformat()}\n"
        f"Focus order (weakest first): {concepts}\n"
        f"Model P(pass): {selected['pass_probability']:.1%}\n"
        f"Model P(high stress): {selected['high_stress_probability']:.1%}\n"
        f"Expected utility: {selected['expected_utility']:.3f}\n"
        "Illustrative model estimates; update mastery and stress after the session."
    )
    label = "Intensive study" if selected["action"] == "intense" else "Light review"
    return {
        "summary": f"{label} — {exam.title}",
        "description": description,
        "start": {
            "dateTime": slot[0].astimezone(profile.zone).isoformat(),
            "timeZone": profile.timezone,
        },
        "end": {
            "dateTime": slot[1].astimezone(profile.zone).isoformat(),
            "timeZone": profile.timezone,
        },
        "transparency": "opaque",
        "extendedProperties": {
            "private": {
                "planner": OWNER,
                "examId": exam.id,
                "planDay": day,
                "action": selected["action"],
            }
        },
    }


def create_plan(profile: Profile, calendar: CalendarAPI, now: datetime) -> dict:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Planning time must include a UTC offset")
    local_now = now.astimezone(profile.zone)
    now = now.astimezone(UTC)
    day = local_now.date()
    day_key = day.isoformat()
    midnight = local_boundary(day, datetime.min.time(), profile.zone)
    tomorrow = local_boundary(day + timedelta(days=1), datetime.min.time(), profile.zone)
    existing = calendar.list_events(midnight, tomorrow, profile.timezone)
    # Validate all bounds before making any recommendation or mutation.
    bounds = {e["id"]: event_bounds(e, profile.timezone) for e in existing}
    ids = {exam.id for exam in profile.exams}
    replaceable = [
        e
        for e in existing
        if bounds[e["id"]][0] > now and any(owned_for(e, exam_id, day_key) for exam_id in ids)
    ]
    replaceable_ids = {e["id"] for e in replaceable}
    busy = [
        bounds[e["id"]]
        for e in existing
        if e["id"] not in replaceable_ids and e.get("transparency") != "transparent"
    ]
    # Count started/completed planner sessions against the common daily time budget.
    used_hours = sum(
        (bounds[e["id"]][1] - bounds[e["id"]][0]).total_seconds() / 3600
        for e in existing
        if e.get("extendedProperties", {}).get("private", {}).get("planner") == OWNER
        and e["id"] not in replaceable_ids
    )
    remaining_hours = max(0.0, profile.max_study_hours - used_hours)
    window_start = max(now, local_boundary(day, profile.day_start, profile.zone))
    window_end = local_boundary(day, profile.day_end, profile.zone)
    items = []
    for exam in sorted(profile.exams, key=lambda e: (e.at.astimezone(UTC), e.id)):
        old = [e for e in replaceable if owned_for(e, exam.id, day_key)]
        item = {
            "exam_id": exam.id,
            "exam_title": exam.title,
            "exam_at": exam.at.isoformat(),
            "replace_event_ids": [e["id"] for e in old],
            "replace_event_versions": {
                e["id"]: {key: e.get(key) for key in ("start", "end", "etag")} for e in old
            },
            "event": None,
        }
        if exam.at.astimezone(UTC) <= now:
            item.update(
                action="expired", evaluations=[], reason="Exam has already started or passed."
            )
            items.append(item)
            continue
        started = [
            e for e in existing if owned_for(e, exam.id, day_key) and bounds[e["id"]][0] <= now
        ]
        if started:
            item.update(
                action="already_started",
                evaluations=[],
                reason="Today's study session has started or finished; it is preserved.",
            )
            items.append(item)
            continue
        days_remaining = (exam.at.astimezone(profile.zone).date() - day).days
        evaluations = evaluate_actions(exam, profile.stress, days_remaining, profile.preferences)
        slots = {}
        for evaluation in evaluations:
            hours = evaluation["hours"]
            slot = (
                find_slot(window_start, min(window_end, exam.at.astimezone(UTC)), hours, busy)
                if hours
                else None
            )
            feasible = hours == 0 or (hours <= remaining_hours and slot is not None)
            evaluation["feasible"] = feasible
            evaluation["infeasible_reason"] = (
                None
                if feasible
                else "Daily study budget exceeded"
                if hours > remaining_hours
                else "No uninterrupted slot before the exam within today's availability"
            )
            slots[evaluation["action"]] = slot
        selected = max(
            (e for e in evaluations if e["feasible"]), key=lambda e: e["expected_utility"]
        )
        unconstrained = max(evaluations, key=lambda e: e["expected_utility"])
        item.update(
            action=selected["action"],
            evaluations=evaluations,
            days_remaining=days_remaining,
            selected_expected_utility=selected["expected_utility"],
            unconstrained_action=unconstrained["action"],
        )
        if selected["hours"]:
            slot = slots[selected["action"]]
            item["event"] = study_event(exam, selected, slot, profile, day_key)
            busy.append(slot)
            remaining_hours -= selected["hours"]
            item["reason"] = (
                "Highest expected utility among feasible actions: "
                f"{selected['expected_utility']:.3f}."
            )
        else:
            item["reason"] = (
                "Rest has the highest feasible expected utility; remove only this exam's "
                "future planner sessions today."
            )
        if selected["action"] != unconstrained["action"]:
            item["reason"] += (
                f" Calendar constraints rule out the preferred {unconstrained['action']} action."
            )
        items.append(item)
    return {
        "generated_at": local_now.isoformat(),
        "plan_day": day_key,
        "timezone": profile.timezone,
        "stress": profile.stress,
        "preferences": asdict(profile.preferences),
        "max_study_hours": profile.max_study_hours,
        "remaining_study_hours": remaining_hours,
        "items": items,
        "applied": False,
    }


def apply_plan(plan: dict, calendar: CalendarAPI, now: datetime | None = None) -> dict:
    """Reconcile a fresh preview. Upsert before deleting duplicate/stale owned events.

    Reads are repeated immediately before writing to catch calendar changes since
    preview. This is optimistic conflict detection, not a cross-service transaction.
    """
    if plan.get("applied"):
        raise ValueError(
            "This plan has already been applied; generate a fresh plan before replanning"
        )
    generated_at = parse_datetime(plan["generated_at"]).astimezone(UTC)
    now = (now or datetime.now(UTC)).astimezone(UTC)
    if not 0 <= (now - generated_at).total_seconds() <= 300:
        raise CalendarError("Plan is stale (older than five minutes); generate a fresh plan")
    zone = ZoneInfo(plan["timezone"])
    day = datetime.fromisoformat(plan["plan_day"]).date()
    current = calendar.list_events(
        local_boundary(day, datetime.min.time(), zone),
        local_boundary(day + timedelta(days=1), datetime.min.time(), zone),
        plan["timezone"],
    )
    by_id = {e["id"]: e for e in current}
    managed_ids = {event_id for item in plan["items"] for event_id in item["replace_event_ids"]}
    # Recheck ownership: stale ids cannot authorize deleting unrelated events.
    for item in plan["items"]:
        for event_id in item["replace_event_ids"]:
            if event_id not in by_id:
                raise CalendarError("Calendar changed after preview; generate a fresh plan")
            event = by_id[event_id]
            if not owned_for(event, item["exam_id"], plan["plan_day"]):
                raise CalendarError("Refusing to change an event that is not owned by this plan")
            version = {key: event.get(key) for key in ("start", "end", "etag")}
            if version != item["replace_event_versions"][event_id]:
                raise CalendarError("Calendar changed after preview; generate a fresh plan")
            if event_bounds(event, plan["timezone"])[0] <= now:
                raise CalendarError("Refusing to change a session that has already started")
    proposed = []
    for item in plan["items"]:
        if not item["event"]:
            continue
        start, end = event_bounds(item["event"], plan["timezone"])
        if start < now:
            raise CalendarError("Planned session start has passed; generate a fresh plan")
        for event in current:
            if event["id"] in managed_ids or event.get("transparency") == "transparent":
                continue
            begins, ends = event_bounds(event, plan["timezone"])
            if start < ends and end > begins:
                raise CalendarError(
                    "Calendar changed after preview; proposed study session now conflicts"
                )
        if any(start < ends and end > begins for begins, ends in proposed):
            raise CalendarError("Proposed study sessions overlap")
        proposed.append((start, end))
    changes = []
    try:
        # Delete sessions no longer needed before placing sessions that may reuse their slots.
        for item in plan["items"]:
            if item["event"] is None:
                for event_id in item["replace_event_ids"]:
                    calendar.delete_event(event_id)
                    changes.append({"operation": "delete", "event_id": event_id})
        for item in plan["items"]:
            if item["event"] is None:
                continue
            old_ids = item["replace_event_ids"]
            saved = calendar.save_event(item["event"], old_ids[0] if old_ids else None)
            item["event"] = saved
            changes.append(
                {"operation": "update" if old_ids else "create", "event_id": saved["id"]}
            )
            for event_id in old_ids[1:]:
                calendar.delete_event(event_id)
                changes.append({"operation": "delete", "event_id": event_id})
    except CalendarError as exc:
        raise CalendarError(
            f"Calendar sync stopped after {len(changes)} change(s): {changes}. {exc}"
        ) from exc
    plan["applied"] = True
    plan["calendar_changes"] = changes
    return plan
