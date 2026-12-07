"""Infeasibility explanations: pre-check messages and minimal conflicts."""

from shift_scheduler.domain import Pin, TimeOff
from shift_scheduler.solver import SolverOptions, SolveStatus, find_conflicts, solve

from .conftest import FAST, day, emp, need, problem


def test_precheck_message_names_people_and_reasons():
    staff = [emp(1), emp(2)]
    p = problem(staff, [need("NIGHT", count=2, days={5})], time_off=(TimeOff(2, day(5), day(6)),))
    r = solve(p, FAST)
    msg = r.explanation.conflicts[0].summary
    assert msg == (
        "Saturday overnight needs 2 vet techs but only 1 is available "
        "(Person2 has approved time off Jan 10-11)"
    )
    assert r.explanation.conflicts[0].source == "precheck"


def test_minimal_conflict_ignores_unrelated_requirements():
    # Person1 is the only DVM. Pinned to Monday evening, which leaves only
    # 8 h before Tuesday's day shift. Plenty of techs for unrelated coverage.
    staff = [emp(1, ("dvm",))] + [emp(i) for i in range(2, 6)]
    cov = [need("DAY", "dvm", days={1}), need("DAY", "tech"), need("NIGHT", "tech")]
    p = problem(staff, cov, pins=(Pin(1, day(0), "EVE", "dvm"),))
    r = solve(p, FAST)
    assert r.status == SolveStatus.INFEASIBLE
    assert len(r.explanation.conflicts) == 1
    conflict = r.explanation.conflicts[0]
    assert conflict.source == "solver"
    assert sorted(i.kind for i in conflict.issues) == ["coverage", "pin", "rest"]
    coverage = next(i for i in conflict.issues if i.kind == "coverage")
    assert coverage.message == "Tuesday day needs 1 DVM"
    assert coverage.details[0] == "Free and qualified: Person1 Test"
    assert "Changing any one of them" in conflict.summary
    # The draft keeps the pin and shows the gap.
    assert any(c.short for c in r.coverage)


def test_multiple_independent_conflicts_are_all_reported():
    staff = [emp(1, ("dvm",), max_hours=16), emp(2, ("reception",), max_hours=8)]
    cov = [need("DAY", "dvm", days={0, 2, 4}), need("DAY", "reception", days={1, 3})]
    r = solve(problem(staff, cov), FAST)
    assert r.status == SolveStatus.INFEASIBLE
    assert len(r.explanation.conflicts) == 2
    by_emp = {i.employee_id for c in r.explanation.conflicts for i in c.issues if i.kind == "max_hours"}
    assert by_emp == {1, 2}
    assert "2 independent conflicts" in r.explanation.summary


def test_precheck_and_solver_conflicts_combine():
    staff = [emp(1), emp(2, ("dvm",), max_hours=8)]
    cov = [need("DAY", "tech", count=2, days={0}), need("DAY", "dvm", days={3, 4})]
    r = solve(problem(staff, cov), FAST)
    sources = [c.source for c in r.explanation.conflicts]
    assert sources == ["precheck", "solver"]


def test_hour_cap_conflict_lists_both_shifts_and_the_cap():
    staff = [emp(1, max_hours=8)]
    r = solve(problem(staff, [need("DAY", days={0, 2})]), FAST)
    conflicts = r.explanation.conflicts
    assert len(conflicts) == 1
    assert [i.message for i in conflicts[0].issues] == [
        "Monday day needs 1 vet tech",
        "Wednesday day needs 1 vet tech",
        "Person1 Test can work at most 8 h/week",
    ]


def test_conflict_budget_marks_explanation_incomplete():
    staff = [emp(1, max_hours=8), emp(2, ("dvm",), max_hours=8)]
    cov = [need("DAY", "tech", days={0, 2}), need("DAY", "dvm", days={0, 2})]
    opts = SolverOptions(time_limit_seconds=5, num_workers=1, max_conflicts=1)
    r = solve(problem(staff, cov), opts)
    assert len(r.explanation.conflicts) == 1
    assert not r.explanation.complete
    assert "There may be more" in r.explanation.summary


def test_find_conflicts_on_feasible_problem_is_empty():
    conflicts, complete = find_conflicts(problem([emp(1)], [need("DAY", days={0})]), FAST)
    assert conflicts == [] and complete


def test_timeout_without_solution_is_reported():
    staff = [emp(i) for i in range(1, 15)]
    p = problem(staff, [need("DAY", count=4), need("EVE", count=4), need("NIGHT", count=3)])
    r = solve(p, SolverOptions(time_limit_seconds=0.001, num_workers=1))
    assert r.status in (SolveStatus.UNKNOWN, SolveStatus.FEASIBLE, SolveStatus.OPTIMAL)
    if r.status == SolveStatus.UNKNOWN:
        assert "No schedule was found" in r.explanation.summary
        assert r.assignments == ()


def test_large_role_capacity_conflict_gets_a_readable_summary():
    staff = [emp(1, ("dvm",), max_hours=16), emp(2, ("dvm",), max_hours=16)]
    r = solve(problem(staff, [need("DAY", "dvm", days={0, 2, 4, 6}), need("NIGHT", "dvm", days={1})]), FAST)
    summary = r.explanation.conflicts[0].summary
    assert summary.startswith("DVMs can't cover all 5 of these shifts (40 h). Person1, Person2 can work at most 32 h")
