"""Independent rule checker for a finished schedule.

This does not use the solver. It re-checks every hard rule directly, which
gives the tests a second opinion on solver output and lets the API refuse to
publish a schedule that has gone stale (for example, time off was approved
after the schedule was built).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from .domain import WEEKDAY_NAMES, Assignment, Problem, role_label, shift_label
from .precheck import history_intervals
from .timeline import Availability, day_offset, rest_conflict, shift_interval


@dataclass(frozen=True)
class Violation:
    kind: str
    message: str
    employee_id: int | None = None


def validate(problem: Problem, assignments: Iterable[Assignment], check_coverage: bool = True) -> list[Violation]:
    assignments = list(assignments)
    out: list[Violation] = []
    avail = Availability(problem)
    employees = {e.id: e for e in problem.employees}
    codes = {t.code for t in problem.templates}
    rules = problem.rules
    min_rest = int(rules.min_rest_hours * 60)
    mine: dict[int, list[Assignment]] = defaultdict(list)

    for a in assignments:
        emp = employees.get(a.employee_id)
        d = day_offset(problem.week_start, a.day)
        if emp is None or a.shift_code not in codes or not 0 <= d <= 6:
            out.append(Violation("unknown", f"Assignment refers to unknown data: {a}", a.employee_id))
            continue
        mine[emp.id].append(a)
        where = shift_label(problem, d, a.shift_code)
        if a.role not in emp.roles:
            out.append(Violation("qualification", f"{emp.name} is not a {role_label(a.role)} ({where})", emp.id))
        why = avail.blocked_reason(emp, d, a.shift_code)
        if why:
            out.append(Violation("availability", f"{emp.name} {why} but works {where}", emp.id))

    history = history_intervals(problem)
    for emp_id, items in mine.items():
        emp = employees[emp_id]
        per_day: dict[int, int] = defaultdict(int)
        for a in items:
            per_day[day_offset(problem.week_start, a.day)] += 1
        for d, n in per_day.items():
            if n > 1:
                out.append(Violation("one_per_day", f"{emp.name} has {n} shifts on {WEEKDAY_NAMES[d]}", emp_id))

        minutes = sum(problem.template(a.shift_code).duration_minutes for a in items)
        if minutes > emp.max_hours * 60:
            out.append(Violation("max_hours", f"{emp.name} works {minutes / 60:g} h (max {emp.max_hours})", emp_id))

        ivs = sorted(
            (shift_interval(problem.template(a.shift_code), day_offset(problem.week_start, a.day)) for a in items),
            key=lambda iv: iv.start,
        )
        prior = sorted((iv for iv, _ in history.get(emp_id, [])), key=lambda iv: iv.start)
        timeline = prior + ivs
        for i in range(1, len(timeline)):
            if timeline[i].start >= 0 and rest_conflict(timeline[i - 1], timeline[i], min_rest):
                out.append(Violation("rest", f"{emp.name} gets less than {rules.min_rest_hours:g} h rest", emp_id))
                break

        worked = set(per_day)
        worked |= {
            day_offset(problem.week_start, h.day)
            for h in problem.history
            if h.employee_id == emp_id and day_offset(problem.week_start, h.day) < 0
        }
        streak = best = 0
        for d in range(-rules.max_consecutive_days, 7):
            streak = streak + 1 if d in worked else 0
            if d >= 0:
                best = max(best, streak)
        if best > rules.max_consecutive_days:
            out.append(Violation(
                "max_consecutive", f"{emp.name} works {best} days in a row (max {rules.max_consecutive_days})", emp_id,
            ))

    assigned = {(a.employee_id, a.day, a.shift_code, a.role) for a in assignments}
    for pin in problem.pins:
        d = day_offset(problem.week_start, pin.day)
        if not 0 <= d <= 6 or pin.shift_code not in codes:
            continue
        emp = employees.get(pin.employee_id)
        if emp is None:
            continue
        roles = [pin.role] if pin.role else list(emp.roles)
        if not any((emp.id, pin.day, pin.shift_code, r) in assigned for r in roles):
            out.append(Violation(
                "pin", f"Pinned shift not honored: {emp.name} on {shift_label(problem, d, pin.shift_code)}", emp.id,
            ))

    if check_coverage:
        counts: dict[tuple[int, str, str], int] = defaultdict(int)
        for a in assignments:
            if a.employee_id in employees and a.role in employees[a.employee_id].roles:
                counts[(day_offset(problem.week_start, a.day), a.shift_code, a.role)] += 1
        for (d, code, role), need in sorted(problem.demand().items()):
            if counts[(d, code, role)] < need:
                out.append(Violation(
                    "coverage",
                    f"{shift_label(problem, d, code)} has {counts[(d, code, role)]} of {need} {role_label(role, need)}",
                ))
    return out
