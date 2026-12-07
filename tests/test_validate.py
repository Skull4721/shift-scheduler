from shift_scheduler.domain import Assignment, Pin, Rules, TimeOff
from shift_scheduler.validate import validate

from .conftest import day, emp, need, problem


def kinds(p, assignments, **kw):
    return sorted(v.kind for v in validate(p, assignments, **kw))


def test_clean_schedule_has_no_violations():
    p = problem([emp(1)], [need("DAY", days={0})])
    assert validate(p, [Assignment(1, day(0), "DAY", "tech")]) == []


def test_each_rule_is_detected():
    p = problem([emp(1, max_hours=16), emp(2, ("reception",))], [need("DAY", days={0})],
                time_off=(TimeOff(1, day(3), day(3)),), pins=(Pin(2, day(6), "DAY"),),
                rules=Rules(max_consecutive_days=2))
    assert kinds(p, [Assignment(2, day(0), "DAY", "tech")]) == ["coverage", "pin", "qualification"]
    assert "availability" in kinds(p, [Assignment(1, day(3), "DAY", "tech")], check_coverage=False)
    two_a_day = [Assignment(1, day(1), "DAY", "tech"), Assignment(1, day(1), "NIGHT", "tech")]
    assert "one_per_day" in kinds(p, two_a_day, check_coverage=False)
    too_long = [Assignment(1, day(i), "DAY", "tech") for i in range(3)]
    found = kinds(p, too_long, check_coverage=False)
    assert "max_hours" in found and "max_consecutive" in found
    clopen = [Assignment(1, day(0), "EVE", "tech"), Assignment(1, day(1), "DAY", "tech")]
    assert "rest" in kinds(p, clopen, check_coverage=False)
    assert kinds(p, [Assignment(99, day(0), "DAY", "tech")], check_coverage=False) == ["pin", "unknown"]


def test_history_counts_for_rest_and_streaks():
    hist = (Assignment(1, day(-1), "NIGHT", "tech"), Assignment(1, day(-2), "DAY", "tech"))
    p = problem([emp(1)], [], history=hist, rules=Rules(max_consecutive_days=2))
    assert kinds(p, [Assignment(1, day(0), "DAY", "tech")]) == ["max_consecutive", "rest"]
