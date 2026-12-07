"""Demo clinic: a 14-person 24/7 veterinary emergency hospital.

All names are fictional. The data is plain domain objects so the same
scenario powers the database seed, the README screenshots and the tests.

Week 1 is workable. Week 2 is the classic manager mistake: three vet techs
were approved for the same weekend off and one DVM is at a conference, so
the scheduler has to explain why no legal schedule exists.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from .domain import (
    CoverageRequirement,
    Employee,
    EmploymentType,
    Pin,
    Problem,
    Rules,
    ShiftTemplate,
    TimeOff,
    TimeOffStatus,
    Unavailability,
)

FT, PT, PD = EmploymentType.FULL_TIME, EmploymentType.PART_TIME, EmploymentType.PER_DIEM
ALL_DAYS = frozenset(range(7))
WEEKEND = frozenset({5, 6})

TEMPLATES = (
    ShiftTemplate("DAY", "Day", 7 * 60, 12 * 60),
    ShiftTemplate("MID", "Mid", 11 * 60, 12 * 60),
    ShiftTemplate("NIGHT", "Overnight", 19 * 60, 12 * 60),
)

TEMPLATE_COLORS = {"DAY": "#f2c14e", "MID": "#5fa8d3", "NIGHT": "#5b4b8a"}

EMPLOYEES = (
    Employee(1, "Avery Chen", ("dvm",), FT, 36, 48, frozenset({"DAY"})),
    Employee(2, "Marcus Reyes", ("dvm",), FT, 36, 48, frozenset({"NIGHT"})),
    Employee(3, "Priya Nair", ("dvm",), FT, 36, 48),
    Employee(4, "Sam Okafor", ("dvm",), PT, 12, 24),
    Employee(5, "Lena Brooks", ("dvm",), PD, 0, 36),
    Employee(6, "Jordan Kim", ("tech",), FT, 36, 48),
    Employee(7, "Riley Santos", ("tech",), FT, 36, 48, frozenset({"NIGHT"})),
    Employee(8, "Casey Nguyen", ("tech",), FT, 36, 48),
    Employee(9, "Morgan Patel", ("tech",), FT, 36, 48, frozenset({"DAY", "MID"})),
    Employee(10, "Taylor Brooks", ("tech",), FT, 36, 48),
    Employee(11, "Jamie Rivera", ("tech", "reception"), PT, 12, 24),
    Employee(12, "Drew Coleman", ("tech",), PD, 0, 24),
    Employee(13, "Pat Lee", ("reception",), FT, 36, 48, frozenset({"DAY"})),
    Employee(14, "Quinn Harper", ("reception",), FT, 36, 48),
)

COVERAGE = (
    CoverageRequirement("DAY", "dvm", 1, ALL_DAYS),
    CoverageRequirement("NIGHT", "dvm", 1, ALL_DAYS),
    CoverageRequirement("MID", "dvm", 1, WEEKEND),
    CoverageRequirement("DAY", "tech", 1, ALL_DAYS),
    CoverageRequirement("NIGHT", "tech", 1, ALL_DAYS),
    CoverageRequirement("NIGHT", "tech", 1, frozenset({4, 5})),  # Fri + Sat nights need 2
    CoverageRequirement("MID", "tech", 1, frozenset({3, 4, 5, 6})),
    CoverageRequirement("DAY", "reception", 1, ALL_DAYS),
)

UNAVAILABILITY = (
    Unavailability(9, 1, 8 * 60, 17 * 60, "class"),  # Morgan: Tuesdays 08:00-17:00
    Unavailability(8, 5, 0, 24 * 60, "second job"),  # Casey: Saturdays
    Unavailability(12, 5, 0, 24 * 60),  # Drew: Saturdays
    Unavailability(4, 0, 0, 24 * 60),  # Sam: Mondays
)


@dataclass(frozen=True)
class DemoWeek:
    week_start: date
    time_off: tuple[TimeOff, ...]
    pins: tuple[Pin, ...]


def demo_weeks(week1: date) -> tuple[DemoWeek, DemoWeek]:
    """Two consecutive demo weeks starting on the Monday ``week1``."""
    if week1.weekday() != 0:
        raise ValueError("week1 must be a Monday")
    w2 = week1 + timedelta(days=7)

    def d(base: date, offset: int) -> date:
        return base + timedelta(days=offset)

    a, p = TimeOffStatus.APPROVED, TimeOffStatus.PENDING
    week_one = DemoWeek(
        week1,
        time_off=(
            TimeOff(8, d(week1, 0), d(week1, 1), a, "dentist + recovery"),
            TimeOff(9, d(week1, 3), d(week1, 3), p, "family visit"),
            TimeOff(14, d(week1, 6), d(week1, 6), a, "wedding"),
        ),
        pins=(
            Pin(1, d(week1, 0), "DAY", "dvm"),
            Pin(13, d(week1, 1), "DAY", "reception"),
        ),
    )
    week_two = DemoWeek(
        w2,
        time_off=(
            TimeOff(6, d(w2, 4), d(w2, 6), a, "family wedding"),
            TimeOff(7, d(w2, 5), d(w2, 5), a, "moving apartments"),
            TimeOff(9, d(w2, 5), d(w2, 6), a, "out of town"),
            TimeOff(2, d(w2, 3), d(w2, 6), a, "CE conference"),
            TimeOff(5, d(w2, 6), d(w2, 6), a, "personal"),
            TimeOff(13, d(w2, 2), d(w2, 2), p, "appointment"),
        ),
        pins=(Pin(10, d(w2, 5), "DAY", "tech"),),
    )
    return week_one, week_two


def demo_problem(week: DemoWeek, history=(), rules: Rules | None = None) -> Problem:
    return Problem(
        week_start=week.week_start,
        employees=EMPLOYEES,
        templates=TEMPLATES,
        coverage=COVERAGE,
        unavailability=UNAVAILABILITY,
        time_off=week.time_off,
        pins=week.pins,
        history=tuple(history),
        rules=rules or Rules(),
    )
