# Shift Scheduler

[![CI](https://github.com/Skull4721/shift-scheduler/actions/workflows/ci.yml/badge.svg)](https://github.com/Skull4721/shift-scheduler/actions/workflows/ci.yml)

Builds a fair weekly staff schedule for a small 24/7 operation, such as a veterinary emergency hospital or a dispatch office, that follows every labor and staffing rule. When no valid schedule exists, it explains which requirements conflict and why, in plain English.

![Weekly grid](docs/weekly-grid.png)

## The problem

In many small 24/7 teams, a manager builds next week's schedule in a spreadsheet. The rules sit in that manager's head: who can work overnights, who has class on Tuesdays, who was approved for the weekend off, and that nobody should close at 23:00 and open again at 07:00. Under time pressure, rules get broken by accident. Some weeks a valid schedule doesn't exist at all, for example after three people were approved for the same weekend. The spreadsheet can't show that. The manager just runs out of options at 11 pm on a Sunday.

This app turns those rules into a constraint model. Google OR-Tools CP-SAT then either finds the best schedule or proves that none exists and names the conflicting requirements.

## Features

- **Data model:** employees with roles (DVM, vet tech, receptionist, cross-trained staff), min and max weekly hours, employment type (full-time, part-time, per diem) and preferred shifts. Also recurring unavailability, time-off requests (pending, approved or denied), shift templates that can cross midnight, coverage per shift and role per weekday, and pinned assignments.
- **Hard rules** (never broken):
  - coverage met
  - role qualification
  - recurring unavailability
  - approved time off
  - max hours per week
  - one shift per day
  - minimum rest between shifts (10 h by default, works across midnight and across the week boundary)
  - max consecutive days, counting last week's streak
  - pinned shifts kept
- **Soft goals** (weighted, configurable per solve):
  - even spread of weekends and overnights within each role (per-diem staff are left out of this)
  - preferred shifts honored
  - as little overtime as possible
  - min-hours targets met
  - pending time-off requests avoided
  - as few changes as possible from last week's published schedule
  - no overstaffing
- **"Why is this impossible?":** two layers:
  1. A fast pre-check compares supply with demand per shift and per day. It names every person who can't work and the reason: *"Saturday overnight needs 2 vet techs but only 1 is available (Jordan has approved time off Dec 18-20; Riley has approved time off Dec 19; ...)"*.
  2. CP-SAT with assumption literals finds conflicts that only appear when rules interact. It shrinks each conflict to a **minimal** set, so changing any single item resolves it. Example: *"Friday overnight needs 2 vet techs / Taylor is pinned to Saturday day / Taylor needs 10 h rest between shifts"*. It then switches that conflict off and keeps looking, so it reports several independent conflicts.
- **Best-effort draft:** an infeasible week still gets a schedule with coverage and pins as soft goals, and the gaps are marked in red. A manager can see how close the week is.
- **Async solve jobs:** `POST /api/solve` returns a job id right away. Job status is stored in the database.
- **Publishing:** before a schedule is published, every rule is checked again against current data. A schedule goes stale, for example, when someone's time off is approved after it was built. Publishing supersedes the week's previous published version.
- **Exports:** CSV for the whole week (with protection against spreadsheet formula injection) and one iCalendar (.ics) file per employee. Shift times are converted to UTC from the clinic's time zone, so daylight-saving changes are handled.
- **React UI:** a weekly grid with employees as rows and days as columns, colored by shift. It shows time off, hours, weekend and overnight counts per person, click-to-pin cells, coverage indicators per shift (met, short or over) and the explanation panel.

![Infeasible week explained](docs/infeasible-explanation.png)

![Click a cell to pin a shift](docs/pin-menu.png)

## Architecture

```mermaid
flowchart LR
  UI[React + Vite UI<br/>weekly grid, coverage, explanation] -->|/api JSON| API[FastAPI routes<br/>api.py]
  API --> REPO[repository.py<br/>rows to domain objects]
  REPO --> DB[(PostgreSQL / SQLite<br/>SQLAlchemy 2)]
  API -->|POST /solve| JOBS[JobRunner<br/>thread pool, job row in DB]
  JOBS --> SOLVE

  subgraph Pure logic - no I/O
    DOMAIN[domain.py<br/>dataclasses] --> TL[timeline.py<br/>absolute-minute intervals]
    TL --> PRE[precheck.py<br/>supply vs demand]
    TL --> SOLVE[solver.py<br/>CP-SAT strict / explain / relaxed]
    PRE --> SOLVE
    TL --> VAL[validate.py<br/>independent rule checker]
    EXP[exports.py<br/>CSV + ICS]
  end

  API --> VAL
  API --> EXP
```

The scheduling logic in `shift_scheduler/` (domain, timeline, precheck, solver, validate, exports) never touches the database or the network. Tests build small scenarios by hand and check them directly. The API layer only loads data, calls these functions and stores the results.

```
shift_scheduler/
  domain.py      immutable types: Employee, ShiftTemplate, CoverageRequirement, Pin, Rules, Problem
  timeline.py    time math on one axis (minutes from Monday 00:00); availability + reasons
  precheck.py    necessary-condition checks with human-readable reasons
  solver.py      CP-SAT model in three modes + minimal-conflict search + metrics
  validate.py    re-checks every hard rule without the solver
  exports.py     CSV and RFC 5545 iCalendar
  demo.py        the 14-person demo clinic (used by seed and tests)
  models.py, db.py, repository.py, schemas.py, api.py, jobs.py, main.py, seed.py
frontend/src/
  lib/schedule.ts       pure grid/coverage helpers (unit tested with vitest)
  components/           WeekGrid, CoveragePanel, ExplanationPanel
```

## Run it locally

You need Python 3.12+ and Node 22+. SQLite is the default, so no database server is required.

**Mac / Linux**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m shift_scheduler.seed                 # 14 staff, next Monday + the week after
uvicorn shift_scheduler.main:app --port 8123   # API + docs at http://localhost:8123/docs
```

In a second terminal:

```bash
cd frontend
npm ci
npm run dev                                    # UI at http://localhost:8133
```

**Windows (PowerShell)**

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m shift_scheduler.seed
uvicorn shift_scheduler.main:app --port 8123
# second terminal
cd frontend; npm ci; npm run dev
```

**Single-port option:** run `npm run build` in `frontend/`, then start uvicorn from the repo root. The API serves the built UI at http://localhost:8123.

**Try the demo (under 5 minutes):**
1. Open the UI. It starts on next Monday's week (week 1).
2. Press **Build schedule**, then **Publish**.
3. Press **›** to go to week 2 and press **Build schedule**. The "Why is this week impossible?" panel explains the over-approved weekend and a pin that collides with the rest rule.
4. Click any cell to pin a shift, then rebuild.

The rest of the data (employees, time off, coverage) is edited through the API. The interactive docs are at `/docs`. The app has no login. It is meant for local demo use only.

**PostgreSQL:** set `SCHEDULER_DATABASE_URL=postgresql://user:pass@localhost:5432/shift_scheduler` (see `.env.example`). Tables are created on startup.

## Testing

```bash
pip install -r requirements-dev.txt
ruff check .
pytest --cov                     # SQLite by default
TEST_DATABASE_URL=postgresql://... pytest   # same tests against PostgreSQL
cd frontend && npm test          # vitest
```

What the tests cover:
- **Each hard rule** has a scenario where breaking it would be the easy answer. The test checks that the solver respects it, or reports the week as infeasible with the right rule named. This includes rest across midnight (overnight, then an evening shift 8 h later), rest and streaks that carry over from last week, and recurring unavailability that catches a Sunday overnight running into Monday.
- **Soft goals:** bounds on the weekend and overnight spread, per-diem staff left out of fairness, preferences, overtime spreading, stability against last week, and identical output for the same seed.
- **Explanations:** exact pre-check wording, minimal conflicts that ignore unrelated requirements, several independent conflicts, pre-check and solver conflicts together, and the incomplete flag when the search budget runs out.
- **Validator:** detects each kind of violation.
- **API:** the full flow (solve, publish, supersede, CSV, ICS), refusing to publish infeasible or stale schedules, validation errors, pins replaced per day, and a failed job recorded with its error.
- **ICS:** parsed back with the `icalendar` library. Checks required properties, UTC times across the March DST change, escaping and line folding.
- **Frontend:** vitest tests for date math, grid building, coverage grouping and status rules.

Measured locally: 62 Python tests passing with 99% line coverage (SQLite and PostgreSQL 16), and 7 vitest tests passing. CI enforces at least 90% coverage.

## Tech stack

| Area | Tools |
|---|---|
| Backend | Python 3.12+, FastAPI, Uvicorn, Pydantic |
| Solver | Google OR-Tools CP-SAT |
| Database | SQLAlchemy 2 with PostgreSQL |
| Frontend | React, TypeScript, Vite |
| Exports | iCalendar (.ics) and CSV |
| Quality | pytest, Vitest, Ruff |
| CI | GitHub Actions |

## Project layout

```text
shift_scheduler/  FastAPI API, CP-SAT solver model, exports and database code
frontend/         React + TypeScript web app (Vite)
docs/             Screenshots
tests/            pytest suite (solver constraints, API, exports)
```

## What CI checks

Every push and pull request runs [GitHub Actions](.github/workflows/ci.yml):

- **Python lint + tests (PostgreSQL)**: Ruff lint; Tests with coverage gate; Demo seed loads into PostgreSQL
- **Frontend test + build**: npm ci; npm test; npm run build

## Design decisions and trade-offs

- **One time axis.** Every shift is an interval in minutes from Monday 00:00 of the scheduled week. Last week's shifts have negative times. Rest across midnight and across the week boundary then needs no special cases.
- **Time-off semantics.** Approved time off blocks every shift that *overlaps* those calendar days. A Friday overnight that ends Saturday 07:00 is blocked by Saturday time off. This is the safer reading for staff. The explanation names the overlap reason, so it isn't a surprise.
- **Facts vs requirements.** Qualifications, availability, approved time off and one-shift-per-day are facts about people, so they are always hard. Coverage, pins, hour caps, rest and streak limits are requirements a manager could change, so those get assumption literals in explain mode. A conflict therefore lists only things the manager can act on.
- **Pre-check first.** Supply-vs-demand checks are necessary conditions, so they never raise a false alarm. They are instant and name individual people. CP-SAT then explains only what the pre-check couldn't.
- **Deletion-based minimization** of the conflict sets. It needs one extra solve per item, which is acceptable at this size. In return, every listed item matters.
- **Fairness as max minus min** per primary role, within one week. It is easy to explain to staff. The downside is that it doesn't remember who got last month's weekends (see ideas).
- **Time limit and seed.** The default limit is 10 s with 2 workers. On the demo clinic (14 people, 3 shift types, 7 days), a full-coverage schedule was found with a 2 s limit, and runs with 5, 10 and 20 s limits all returned the same objective value. Optimality was not proven within 20 s, so the UI shows "Good (time limit reached)". With more than one worker and a time limit, results can differ between runs. The solver unit tests use one worker and a fixed seed, so they are repeatable.
- **Threads for jobs.** CP-SAT releases the GIL while it searches, and one solve at a time fits a single clinic. A larger deployment would move solves to a queue such as RQ or Celery.

## Limitations

- No authentication or roles. Anyone who can reach the API can change data. Run it locally or behind an authenticating proxy.
- Tables are created with `create_all()`. There are no Alembic migrations yet.
- Hours are counted in local clock time. A night shift that spans a DST change counts its scheduled length (for example 12 h), not the 11 or 13 h actually worked. The .ics times are correct.
- Fairness, overtime and min hours are per week. There is no balancing across several weeks yet.
- In the UI you can manage pins and run, publish and export schedules. Employees, time off and coverage are edited through the API (Swagger UI at `/docs`), not through screens.
- The conflict search has a time and count budget. If it runs out, the explanation says so ("There may be more").

## Ideas for later

- Fairness over several weeks, using a rolling history of weekends and overnights.
- Screens for time-off requests, plus email or SMS to staff when a schedule is published.
- Shift-swap requests checked against the same validator.
- A "what if" mode: "if I deny this request, does the week become feasible?" This can reuse the explain mode.
- Alembic migrations, authentication with manager and staff roles, and a job queue for multi-tenant use.

## License

MIT. See [LICENSE](LICENSE).
