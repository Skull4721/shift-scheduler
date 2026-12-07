"""Pure domain types for the scheduling problem.

Nothing in this module touches the database, the network or the clock. The
solver, the pre-check, the validator and the exporters all work on these
immutable dataclasses, which keeps them easy to test with tiny hand-built
scenarios.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import StrEnum

MINUTES_PER_DAY = 24 * 60
DAYS_IN_WEEK = 7
WEEKDAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
WEEKEND_DAYS = frozenset({5, 6})

ROLE_LABELS: dict[str, tuple[str, str]] = {
    "dvm": ("DVM", "DVMs"),
    "tech": ("vet tech", "vet techs"),
    "reception": ("receptionist", "receptionists"),
    "dispatcher": ("dispatcher", "dispatchers"),
    "lead": ("shift lead", "shift leads"),
}


def role_label(role: str, count: int = 1) -> str:
    """Human label for a role code, singular or plural."""
    singular, plural = ROLE_LABELS.get(role, (role.replace("_", " "), role.replace("_", " ") + "s"))
    return singular if count == 1 else plural


class EmploymentType(StrEnum):
    FULL_TIME = "full_time"
    PART_TIME = "part_time"
    PER_DIEM = "per_diem"


class TimeOffStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    DENIED = "denied"


@dataclass(frozen=True)
class ShiftTemplate:
    """A named shift such as Day 07:00-19:00. ``start_minute`` is minutes after
    local midnight; a shift whose end passes 24:00 crosses midnight."""

    code: str
    name: str
    start_minute: int
    duration_minutes: int

    def __post_init__(self) -> None:
        if not 0 <= self.start_minute < MINUTES_PER_DAY:
            raise ValueError(f"start_minute out of range for {self.code}")
        if not 0 < self.duration_minutes <= 16 * 60:
            raise ValueError(f"duration must be between 1 minute and 16 hours for {self.code}")

    @property
    def end_minute(self) -> int:
        """End relative to the start day's midnight (may exceed 1440)."""
        return self.start_minute + self.duration_minutes

    @property
    def crosses_midnight(self) -> bool:
        return self.end_minute > MINUTES_PER_DAY

    @property
    def is_overnight(self) -> bool:
        """Overnight for fairness purposes: works through midnight."""
        return self.crosses_midnight

    @property
    def hours(self) -> float:
        return self.duration_minutes / 60


@dataclass(frozen=True)
class Employee:
    id: int
    name: str
    roles: tuple[str, ...]
    employment_type: EmploymentType = EmploymentType.FULL_TIME
    min_hours: int = 0
    max_hours: int = 40
    preferred_shifts: frozenset[str] = frozenset()

    @property
    def primary_role(self) -> str:
        return self.roles[0]

    @property
    def first_name(self) -> str:
        return self.name.split()[0] if self.name.split() else self.name


@dataclass(frozen=True)
class Unavailability:
    """Recurring weekly block, e.g. every Tuesday 08:00-17:00 (class)."""

    employee_id: int
    weekday: int
    start_minute: int = 0
    end_minute: int = MINUTES_PER_DAY
    note: str = ""


@dataclass(frozen=True)
class TimeOff:
    """Whole-day time off, inclusive of both dates."""

    employee_id: int
    start_date: date
    end_date: date
    status: TimeOffStatus = TimeOffStatus.APPROVED
    reason: str = ""


@dataclass(frozen=True)
class CoverageRequirement:
    shift_code: str
    role: str
    count: int
    weekdays: frozenset[int] = frozenset(range(DAYS_IN_WEEK))


@dataclass(frozen=True)
class Pin:
    """Manager-locked assignment. ``role`` None means any qualified role."""

    employee_id: int
    day: date
    shift_code: str
    role: str | None = None


@dataclass(frozen=True)
class Assignment:
    employee_id: int
    day: date
    shift_code: str
    role: str


@dataclass(frozen=True)
class Weights:
    """Soft-objective weights. Larger means the solver cares more."""

    weekend_fairness: int = 30
    overnight_fairness: int = 30
    preference: int = 10
    overtime_per_hour: int = 8
    stability: int = 4
    pending_time_off: int = 40
    min_hours_per_hour: int = 6
    overstaffing: int = 25


@dataclass(frozen=True)
class Rules:
    min_rest_hours: float = 10
    max_consecutive_days: int = 5
    overtime_after_hours: int = 40
    weights: Weights = field(default_factory=Weights)


@dataclass(frozen=True)
class Problem:
    """Everything the solver needs for one week."""

    week_start: date
    employees: tuple[Employee, ...]
    templates: tuple[ShiftTemplate, ...]
    coverage: tuple[CoverageRequirement, ...]
    unavailability: tuple[Unavailability, ...] = ()
    time_off: tuple[TimeOff, ...] = ()
    pins: tuple[Pin, ...] = ()
    # Assignments from earlier weeks: used for rest across the week boundary,
    # consecutive-day streaks, and stability versus last week.
    history: tuple[Assignment, ...] = ()
    rules: Rules = field(default_factory=Rules)

    def __post_init__(self) -> None:
        if self.week_start.weekday() != 0:
            raise ValueError("week_start must be a Monday")
        codes = [t.code for t in self.templates]
        if len(set(codes)) != len(codes):
            raise ValueError("shift template codes must be unique")
        ids = [e.id for e in self.employees]
        if len(set(ids)) != len(ids):
            raise ValueError("employee ids must be unique")

    @property
    def days(self) -> list[date]:
        return [self.week_start + timedelta(days=i) for i in range(DAYS_IN_WEEK)]

    def template(self, code: str) -> ShiftTemplate:
        for t in self.templates:
            if t.code == code:
                return t
        raise KeyError(code)

    def employee(self, employee_id: int) -> Employee:
        for e in self.employees:
            if e.id == employee_id:
                return e
        raise KeyError(employee_id)

    def demand(self) -> dict[tuple[int, str, str], int]:
        """(day index, shift code, role) -> required headcount."""
        out: dict[tuple[int, str, str], int] = {}
        template_codes = {t.code for t in self.templates}
        for req in self.coverage:
            if req.shift_code not in template_codes or req.count <= 0:
                continue
            for d in req.weekdays:
                key = (d, req.shift_code, req.role)
                out[key] = out.get(key, 0) + req.count
        return out


def day_label(day: date) -> str:
    return f"{WEEKDAY_NAMES[day.weekday()]} {day.strftime('%b')} {day.day}"


def shift_label(problem: Problem, day_index: int, code: str) -> str:
    return f"{WEEKDAY_NAMES[day_index]} {problem.template(code).name.lower()}"
