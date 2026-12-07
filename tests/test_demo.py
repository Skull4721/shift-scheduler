"""The shipped demo data behaves as the README says."""

from datetime import date

import pytest

from shift_scheduler.demo import demo_problem, demo_weeks
from shift_scheduler.solver import SolverOptions, SolveStatus, solve
from shift_scheduler.validate import validate

OPTS = SolverOptions(time_limit_seconds=4, num_workers=2, explain_time_limit_seconds=5)


def test_demo_week_one_is_schedulable():
    week1, _ = demo_weeks(date(2026, 12, 7))
    p = demo_problem(week1)
    r = solve(p, OPTS)
    assert r.is_schedule
    assert validate(p, r.assignments) == []
    assert len(p.employees) == 14


def test_demo_week_two_explains_the_weekend():
    _, week2 = demo_weeks(date(2026, 12, 7))
    r = solve(demo_problem(week2), OPTS)
    assert r.status == SolveStatus.INFEASIBLE
    first = r.explanation.conflicts[0]
    assert first.summary.startswith("Saturday overnight needs 2 vet techs but only 1 is available (Jordan has approved")
    solver_conflicts = [c for c in r.explanation.conflicts if c.source == "solver"]
    assert solver_conflicts, "expected at least one conflict found by the solver"
    kinds = {i.kind for i in solver_conflicts[0].issues}
    assert {"coverage", "pin", "rest"} <= kinds
    assert r.assignments, "a best-effort draft should still be produced"


def test_demo_weeks_require_monday():
    with pytest.raises(ValueError):
        demo_weeks(date(2026, 12, 8))
