import copy
import json
from pathlib import Path

import pytest
from icalendar import Calendar

from study_planner.cli import main
from study_planner.domain import Profile, load_profile

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "student.json"


@pytest.mark.parametrize(
    "edit",
    [
        lambda d: d.update(stress="extreme"),
        lambda d: d.update(timezone="Not/A_Timezone"),
        lambda d: d.update(exams=[]),
        lambda d: d["exams"][0].update(exam_at="2026-12-04T09:00:00"),
        lambda d: d["exams"][0]["concepts"].pop(),
        lambda d: d["exams"][0]["concepts"][0].update(mastery="perfect"),
        lambda d: d["exams"][0]["concepts"][0].update(difficulty="impossible"),
        lambda d: d["exams"].append(copy.deepcopy(d["exams"][0])),
        lambda d: d["availability"].update(start="21:00", end="09:00"),
        lambda d: d["availability"].update(max_study_hours=-1),
        lambda d: d["availability"].update(max_study_hours=float("nan")),
        lambda d: d["availability"].update(max_study_hours=True),
        lambda d: d["preferences"].update(high_stress_cost=1),
        lambda d: d.update(typo="not silently ignored"),
    ],
)
def test_invalid_profiles_rejected(edit):
    data = json.loads(EXAMPLE.read_text())
    edit(data)
    with pytest.raises((ValueError, KeyError)):
        Profile.from_dict(data)


def test_omitted_mastery_is_supported():
    data = json.loads(EXAMPLE.read_text())
    del data["exams"][0]["concepts"][0]["mastery"]
    assert Profile.from_dict(data).exams[0].concepts[0].mastery is None


def test_cli_preview_and_apply_end_to_end(tmp_path, capsys):
    output, calendar_file = tmp_path / "review", tmp_path / "calendar.json"
    argv = [
        "plan",
        str(EXAMPLE),
        "--now",
        "2026-11-30T08:00:00-07:00",
        "--output",
        str(output),
        "--calendar-file",
        str(calendar_file),
    ]
    assert main(argv) == 0
    assert not calendar_file.exists()
    assert "Preview only" in capsys.readouterr().out
    assert json.loads((output / "plan.json").read_text())["applied"] is False
    assert main([*argv, "--apply"]) == 0
    assert "Calendar synced" in capsys.readouterr().out
    assert len(json.loads(calendar_file.read_text())["events"]) == 1
    parsed = Calendar.from_ical((output / "study-plan.ics").read_bytes())
    assert len(parsed.walk("VEVENT")) == 1


def test_cli_missing_credentials_gives_actionable_error(tmp_path, capsys):
    assert (
        main(
            [
                "plan",
                str(EXAMPLE),
                "--calendar",
                "google",
                "--credentials",
                str(tmp_path / "missing.json"),
                "--token",
                str(tmp_path / "missing-token.json"),
            ]
        )
        == 1
    )
    assert "Missing Google OAuth client file" in capsys.readouterr().err


def test_google_live_write_rejects_simulated_time(capsys):
    assert (
        main(
            [
                "plan",
                str(EXAMPLE),
                "--calendar",
                "google",
                "--apply",
                "--now",
                "2026-11-30T08:00:00-07:00",
            ]
        )
        == 1
    )
    assert "omit it for live writes" in capsys.readouterr().err


def test_html_escapes_user_supplied_titles(tmp_path):
    from dataclasses import replace

    from study_planner.calendar_api import LocalCalendar
    from study_planner.demo import DEMO_NOW
    from study_planner.planner import create_plan
    from study_planner.report import write_plan_artifacts

    profile = load_profile(EXAMPLE)
    exam = replace(profile.exams[0], title='<script>alert("unsafe")</script>')
    plan = create_plan(
        replace(profile, exams=(exam,)), LocalCalendar(tmp_path / "cal.json"), DEMO_NOW
    )
    write_plan_artifacts(plan, tmp_path)
    report = (tmp_path / "report.html").read_text()
    assert "<script>" not in report
    assert "&lt;script&gt;" in report


def test_demo_generates_all_decisions_cpts_and_same_day_replanning(tmp_path):
    assert main(["demo", "--output", str(tmp_path)]) == 0
    scenarios = json.loads((tmp_path / "scenarios.json").read_text())
    assert [s["plan"]["items"][0]["action"] for s in scenarios] == [
        "intense",
        "light",
        "rest",
        "light",
        "intense",
        "rest",
    ]
    after = json.loads((tmp_path / "replanning" / "after" / "plan.json").read_text())
    assert after["calendar_changes"][0]["operation"] == "delete"
    assert json.loads((tmp_path / "replanning" / "calendar.json").read_text())["events"] == []
    assert {p.name for p in (tmp_path / "cpts").glob("*.csv")} == {
        "rest.csv",
        "light.csv",
        "intense.csv",
    }
    import csv

    with (tmp_path / "cpts" / "intense.csv").open(newline="") as stream:
        cells = list(csv.DictReader(stream))
    assert sum(c["variable"] == "ExamSuccess" for c in cells) == 3888
    assert "Intense" in (tmp_path / "report.html").read_text()


def test_export_command_writes_full_tables(tmp_path):
    assert main(["export-cpts", "--output", str(tmp_path)]) == 0
    assert (tmp_path / "rest.csv").stat().st_size > 1000


def test_installed_command_imports_package_outside_project(tmp_path):
    """Catch broken editable installations that an in-project import can hide."""
    import os
    import subprocess
    import sys

    command = Path(sys.executable).parent / (
        "study-planner.exe" if os.name == "nt" else "study-planner"
    )
    environment = dict(os.environ)
    environment.pop("PYTHONPATH", None)
    result = subprocess.run(
        [str(command), "--help"],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "Bayesian study decisions" in result.stdout
