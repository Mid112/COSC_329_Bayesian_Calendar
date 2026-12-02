"""Command line entry point. Calendar writes require an explicit --apply flag."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from .calendar_api import CalendarError, GoogleCalendar, LocalCalendar
from .demo import run_demo
from .domain import load_profile, parse_datetime
from .model import export_cpts
from .planner import apply_plan, create_plan
from .report import write_plan_artifacts


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description="Bayesian study decisions and calendar scheduling")
    sub = result.add_subparsers(dest="command", required=True)
    demo = sub.add_parser("demo", help="Run reproducible student scenarios entirely offline")
    demo.add_argument("--output", type=Path, default=Path("out/demo"))
    plan = sub.add_parser("plan", help="Choose today's best feasible actions for upcoming exams")
    plan.add_argument("profile", type=Path)
    plan.add_argument("--calendar", choices=("local", "google"), default="local")
    plan.add_argument("--calendar-file", type=Path, default=Path("out/calendar.json"))
    plan.add_argument("--credentials", type=Path, default=Path("credentials.json"))
    plan.add_argument("--token", type=Path, default=Path("token.json"))
    plan.add_argument("--calendar-id", default="primary")
    plan.add_argument(
        "--now", help="ISO timestamp with offset for reproducible local runs or previews"
    )
    plan.add_argument("--output", type=Path, default=Path("out/plan"))
    plan.add_argument(
        "--apply", action="store_true", help="Write the selected plan to the calendar"
    )
    cpts = sub.add_parser("export-cpts", help="Export every handcrafted CPT cell for all actions")
    cpts.add_argument("--output", type=Path, default=Path("out/cpts"))
    web = sub.add_parser("web", help="Open the study planner in your browser")
    web.add_argument("--port", type=int, default=8765)
    web.add_argument("--data", type=Path, default=Path("out/web"))
    web.add_argument("--no-open", action="store_true", help="Print the app URL without opening it")
    return result


def print_plan(plan: dict) -> None:
    print(f"Study plan · {plan['plan_day']} · {plan['timezone']}")
    print("Calendar synced" if plan["applied"] else "Preview only · calendar not changed")
    for item in plan["items"]:
        print(f"\n{item['exam_title']}: {item['action'].upper()}")
        for row in item["evaluations"]:
            print(
                f"  {row['action']:8} P(pass)={row['pass_probability']:6.1%} "
                f"P(high stress)={row['high_stress_probability']:6.1%} "
                f"EU={row['expected_utility']:8.3f} "
                f"{'feasible' if row['feasible'] else row['infeasible_reason']}"
            )
        print(f"  {item['reason']}")
        if event := item["event"]:
            print(f"  {event['start']['dateTime']} → {event['end']['dateTime']}")


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        if args.command == "web":
            from .web import serve

            serve(args.port, args.data, open_browser=not args.no_open)
        elif args.command == "demo":
            scenarios = run_demo(args.output)
            for scenario in scenarios:
                print(f"{scenario['name']}: {scenario['plan']['items'][0]['action'].upper()}")
            print(f"\nOpen {args.output / 'report.html'} to review the full demonstration.")
        elif args.command == "export-cpts":
            export_cpts(args.output)
            print(f"CPTs exported to {args.output}")
        else:
            profile = load_profile(args.profile)
            if args.calendar == "google" and args.apply and args.now:
                raise ValueError(
                    "--now is for local simulations or Google previews; omit it for live writes"
                )
            calendar = (
                GoogleCalendar.connect(args.credentials, args.token, args.calendar_id)
                if args.calendar == "google"
                else LocalCalendar(args.calendar_file)
            )
            now = parse_datetime(args.now) if args.now else datetime.now(UTC)
            plan = create_plan(profile, calendar, now)
            if args.apply:
                plan = apply_plan(plan, calendar, now if args.now else None)
            write_plan_artifacts(plan, args.output)
            print_plan(plan)
            print(f"\nReview: {args.output / 'report.html'}")
        return 0
    except (ValueError, KeyError, TypeError, OSError, CalendarError, json.JSONDecodeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
