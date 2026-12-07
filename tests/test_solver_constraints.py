"""Each hard rule gets a scenario where breaking it would be the easy way out."""

from shift_scheduler.domain import Assignment, Pin, Rules, TimeOff, TimeOffStatus, Unavailability
from shift_scheduler.solver import SolveStatus, solve
from shift_scheduler.validate import validate

from .conftest import FAST, day, emp, need, problem


def kinds(result):
    return {i.kind for c in result.explanation.conflicts for i in c.issues}


def solved(p):
    r = solve(p, FAST)
    assert r.status in (SolveStatus.OPTIMAL, SolveStatus.FEASIBLE), r.explanation
    assert validate(p, r.assignments) == []
    return r


def test_coverage_is_met_exactly_when_possible():
    p = problem([emp(1), emp(2), emp(3)], [need("DAY", count=2, days={0})])
    r = solved(p)
    assert len(r.assignments) == 2  # overstaffing is penalised
    assert all(c.short == 0 for c in r.coverage)


def test_coverage_shortfall_is_infeasible():
    r = solve(problem([emp(1)], [need("DAY", count=2, days={0})]), FAST)
    assert r.status == SolveStatus.INFEASIBLE
    assert "needs 2 vet techs but only 1 is available" in r.explanation.conflicts[0].summary


def test_role_qualification():
    p = problem([emp(1, ("reception",)), emp(2, ("tech",))], [need("DAY", days={0})])
    r = solved(p)
    assert [a.employee_id for a in r.assignments] == [2]
    r = solve(problem([emp(1, ("reception",))], [need("DAY", "dvm", days={0})]), FAST)
    assert r.status == SolveStatus.INFEASIBLE
    assert "nobody on staff is qualified as a DVM" in r.explanation.conflicts[0].summary


def test_cross_trained_person_fills_one_role_at_a_time():
    p = problem([emp(1, ("tech", "reception")), emp(2, ("tech",))],
                [need("DAY", "tech", days={0}), need("DAY", "reception", days={0})])
    r = solved(p)
    assert {(a.employee_id, a.role) for a in r.assignments} == {(1, "reception"), (2, "tech")}


def test_recurring_unavailability():
    p = problem([emp(1), emp(2)], [need("DAY", days={1})],
                unavailability=(Unavailability(1, 1, 8 * 60, 17 * 60, "class"),))
    assert [a.employee_id for a in solved(p).assignments] == [2]


def test_approved_time_off_is_hard_pending_is_soft():
    p = problem([emp(1), emp(2)], [need("DAY", days={0})],
                time_off=(TimeOff(1, day(0), day(0), TimeOffStatus.PENDING),))
    assert [a.employee_id for a in solved(p).assignments] == [2]
    # Pending only: still schedulable if nobody else can do it.
    p = problem([emp(1)], [need("DAY", days={0})], time_off=(TimeOff(1, day(0), day(0), TimeOffStatus.PENDING),))
    assert [a.employee_id for a in solved(p).assignments] == [1]
    p = problem([emp(1)], [need("DAY", days={0})], time_off=(TimeOff(1, day(0), day(0), TimeOffStatus.APPROVED),))
    r = solve(p, FAST)
    assert r.status == SolveStatus.INFEASIBLE
    assert "Person1 has approved time off Jan 5" in r.explanation.conflicts[0].summary


def test_max_hours_per_week():
    p = problem([emp(1, max_hours=24), emp(2, max_hours=24)], [need("DAY", days={0, 1, 2, 3, 4})])
    r = solved(p)
    assert max(s.hours for s in r.employee_stats) <= 24
    r = solve(problem([emp(1, max_hours=24)], [need("DAY", days={0, 2, 4, 6})]), FAST)
    assert r.status == SolveStatus.INFEASIBLE
    assert "max_hours" in kinds(r)


def test_one_shift_per_day():
    r = solve(problem([emp(1)], [need("DAY", days={0}), need("NIGHT", days={0})]), FAST)
    assert r.status == SolveStatus.INFEASIBLE
    assert r.explanation.conflicts[0].issues[0].kind == "day_coverage"


def test_minimum_rest_between_shifts():
    # Evening Mon (ends 23:00) then Day Tue (07:00) is only 8 h of rest.
    cov = [need("EVE", days={0}), need("DAY", days={1})]
    r = solve(problem([emp(1)], cov), FAST)
    assert r.status == SolveStatus.INFEASIBLE
    assert "rest" in kinds(r)
    solved(problem([emp(1)], cov, Rules(min_rest_hours=8)))
    two = solved(problem([emp(1), emp(2)], cov))
    assert len({a.employee_id for a in two.assignments}) == 2


def test_rest_across_midnight_overnight_then_evening():
    # Overnight Mon 23:00 -> Tue 07:00, Evening Tue 15:00: 8 h gap.
    r = solve(problem([emp(1)], [need("NIGHT", days={0}), need("EVE", days={1})]), FAST)
    assert r.status == SolveStatus.INFEASIBLE
    # Overnight then the next overnight is 16 h apart: fine.
    solved(problem([emp(1)], [need("NIGHT", days={0, 1})]))


def test_rest_across_week_boundary_uses_last_week():
    history = (Assignment(1, day(-1), "NIGHT", "tech"),)  # Sunday 23:00 -> Monday 07:00
    p = problem([emp(1), emp(2)], [need("DAY", days={0})], history=history)
    assert [a.employee_id for a in solved(p).assignments] == [2]
    r = solve(problem([emp(1)], [need("DAY", days={0})], history=history), FAST)
    assert r.status == SolveStatus.INFEASIBLE
    assert "needs rest after last week's Sunday overnight" in r.explanation.conflicts[0].summary


def test_max_consecutive_days():
    r = solve(problem([emp(1)], [need("DAY")]), FAST)
    assert r.status == SolveStatus.INFEASIBLE
    assert "max_consecutive" in kinds(r)
    r = solved(problem([emp(1), emp(2)], [need("DAY")]))
    for e in (1, 2):
        days_worked = {a.day.weekday() for a in r.assignments if a.employee_id == e}
        assert days_worked != set(range(7))


def test_consecutive_streak_carries_over_from_last_week():
    history = tuple(Assignment(1, day(-i), "DAY", "tech") for i in range(1, 5))  # Thu-Sun last week
    p = problem([emp(1), emp(2)], [need("DAY", days={0, 1})], history=history)
    r = solved(p)
    assert sum(1 for a in r.assignments if a.employee_id == 1) <= 1
    r = solve(problem([emp(1)], [need("DAY", days={0, 1})], history=history), FAST)
    assert r.status == SolveStatus.INFEASIBLE
    messages = [i.message for c in r.explanation.conflicts for i in c.issues]
    assert any("already worked the last 4 days of last week" in m for m in messages)


def test_pins_are_respected():
    p = problem([emp(1, prefs={"DAY"}), emp(2, prefs={"NIGHT"})], [need("DAY", days={0})],
                pins=(Pin(2, day(0), "DAY", "tech"),))
    r = solved(p)
    assert [a.employee_id for a in r.assignments] == [2]


def test_pin_without_role_and_outside_demand():
    p = problem([emp(1)], [need("DAY", days={0})], pins=(Pin(1, day(2), "EVE"),))
    r = solved(p)
    assert Assignment(1, day(2), "EVE", "tech") in r.assignments
    assert any(c.required == 0 and c.assigned == 1 for c in r.coverage)


def test_pin_on_time_off_is_reported():
    p = problem([emp(1), emp(2)], [need("DAY", days={0})], pins=(Pin(1, day(0), "DAY"),),
                time_off=(TimeOff(1, day(0), day(0)),))
    r = solve(p, FAST)
    assert r.status == SolveStatus.INFEASIBLE
    assert r.explanation.conflicts[0].issues[0].kind == "pin"
    # The draft still covers the shift with the other person.
    assert [a.employee_id for a in r.assignments] == [2]


def test_bad_pins_detected_by_precheck():
    p = problem([emp(1)], [], pins=(Pin(1, day(0), "DAY", "dvm"),))
    assert "isn't qualified" in solve(p, FAST).explanation.conflicts[0].summary
    p = problem([emp(1)], [], pins=(Pin(1, day(0), "EVE"), Pin(1, day(1), "DAY")))
    assert "only 8 h apart" in solve(p, FAST).explanation.conflicts[0].summary
    p = problem([emp(1)], [], pins=(Pin(1, day(0), "EVE"), Pin(1, day(0), "DAY")))
    assert "two shifts on Monday" in solve(p, FAST).explanation.conflicts[0].summary
