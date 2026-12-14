# Final verification and test evidence

Verified on December 13, 2026 using a clean source snapshot at commit `f2c7415`. The test environment was macOS with Python 3.14.7, installed from the repository's `pyproject.toml`.

## Completed features and demonstrations

| Project requirement | How to demonstrate it | What to look for |
| --- | --- | --- |
| Collect exam date, stress and per-concept difficulty and mastery | Open **Planner** using `make web`. Add an exam and three concepts, then preview a plan. | The results show three candidate actions. The app uses the selected time zone for exam times. |
| Model a three-concept exam with a compact Bayesian network | Open **Model & utility** and read [the model specification](model.md). Run `study-planner export-cpts --output out/cpts` with the virtual environment active. | Ten chance nodes, handcrafted CPTs for each action, and an exact joint inference query for exam success and post-action stress. |
| Compare expected utility for all three actions | Open **Steady student** in Student scenarios. | Light review wins at 73.569 despite intensive study giving a higher pass probability. Results retain all three scores. |
| Schedule around commitments and save to a calendar | Run `make demo` or preview and apply a browser plan. Open **Practice calendar** after applying. | The scripted five-hour and one-hour sessions start after the existing lecture. A browser session appears with its saved start and end times. |
| Adapt to concept difficulty | Compare **Easy concepts · unknown mastery** and **Hard concepts · unknown mastery**. | At four days remaining and low stress, changing difficulty alone switches from light review to intensive study. |
| Replan from updated evidence | Open **Replanning after a check-in** or inspect the generated before and after JSON. | Higher mastery and stress switch the decision from intensive study to rest. The owned future session is removed. |
| Use Google Calendar API for live scheduling | Follow the [README OAuth instructions](../README.md#connect-google-calendar-from-the-command-line). Mock cases run as part of the default test suite. | Read, create, update, and delete operations are covered against simulated Google responses. Live sign-in requires your own OAuth setup. |

## Automated test cases and data

The linked files contain all cases, parameter sets, assertions, and inline test data. Run `.venv/bin/python -m pytest --collect-only -q` from the repository root to list every case by name.

| Suite | Pass criteria | Test data |
| --- | --- | --- |
| [Bayesian model](../tests/test_model.py) | CPT columns contain valid probabilities and sum to one. Exact posteriors agree with independent enumeration for partial mastery evidence. Independently recomputed utility agrees with the query result. Scenario choices and sensitivity checks match expected behavior. | Inline mastery, difficulty, stress, horizon, and preference cases. Model parameters are in [model.py](../study_planner/model.py). |
| [Planning and scheduling](../tests/test_planner.py) | Study fits the correct availability, deadline, budget, and time zone. The first legal slot matches an exhaustive search over 100 seeded layouts. Reruns update or deduplicate owned sessions. Calendar conflicts and stale plans are rejected, and rest preserves unrelated events. | [Shared fixtures](../tests/conftest.py), inline appointments and DST cases, and generated layouts with random seed 329. |
| [Calendar adapters](../tests/test_calendar_api.py) | Local events persist and round-trip. Date and all-day handling and ICS export are correct. Google pagination, recurring events, OAuth, retries, the insert/update/delete lifecycle, and errors meet the mocked request assertions. | Shared fixtures, temporary JSON, and inline mocked Google responses and OAuth credentials. |
| [CLI and inputs](../tests/test_cli_and_inputs.py) | Invalid profiles are rejected. Preview leaves the calendar untouched. Apply writes an event. Demo scenarios choose the expected actions. CPT exports, HTML escaping, and the packaged command work as asserted. | [Example student profile](../examples/student.json), inline invalid variants, synthetic demo fixtures, and temporary directories. |
| [Web and OAuth](../tests/test_web.py) | Form timestamps are interpreted in the chosen zone. Clock ambiguities are rejected. Practice calendar is empty before apply, shows the saved date and time after apply, and reflects rest replan deletion. Scenario output and OAuth state, PKCE, token handling, and replay prevention meet assertions. | Example profile, inline timestamp cases, temporary practice calendar, synthetic scenarios, and mocked OAuth responses. |

[Demo profile definitions and lecture fixture](../study_planner/demo.py) contain the synthetic scenario inputs used in the report. [Example busy calendar](../examples/busy-calendar.json) is an optional input for CLI practice. The test and demo data contain no real student records.

## Reproduction and actual results

```sh
make install
make check
make test
make demo
```

- `make check` passed lint and formatting.
- `make test` passed all **90 cases**. Python statement coverage was **84%** (861 of 1,025 statements). Coverage reports execution. The assertions establish the pass criteria above.
- `make demo` produced **intensive → light → rest → light → intensive → rest** in scenario order. Inspect `out/demo/report.html`, `out/demo/scenarios.json`, and the generated CPT CSVs in `out/demo/cpts/`.
- A successful replan is recorded in `out/demo/replanning/after/plan.json`. Compare the earlier `before/plan.json` to see the original event and the evidence change. The browser scenario tests exercise the same decision with a practice calendar.
- JavaScript syntax and installed-dependency checks passed. OAuth and event writes against a live Google account were outside this run.

## Reproduce the report's time-cost sensitivity check

Only the hourly study cost changes in this check. The steady profile, exam horizon, post-stress costs, and success reward are held fixed.

```sh
.venv/bin/python - <<'PYTHON'
from dataclasses import replace

from study_planner.demo import demo_profiles
from study_planner.model import evaluate_actions

profile = next(p for key, _, _, p in demo_profiles() if key == "steady")
for cost in (0, 3, 8):
    prefs = replace(profile.preferences, hourly_cost=cost)
    scores = evaluate_actions(profile.exams[0], profile.stress, 10, prefs)
    print(cost, [(row["action"], round(row["expected_utility"], 3)) for row in scores])
PYTHON
```

With all actions feasible, the highest-scoring action is intensive at 0, review at 3, and rest at 8. Utility weights represent the student's preferences, so the underlying outcome probabilities stay fixed.

## Known limitations and bug status

The submitted tests have no known failures. The scheduler plans only the current day, requires exactly three concepts per exam, and considers commitments on one selected calendar. Multiple exams are handled by deadline order under a shared time budget. Google event edits are separate API operations, so a partial failure or concurrent edit can leave a partially applied plan. The application reports completed changes if a sync fails. Live Google sign-in and writes require OAuth setup and remain unverified against a live account.

The model uses handcrafted probabilities. Evaluation used synthetic inputs, so there was no training run, held-out dataset, or measured prediction accuracy. The [final report](../output/pdf/Bayesian_Study_Planner_Final_Report.pdf) discusses the observed results, sensitivity to time cost, and a proposed evaluation with real outcomes.
