"""Portable review artifacts: full numeric JSON, readable HTML, and an ICS preview."""

from __future__ import annotations

import hashlib
import html
import json
from pathlib import Path

from .calendar_api import atomic_write, export_ics
from .domain import parse_datetime


def write_plan_artifacts(plan: dict, directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    atomic_write(directory / "plan.json", json.dumps(plan, indent=2) + "\n")
    events = []
    for item in plan["items"]:
        if event := item["event"]:
            stable_id = hashlib.sha256(f"{item['exam_id']}:{plan['plan_day']}".encode()).hexdigest()
            events.append({**event, "id": event.get("id", stable_id)})
    export_ics(
        events, directory / "study-plan.ics", plan["timezone"], parse_datetime(plan["generated_at"])
    )
    write_html(
        [
            {
                "name": "Your study plan",
                "description": "Today's personalized decisions",
                "plan": plan,
            }
        ],
        directory / "report.html",
    )


def write_html(scenarios: list[dict], path: Path) -> None:
    sections = []
    for scenario in scenarios:
        plan = scenario["plan"]
        cards = []
        for item in plan["items"]:
            rows = []
            for evaluation in item["evaluations"]:
                selected = evaluation["action"] == item["action"]
                status = (
                    "Selected"
                    if selected
                    else "Available"
                    if evaluation["feasible"]
                    else "Cannot fit"
                )
                rows.append(
                    f'<tr class="{"selected" if selected else ""}">'
                    f"<td>{html.escape(evaluation['label'])}</td>"
                    f"<td>{evaluation['pass_probability']:.1%}</td>"
                    f"<td>{evaluation['high_stress_probability']:.1%}</td>"
                    f"<td><strong>{evaluation['expected_utility']:.3f}</strong></td>"
                    f"<td>{status}</td></tr>"
                )
            slot = "No study block scheduled"
            if event := item["event"]:
                start = parse_datetime(event["start"]["dateTime"])
                end = parse_datetime(event["end"]["dateTime"])
                slot = f"{start:%H:%M}–{end:%H:%M} · {html.escape(plan['timezone'])}"
            table = (
                '<div class="table-scroll"><table><thead><tr><th>Action</th><th>P(pass)</th>'
                "<th>P(high stress)</th><th>Expected utility</th><th>Decision</th></tr></thead>"
                f"<tbody>{''.join(rows)}</tbody></table></div>"
                if rows
                else ""
            )
            cards.append(
                f'<article><div class="eyebrow">{html.escape(item["exam_title"])}</div>'
                f"<h3>{html.escape(item['action'].replace('_', ' ').title())}</h3>"
                f'<p class="slot">{slot}</p><p>{html.escape(item["reason"])}</p>{table}</article>'
            )
        sections.append(
            f'<section><div class="section-head"><h2>{html.escape(scenario["name"])}</h2>'
            f'<span class="pill">Stress: {html.escape(plan["stress"])}</span></div>'
            f"<p>{html.escape(scenario['description'])}</p>{''.join(cards)}</section>"
        )
    template = Path(__file__).with_name("report_template.html").read_text(encoding="utf-8")
    atomic_write(path, template.replace("<!-- REPORT_CONTENT -->", "".join(sections)))
