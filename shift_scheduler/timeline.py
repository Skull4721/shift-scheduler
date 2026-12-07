"""Time arithmetic for shifts, rest gaps and blocked periods.

All times are integer minutes relative to local midnight at the start of the
scheduled week (Monday 00:00 = 0). Earlier weeks are negative. Using one
absolute axis makes shifts that cross midnight, or the week boundary, ordinary
intervals with no special cases.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from .domain import (
    MINUTES_PER_DAY,
    WEEKDAY_NAMES,
    Employee,
    Problem,
    ShiftTemplate,
    TimeOff,
    TimeOffStatus,
)


@dataclass(frozen=True)
class Interval:
    start: int
    end: int

    def overlaps(self, other: Interval) -> bool:
        return self.start < other.end and other.start < self.end


def day_offset(week_start: date, day: date) -> int:
    return (day - week_start).days


def shift_interval(template: ShiftTemplate, day_index: int) -> Interval:
    start = day_index * MINUTES_PER_DAY + template.start_minute
    return Interval(start, start + template.duration_minutes)


def rest_conflict(a: Interval, b: Interval, min_rest_minutes: int) -> bool:
    """True when two shifts overlap or leave less than the minimum rest."""
    first, second = (a, b) if a.start <= b.start else (b, a)
    return second.start < first.end + min_rest_minutes


def _fmt_date(d: date) -> str:
    return f"{d.strftime('%b')} {d.day}"


def describe_time_off(t: TimeOff) -> str:
    if t.start_date == t.end_date:
        span = _fmt_date(t.start_date)
    elif t.start_date.month == t.end_date.month:
        span = f"{_fmt_date(t.start_date)}-{t.end_date.day}"
    else:
        span = f"{_fmt_date(t.start_date)}-{_fmt_date(t.end_date)}"
    if t.status == TimeOffStatus.APPROVED:
        return f"has approved time off {span}"
    return f"has a pending time-off request for {span}"


def _fmt_minute(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


class Availability:
    """Answers "can this person work this shift instance, and if not, why?"."""

    def __init__(self, problem: Problem) -> None:
        self.problem = problem
        self._approved: dict[int, list[tuple[Interval, str]]] = {}
        self._pending: dict[int, list[tuple[Interval, str]]] = {}
        for t in problem.time_off:
            if t.status == TimeOffStatus.DENIED or t.end_date < t.start_date:
                continue
            iv = Interval(
                day_offset(problem.week_start, t.start_date) * MINUTES_PER_DAY,
                (day_offset(problem.week_start, t.end_date) + 1) * MINUTES_PER_DAY,
            )
            bucket = self._approved if t.status == TimeOffStatus.APPROVED else self._pending
            bucket.setdefault(t.employee_id, []).append((iv, describe_time_off(t)))
        # Recurring blocks, expanded for the days around the week so that a
        # shift crossing midnight into Monday of the next week is checked too.
        self._recurring: dict[int, list[tuple[Interval, str]]] = {}
        for u in problem.unavailability:
            if not 0 <= u.weekday <= 6 or u.end_minute <= u.start_minute:
                continue
            for d in range(-1, 9):
                if (problem.week_start.weekday() + d) % 7 != u.weekday:
                    continue
                iv = Interval(d * MINUTES_PER_DAY + u.start_minute, d * MINUTES_PER_DAY + u.end_minute)
                if u.start_minute == 0 and u.end_minute == MINUTES_PER_DAY:
                    why = f"is unavailable on {WEEKDAY_NAMES[u.weekday]}s"
                else:
                    why = (
                        f"is unavailable {WEEKDAY_NAMES[u.weekday]}s "
                        f"{_fmt_minute(u.start_minute)}-{_fmt_minute(u.end_minute)}"
                    )
                if u.note:
                    why += f" ({u.note})"
                self._recurring.setdefault(u.employee_id, []).append((iv, why))

    def blocked_reason(self, employee: Employee, day_index: int, code: str) -> str | None:
        """Hard block (approved time off or recurring unavailability), else None."""
        iv = shift_interval(self.problem.template(code), day_index)
        for blocked, why in self._approved.get(employee.id, []):
            if iv.overlaps(blocked):
                return why
        for blocked, why in self._recurring.get(employee.id, []):
            if iv.overlaps(blocked):
                return why
        return None

    def pending_conflict(self, employee: Employee, day_index: int, code: str) -> bool:
        iv = shift_interval(self.problem.template(code), day_index)
        return any(iv.overlaps(b) for b, _ in self._pending.get(employee.id, []))
