from datetime import date

import pytest

from shift_scheduler.domain import Problem, ShiftTemplate, TimeOff, TimeOffStatus, Unavailability, role_label
from shift_scheduler.timeline import Availability, Interval, describe_time_off, rest_conflict, shift_interval

from .conftest import DAY, EVE, NIGHT, day, emp, need, problem


def test_overnight_interval_crosses_midnight():
    iv = shift_interval(NIGHT, 0)
    assert (iv.start, iv.end) == (23 * 60, 31 * 60)
    assert NIGHT.crosses_midnight and NIGHT.is_overnight
    assert not DAY.crosses_midnight


def test_rest_gap_across_midnight():
    # Monday overnight ends Tue 07:00; Tuesday evening starts 15:00 -> 8 h gap.
    a, b = shift_interval(NIGHT, 0), shift_interval(EVE, 1)
    assert rest_conflict(a, b, 10 * 60)
    assert not rest_conflict(a, b, 8 * 60)
    assert rest_conflict(b, a, 10 * 60)  # order does not matter


def test_overlapping_shifts_always_conflict():
    assert rest_conflict(Interval(0, 100), Interval(50, 150), 0)
    assert not rest_conflict(Interval(0, 100), Interval(100, 200), 0)


def test_template_validation():
    with pytest.raises(ValueError):
        ShiftTemplate("X", "x", 1440, 60)
    with pytest.raises(ValueError):
        ShiftTemplate("X", "x", 0, 17 * 60)


def test_problem_validation():
    with pytest.raises(ValueError, match="Monday"):
        Problem(date(2026, 1, 6), (), (DAY,), ())
    with pytest.raises(ValueError, match="unique"):
        Problem(date(2026, 1, 5), (), (DAY, DAY), ())
    with pytest.raises(ValueError, match="unique"):
        Problem(date(2026, 1, 5), (emp(1), emp(1)), (DAY,), ())


def test_recurring_block_catches_sunday_overnight_into_next_monday():
    p = problem([emp(1)], [need("NIGHT")], unavailability=(Unavailability(1, 0, 0, 9 * 60, "school run"),))
    a = Availability(p)
    assert a.blocked_reason(p.employees[0], 6, "NIGHT") == "is unavailable Mondays 00:00-09:00 (school run)"
    assert a.blocked_reason(p.employees[0], 5, "NIGHT") is None


def test_time_off_overlap_and_status():
    p = problem(
        [emp(1)],
        [need("DAY")],
        time_off=(
            TimeOff(1, day(2), day(2), TimeOffStatus.APPROVED),
            TimeOff(1, day(4), day(4), TimeOffStatus.PENDING),
            TimeOff(1, day(5), day(5), TimeOffStatus.DENIED),
        ),
    )
    a, e = Availability(p), p.employees[0]
    assert a.blocked_reason(e, 2, "DAY").startswith("has approved time off")
    assert a.blocked_reason(e, 1, "NIGHT")  # Tue overnight runs into Wednesday
    assert a.blocked_reason(e, 4, "DAY") is None
    assert a.pending_conflict(e, 4, "DAY")
    assert not a.pending_conflict(e, 5, "DAY")


def test_describe_time_off_ranges():
    assert describe_time_off(TimeOff(1, date(2026, 1, 5), date(2026, 1, 7))) == "has approved time off Jan 5-7"
    assert describe_time_off(TimeOff(1, date(2026, 1, 30), date(2026, 2, 2))) == "has approved time off Jan 30-Feb 2"
    assert "pending" in describe_time_off(TimeOff(1, date(2026, 1, 5), date(2026, 1, 5), TimeOffStatus.PENDING))


def test_role_labels():
    assert role_label("tech", 2) == "vet techs"
    assert role_label("forklift_driver") == "forklift driver"
    assert role_label("forklift_driver", 3) == "forklift drivers"
