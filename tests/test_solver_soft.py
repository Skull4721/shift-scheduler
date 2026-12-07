"""Soft goals: fairness, preferences, overtime, stability, determinism."""

from datetime import timedelta

from shift_scheduler.domain import Assignment, EmploymentType, Rules, Weights
from shift_scheduler.solver import SolveStatus, schedule_metrics, solve

from .conftest import FAST, MONDAY, day, emp, need, problem


def test_weekend_fairness_spread_is_bounded():
    staff = [emp(i) for i in range(1, 5)]
    p = problem(staff, [need("DAY", days={5, 6}), need("NIGHT", days={5, 6}), need("DAY", days={0, 1, 2, 3, 4})])
    r = solve(p, FAST)
    assert r.status == SolveStatus.OPTIMAL
    counts = [s.weekend_shifts for s in r.employee_stats]
    assert max(counts) - min(counts) <= 1
    assert r.metrics["weekend_spread"] <= 1


def test_overnight_fairness_spread_is_bounded():
    staff = [emp(i) for i in range(1, 4)]
    p = problem(staff, [need("NIGHT"), need("DAY")])
    r = solve(p, FAST)
    counts = [s.overnight_shifts for s in r.employee_stats]
    assert max(counts) - min(counts) <= 1


def test_fairness_ignores_per_diem_staff():
    staff = [emp(1), emp(2), emp(3, kind=EmploymentType.PER_DIEM)]
    p = problem(staff, [need("NIGHT", days={5, 6})])
    r = solve(p, FAST)
    full_time = [s.weekend_shifts for s in r.employee_stats if s.employee_id in (1, 2)]
    assert full_time == [1, 1]


def test_preferred_shifts_are_honored():
    p = problem([emp(1, prefs={"NIGHT"}), emp(2, prefs={"DAY"})], [need("DAY", days={0}), need("NIGHT", days={0})])
    r = solve(p, FAST)
    assert {(a.employee_id, a.shift_code) for a in r.assignments} == {(1, "NIGHT"), (2, "DAY")}
    assert r.metrics["unpreferred_shifts"] == 0


def test_overtime_is_spread_out():
    # 6 day shifts (48 h), overtime after 16 h: the only zero-overtime answer
    # is two shifts each.
    p = problem([emp(1), emp(2), emp(3)], [need("DAY", days={0, 1, 2, 3, 4, 5})],
                rules=Rules(overtime_after_hours=16))
    r = solve(p, FAST)
    assert r.metrics["overtime_hours"] == 0
    assert [s.hours for s in r.employee_stats] == [16, 16, 16]


def test_min_hours_shortfall_is_avoided():
    p = problem([emp(1, min_hours=24), emp(2)], [need("DAY", days={0, 1, 2})],
                rules=Rules(weights=Weights(weekend_fairness=0, overnight_fairness=0)))
    r = solve(p, FAST)
    assert next(s for s in r.employee_stats if s.employee_id == 1).hours == 24


def test_stability_repeats_last_weeks_pattern():
    last_week = tuple(
        Assignment(e, MONDAY - timedelta(days=7) + timedelta(days=d), "DAY", "tech")
        for d, e in [(0, 2), (1, 1), (2, 2), (3, 1)]
    )
    p = problem([emp(1), emp(2)], [need("DAY", days={0, 1, 2, 3})], history=last_week,
                rules=Rules(min_rest_hours=0, weights=Weights(stability=50)))
    r = solve(p, FAST)
    assert [(a.day.weekday(), a.employee_id) for a in r.assignments] == [(0, 2), (1, 1), (2, 2), (3, 1)]
    assert r.metrics["changes_from_last_week"] == 0


def test_same_seed_gives_same_schedule():
    staff = [emp(i) for i in range(1, 6)]
    p = problem(staff, [need("DAY", count=2), need("NIGHT")])
    a = solve(p, FAST)
    b = solve(p, FAST)
    assert a.assignments == b.assignments
    assert a.objective == b.objective


def test_metrics_without_history():
    p = problem([emp(1)], [need("DAY", days={0})])
    m = schedule_metrics(p, (Assignment(1, day(0), "DAY", "tech"),))
    assert m["total_hours"] == 8 and m["changes_from_last_week"] == 0
