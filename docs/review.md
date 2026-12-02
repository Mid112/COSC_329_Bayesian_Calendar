# Completion and review record

## Browser app release verification

The browser app adds editable exam dates, difficulty and mastery for three concepts per exam, current stress, availability, and utility preferences. It uses the same ten-variable model as the command-line interface. The preview compares all three scores and checks the calendar before proposing a slot. Applying a revised plan updates or removes the planner's future study blocks for that exam and day.

| Requirement | Browser verification |
| --- | --- |
| Enter exam dates and student evidence | Submitted exam name, date and time, difficulty and mastery through the form in a DOM test. Verified draft persistence and conversion in the selected time zone. |
| Compare actions by expected utility | Displayed all three outcome and utility rows with the selected action marked. Reused the tested exact joint query and documented CPTs. |
| Schedule and replan through a calendar API | Exercised preview, insertion around an existing lecture, and removal after new evidence through HTTP with a mocked Google service. The lecture was preserved. |
| Demonstrate different students and difficulties | Verified all six scenarios in the HTTP test. Navigated the difficulty-only pair in the DOM test and observed review for easy concepts and intensive study for hard concepts. |
| Run from the project folder without editing data files | Verified the launcher command, the installed CLI entry point, and the frontend assets in the installed package. |

The updated suite passed 90 tests. Lint, formatting, JavaScript syntax, shell syntax, and package dependency checks passed. The browser preview tool timed out, so visual layout remains unverified in a browser. Google sign-in and live calendar writes require a configured Google OAuth client and account consent. OAuth state, PKCE, token handling, and the calendar write flow were checked with test credentials and mocked responses.

## Original CLI verification

Verified November 30, 2026. The workspace originally contained no project files. This implementation includes a runnable CLI, Bayesian model, Google Calendar adapter, persistent offline calendar, demonstrations, reports, tests and setup documentation.

## Assignment coverage

| Requirement | Implemented evidence |
| --- | --- |
| Model difficulty of at least three concepts | D1, D2, D3 plus per-concept M1, M2, M3 in `model.py` |
| Keep the network around ten variables or fewer | Exactly 10 chance nodes; three decisions are external actions |
| Handcraft and explain variables and CPTs | `docs/model.md`, named parameter tables in code, full CPT CSV exports |
| Include stress and days until exam | Stress and Horizon influence PostStress; Horizon and PostStress influence ExamSuccess |
| Identify the inference task and queries | Exact joint query for ExamSuccess and PostStress, conditioned on observed student evidence |
| Use a built-in inference algorithm | pgmpy VariableElimination with MinFill; independently checked against enumeration |
| Three or more specific actions | Five-hour intensive block, one-hour review, or rest |
| Utility depending on the query variables | Pass reward minus post-stress costs and study time; configurable preferences |
| Compute expected utility of every action | All three six-cell joint posteriors and expected utilities appear in each plan JSON |
| Take the best action | Highest expected utility among calendar-feasible actions; shorter action wins a tie |
| Integrate a calendar API | Google Calendar OAuth, list/insert/patch/delete, plus a runnable local adapter |
| Demonstrate different scheduling behavior | Struggling → intense, steady → light, advanced under stress → rest |
| Demonstrate difficulty changes | Controlled easy/hard pair with unknown mastery changes light → intense |
| Dynamic planning from updated mastery | Same-calendar evidence update changes intense → rest and removes the old future block |

## Verification results

The final suite contains **83 passing tests** with **97% statement coverage** (660 of 680 statements). `model.py`, `demo.py` and `report.py` have 100% statement coverage; the calendar adapter and scheduler each have 97%. Coverage measures execution, not proof of correctness, so the following independent checks are included:

- Each CPT column is finite, nonnegative, at most one, and sums to one; every action model passes pgmpy's consistency check.
- Exact inference with partially unknown mastery agrees with an independent enumeration of all latent mastery states and outcome combinations.
- Expected utilities recomputed from outcome marginals agree with the joint-distribution sum.
- Controlled changes to difficulty, mastery, stress, days remaining and personal stress costs affect the decisions as documented.
- One hundred seeded busy-calendar layouts are compared against an independent exhaustive search for the first legal study slot.
- Calendar tests cover overlapping appointments, daily budgets, multiple exams, all-day events, transparent events, quarter-hour alignment, exam deadlines, UTC offsets, DST transitions and non-existent local times.
- Replanning tests confirm that sequential runs update a stable existing event, duplicate owned sessions are consolidated, started sessions are preserved, and rest cannot delete manual events or another exam's events.
- Stale plans, changed managed events and newly introduced conflicts abort before writes. A simulated API failure after a completed deletion reports that partial change.
- Mocked Google tests exercise pagination, recurring-event expansion, insert/update/delete request shapes, all-day calendar timezone metadata, uncertain insert recovery and API errors.
- Mocked OAuth tests cover the first desktop authorization flow, token refresh, insufficient scopes and owner-only persisted token permissions.
- CLI tests cover previews, application, invalid inputs, missing credentials, simulated-time restrictions for live writes, full demo generation, full CPT exports, HTML escaping and parseable ICS exports.

Also verified:

```text
python -m pytest -q --cov=study_planner --cov-report=term-missing
83 passed; total statement coverage 97%

ruff check .
All checks passed

ruff format --check .
17 files already formatted

python -m pip check
No broken requirements found

study-planner demo
INTENSE, LIGHT, REST, LIGHT, INTENSE, REST
```

The installed console command and `python -m study_planner` both ran successfully. Generated demo HTML was structurally parsed: six scenario sections, six comparison tables and 24 table rows. The generated ICS was parsed back using `icalendar`, including verification of the five-hour session duration.

A subsequent terminal launch exposed a macOS hidden flag on the editable
installation's `.pth` file, which made Python skip the link to the source package.
Clearing the flag did not persist between runs. The environment was repaired by
building and installing the package normally, and setup instructions were updated
to use that installation method. A regression test now launches the installed
console command outside the project directory with `PYTHONPATH` removed. The demo
and all 83 tests passed after the repair.

## Review findings and limits

The implementation was reviewed for probability normalization, evidence handling, expected-utility arithmetic, time comparisons, feasibility, ownership-based reconciliation, idempotency, partial failures and secret handling. Review improvements included preserving calendar timezone metadata for all-day events, rejecting stale plans and changed managed events, checking conflicts again before writes, and recording personal utility weights in plan output. Test fixtures were corrected to use Vancouver's current UTC−7 rules and a separate zone for DST-transition cases.

No known failing tests or lint findings remain. This does not establish that all possible bugs are absent.

**Live Google verification remains external setup:** no Google OAuth client credentials were present, so no actual account login or live calendar mutation was performed. The API adapter is implemented and its request contracts and lifecycle are tested with mocked services; the offline calendar is fully exercised. Follow the README's Google setup steps to complete a live account check.

**Visual screenshot review was unavailable:** the computer-use browser host was disconnected. The HTML content, escaping, output structure and generated data were checked programmatically, but its appearance was not visually inspected in a browser. Open `out/demo/report.html` to review it.

The model is intentionally handcrafted and limited to three concepts per exam. Its probabilities are illustrative. It makes daily decisions rather than a globally optimal multi-day policy, and multiple exams use deadline-ordered greedy allocation with one shared time budget. Only events from the selected calendar are checked. Google operations are not a multi-event transaction, and the local JSON adapter is intended for one process at a time. These limits are described in the README and model documentation.

## Suggested review path

1. Open `out/demo/report.html` and compare the chosen actions and expected utilities.
2. Read `docs/model.md` for the graph, CPTs, query and worked utility example.
3. Compare `out/demo/replanning/before/plan.json` with `out/demo/replanning/after/plan.json` to inspect the evidence update and deletion receipt.
4. Run `make test` and `make check`.
5. Add Google Desktop OAuth credentials and follow the README to preview and apply a plan to a calendar you control.
