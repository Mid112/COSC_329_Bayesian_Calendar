# Bayesian Study Planner

A complete Python implementation of the one-person study planning assignment. It uses a **10-variable Bayesian network**, pgmpy's **exact variable elimination**, an explicit **expected utility function**, and a **Google Calendar API adapter**. An offline calendar API makes the complete demonstration runnable without a Google account.

The system decides what to schedule **today**, using upcoming exam dates, difficulty and mastery of three concepts, current stress, personal utility weights, existing calendar events and a daily time budget. Generate a new plan after updating mastery or stress to adapt future sessions.

## Final submission

- **Code** [GitHub repository](https://github.com/Mid112/COSC_329_Bayesian_Calendar)
- **Report** [Final submission PDF](output/pdf/Bayesian_Study_Planner_Final_Report.pdf)
- **Model** [Network graph, CPTs, inference query, and utility](docs/model.md)
- **Verification** [Feature evidence, all test cases and data, and pass criteria](docs/review.md)

On a fresh checkout, run these commands with Python 3.11 or later:

```sh
git clone https://github.com/Mid112/COSC_329_Bayesian_Calendar.git
cd COSC_329_Bayesian_Calendar
make install
make demo
```

Open `out/demo/report.html` for the six deterministic cases. Run `make web` to explore the same decisions under **Student scenarios**, or enter your own exam under **Planner**. Both paths work with the practice calendar and require no Google credentials. Run `make test` for the automated suite and `make check` for lint and formatting.

## Project and bug status

The one-person scope is complete. The browser accepts exam evidence, the ten-variable model compares three actions by expected utility, and the scheduler applies feasible sessions or rest to the selected calendar. The practice calendar displays saved sessions. The scenarios demonstrate intensive study, light review, rest, a controlled change in difficulty, and replanning after updated evidence.

**Submission verification (December 13, 2026)** covered a fresh snapshot of commit `f2c7415` using Python 3.14.7. All **90 automated cases passed**. Python statement coverage was **84%** (861 of 1,025 statements), and the demo and code checks passed. This coverage measures which Python statements ran during tests. Model behavior was evaluated against exact calculations and synthetic scenarios. No student data was collected, so there is no measured prediction accuracy.

**Known limitations** include daily planning, exactly three concepts per exam, and checking availability on one calendar. A failed Google sync can leave partial changes because updates are separate API operations. Google OAuth and calendar requests were tested with mocks. A live account still requires setup and authorization. The practice calendar and demo are available immediately. See [testing and known issues](docs/review.md).

## Open the app

On macOS, double-click **Start Study Planner.command** in the project folder. It starts the app and opens your browser. From a terminal in the project folder, use:

```sh
make web
```

Open http://127.0.0.1:8765/ if the browser does not open automatically. Keep the terminal open while using the app. On a fresh checkout, the launcher can install the package into its virtual environment. Terminal users can run `make install` before `make web`.

1. In **Planner**, enter your time zone, current stress, and study availability. Add each exam's name and three concepts. Pick the **Exam date** and enter the **Exam time** in their own fields. Set each concept's difficulty and current mastery. Use **Unknown** when you have no assessment.
2. Generate a plan and review the pass probability, stress probability, utility, and scheduled time. Choose **Apply to practice calendar** to save locally, then open **Practice calendar** to see the saved session.
3. For live scheduling, open **Google Calendar** in the top bar. On first use, add your Google Desktop OAuth JSON file using the form and sign in. Select **Google Calendar** as the target, generate a fresh plan, and choose **Apply to Google Calendar**. The app checks availability on your primary calendar.
4. After a check-in, edit mastery or stress and generate the plan again. Applying a revised plan updates previously scheduled future sessions. A rest decision clears future study blocks created by this planner for that exam and day.

**Student scenarios** runs five controlled profiles and shows a before-and-after replanning example. The easy and hard profiles hold mastery unknown and keep all other evidence fixed. **Model & utility** explains the network, inference, and scores. Complete parameter tables are in [the model specification](docs/model.md).

The app runs locally on this computer. Your browser keeps the form draft and the app stores the practice calendar and Google connection in `out/web/`. The practice calendar and scenarios are available immediately. Live Google scheduling takes a [one-time Desktop OAuth setup](https://developers.google.com/workspace/calendar/api/quickstart/python#set_up_your_environment) and authorization in your browser.

## Run the demonstration

Python 3.11+ is required. The project was verified with Python 3.14.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install '.[dev]'
study-planner demo
```

After installation, you can also run the demo directly with the project interpreter:

```sh
.venv/bin/python -m study_planner demo
open out/demo/report.html
```

This form uses the project's Python directly and does not require activation.
If you activate the environment, use `source .venv/bin/activate` and then run
`study-planner demo`. Run each command on its own line without a trailing backslash.

For source development, run `python -m study_planner` from the project root to
use your current source files. The installed `study-planner` command uses a
packaged copy; reinstall with `python -m pip install '.[dev]'` after source changes.

The demo fixes the planning date to **November 30, 2026, at 08:00 in America/Vancouver**. It includes an existing lecture, so study must start after that lecture. It creates independent student calendars and then demonstrates an evidence update on the same calendar. Running `demo` again resets only its generated demo fixtures.

| Scenario | Rest EU | Light EU | Intensive EU | Selected action |
| --- | ---: | ---: | ---: | --- |
| Struggling: low mastery, hard concepts, low stress, 4 days | −0.523 | −0.706 | **13.013** | 5-hour intensive block |
| Steady: medium mastery, easy concepts, low stress, 10 days | 70.171 | **73.569** | 62.867 | 1-hour light review |
| Advanced: high mastery, easy concepts, high stress, 4 days | **75.026** | 63.860 | 43.079 | Rest |
| Easy concepts, unknown mastery, low stress, 4 days | 64.282 | **68.132** | 60.804 | Light review |
| Hard concepts, unknown mastery, low stress, 4 days | 18.466 | 23.564 | **33.119** | Intensive study |

The last two rows change **only concept difficulty**. Unobserved mastery is marginalized using the difficulty-conditioned CPT; it is not imputed to a single guessed value. The separate replanning scenario updates observed mastery from low to high and stress from low to high, selects rest, and deletes the previously created future intensive block.

Each scenario produces:

- `report.html`: readable action comparison and calendar times.
- `plan.json`: evidence, all six joint outcome probabilities per action, utilities and feasibility reasons.
- `calendar.json`: persisted offline calendar events after applying the plan.
- `study-plan.ics`: an importable snapshot of the selected study events.

`out/demo/report.html` combines the scenarios. `out/demo/cpts/*.csv` contains every CPT entry for all three action models. The `.ics` file is a snapshot; use the API adapter for ongoing updates and removals.

## Plan your own day

Edit [examples/student.json](examples/student.json). Use an offset-aware `exam_at`, a valid IANA timezone, exactly three uniquely named concepts per exam, and `low`, `medium` or `high` mastery. Set mastery to `null` or omit it when unknown. Difficulty is `easy` or `hard`.

```sh
# Reproducible preview: does not write to the calendar.
study-planner plan examples/student.json \
  --now 2026-11-30T08:00:00-07:00

# Persist to the offline calendar; repeated runs update the existing session.
study-planner plan examples/student.json \
  --now 2026-11-30T08:00:00-07:00 --apply

# Review output in out/plan/report.html.
# For today's actual date, omit --now and use your actual upcoming exam dates.
```

To include existing events in an offline run, copy `examples/busy-calendar.json` to a writable location and pass its path using `--calendar-file`. Do not use `--apply` directly on the example fixture if you want to preserve the example unchanged.

The three actions are:

| Action | Calendar behavior |
| --- | --- |
| `intense` | Schedule an uninterrupted 5-hour busy study block today. |
| `light` | Schedule an uninterrupted 1-hour busy review session today. |
| `rest` | Schedule no study; remove this exam's future planner-created sessions today. |

The utility weights in the profile personalize the tradeoff. With defaults:

```text
U(success, post_stress, action)
  = 100 × I(success = pass)
    − 12 × I(post_stress = medium)
    − 40 × I(post_stress = high)
    − 3 × action_hours

EU(action | evidence) = Σsuccess Σstress P(success, stress | evidence; action) × U(...)
```

The selected action maximizes expected utility over **feasible** actions, with ties preferring fewer hours. The report retains scores for infeasible actions. An intensive action requires a continuous five-hour slot; it is not split into shorter blocks.

## Connect Google Calendar from the command line

1. In a Google Cloud project, enable **Google Calendar API**.
2. Configure the OAuth consent screen and, if the app is in testing, add your Google account as a test user.
3. Create an OAuth client of type **Desktop app**. Download the client JSON as `credentials.json` in the project root.
4. Update the exam dates and timezone in your profile.
5. Run a preview and complete Google's browser authorization flow:

```sh
study-planner plan examples/student.json --calendar google
```

6. Apply the plan when ready:

```sh
study-planner plan examples/student.json --calendar google --apply
```

Use `--calendar-id <id>` to choose a calendar; the default is `primary`. **Existing commitments must be on that selected calendar** for conflict checking. A separate study calendar will not automatically include busy events from your other calendars. The application requests the `calendar.events` scope and stores the refresh token in `token.json` with owner-only file permissions. Credentials and tokens are ignored by Git. A preview may authorize and store an OAuth token, but it never writes calendar events.

The real adapter uses paginated `events.list` with recurring events expanded, `events.insert`, `events.patch`, and `events.delete`. It honors exclusive all-day end dates, calendar timezone metadata, transparent events, existing busy intervals and time before the exam. Rest never removes manually created events, classes or exams. Events are tracked by private ownership metadata rather than their titles. Sequential reruns reuse an existing event instead of creating duplicates. Started/completed sessions are preserved.

The API request contracts and complete insert → update → rest/delete flow are tested with mocked Google services. **A live Google account has not been exercised in this workspace because no OAuth credentials were supplied.** The local adapter and calendar file exports are exercised end to end.

See Google's [Python quickstart](https://developers.google.com/workspace/calendar/api/quickstart/python), [event listing reference](https://developers.google.com/workspace/calendar/api/v3/reference/events/list), and [event insertion reference](https://developers.google.com/workspace/calendar/api/v3/reference/events/insert) for the corresponding API setup and contracts.

## Dynamic scheduling and limits

After a quiz or study session, update the relevant mastery observations and current stress in the profile, then run the same `plan ... --apply` command. The planner queries the BN again, recomputes every action's expected utility, and reconciles today's future events. On the next day it uses the new days-remaining category. This is a daily, receding-horizon decision process; it does not silently assume that attending a session improved mastery.

Multiple exams are handled earliest deadline first under a shared daily hour budget. Each exam receives its highest-utility feasible action. This is a documented greedy allocation across exams; it does not claim to maximize a joint, multi-exam or multi-day utility. Current stress is the supplied observation for each decision, so cross-course fatigue is represented only by the shared time budget. For a single exam, rest clears the planner's study commitments for that day. With multiple exams, rest applies to the particular exam.

The handcrafted probabilities are teaching assumptions, not empirically validated predictions. There is no automatic quiz ingestion or background daemon. Calendar sync checks for changes before writing and rejects plans older than five minutes, but Google does not offer a transaction spanning multiple event writes; a concurrent edit or API failure can leave partial changes, which are reported. Rerun a fresh plan after resolving an API error. The local JSON calendar is intended for one process at a time.

Timezone rules come from the system's IANA database, with the `tzdata` package as fallback. Keep the system rules current. These examples use Vancouver's UTC−7 offset applicable in November 2026; B.C.'s [permanent Pacific time announcement](https://news.gov.bc.ca/releases/2026AG0013-000209) explains the 2026 change. DST transition tests use America/Los_Angeles, which still has seasonal transitions.

## Verify and inspect

```sh
make test
make check
study-planner export-cpts --output out/cpts
```

[docs/model.md](docs/model.md) documents the graph, all parameters, generated CPTs, inference query and expected utility calculation. [docs/review.md](docs/review.md) maps the implementation to the assignment and records the verification scope.

| Original project feature | Implementation and evidence |
| --- | --- |
| Enter exam dates, difficulty, mastery, stress, and availability | [Browser interface](study_planner/web_assets/index.html), [form logic](study_planner/web_assets/app.js), [web routes](study_planner/web.py), [input models](study_planner/domain.py), and [example profile](examples/student.json) |
| Build and query a compact Bayesian network | [Probability tables and inference](study_planner/model.py), with the graph and all parameters in the [model specification](docs/model.md) |
| Compare three actions and select a feasible slot | [Expected utility](study_planner/model.py) and [planner and reconciling logic](study_planner/planner.py). The scheduler honors availability, exam starts, study budgets, and existing commitments. |
| Apply plans and replan using a calendar API | [Local and Google adapters](study_planner/calendar_api.py), [browser OAuth](study_planner/web_google.py), and the [Practice calendar view](study_planner/web_assets/index.html) |
| Demonstrate differences between students and evidence | [Reproducible profiles and demo](study_planner/demo.py), [browser scenarios](study_planner/web.py), and [HTML, JSON, and calendar exports](study_planner/report.py) |
| Run and verify the program | [CLI entry point](study_planner/cli.py), [Makefile](Makefile), [package setup](pyproject.toml), and [complete test and data index](docs/review.md#automated-test-cases-and-data) |

## Troubleshooting the installed command

If `study-planner` raises `ModuleNotFoundError: No module named 'study_planner'`,
run this from the project root as an immediate way to launch the demo:

```sh
.venv/bin/python -m study_planner demo
```

The terminal command depends on the project being installed into that same
environment. To repair the installation, use a normal package install:

```sh
.venv/bin/python -m pip install '.[dev]'
```

On macOS, a confirmed cause is a hidden filesystem flag on an editable
installation's `.pth` file. Python skips hidden `.pth` files, so the command can
exist while its link to the source package is not loaded. This workspace restored
the hidden flag between runs, so clearing it was not sufficient. The normal
installation above puts the package directly in the virtual environment and
avoids that dependency. The test suite checks that the installed command also
works outside the project directory.
