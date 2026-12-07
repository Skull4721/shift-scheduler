"""Fast supply-versus-demand checks that run before the solver.

Every check here is a *necessary* condition for a schedule to exist, so an
issue reported here is always real (no false alarms). It gives the manager a
plain answer in milliseconds for the most common failure: not enough
qualified people are free for a particular shift. Conflicts that only appear
when several rules interact are left to the solver's core extraction.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

from .domain import WEEKDAY_NAMES, Employee, Problem, role_label, shift_label
from .timeline import Availability, Interval, day_offset, rest_conflict, shift_interval


@dataclass(frozen=True)
class Issue:
    kind: str
    message: str
    details: tuple[str, ...] = ()
    day: date | None = None
    shift_code: str | None = None
    role: str | None = None
    employee_id: int | None = None


@dataclass
class ShiftSupply:
    """Who could fill (day, shift, role), and why everyone else can't."""

    available: list[Employee] = field(default_factory=list)
    blocked: list[tuple[Employee, str]] = field(default_factory=list)


def history_intervals(problem: Problem) -> dict[int, list[tuple[Interval, str]]]:
    """Prior-week shifts per employee, as intervals on this week's axis."""
    out: dict[int, list[tuple[Interval, str]]] = defaultdict(list)
    codes = {t.code for t in problem.templates}
    for a in problem.history:
        offset = day_offset(problem.week_start, a.day)
        if offset >= 0 or a.shift_code not in codes:
            continue
        template = problem.template(a.shift_code)
        label = f"{WEEKDAY_NAMES[a.day.weekday()]} {template.name.lower()}"
        out[a.employee_id].append((shift_interval(template, offset), label))
    return out


def _is_are(n: int) -> str:
    return "is" if n == 1 else "are"


def _join_reasons(blocked: list[tuple[Employee, str]], limit: int = 3) -> str:
    parts = [f"{e.first_name} {why}" for e, why in blocked[:limit]]
    if len(blocked) > limit:
        parts.append(f"{len(blocked) - limit} more")
    return "; ".join(parts)


def compute_supply(
    problem: Problem, availability: Availability | None = None,
) -> dict[tuple[int, str, str], ShiftSupply]:
    """Supply for every demanded (day, shift, role)."""
    availability = availability or Availability(problem)
    min_rest = int(problem.rules.min_rest_hours * 60)
    history = history_intervals(problem)
    pins_by_day: dict[tuple[int, int], list] = defaultdict(list)
    for p in problem.pins:
        pins_by_day[(p.employee_id, day_offset(problem.week_start, p.day))].append(p)

    out: dict[tuple[int, str, str], ShiftSupply] = {}
    for (d, code, role) in problem.demand():
        supply = ShiftSupply()
        iv = shift_interval(problem.template(code), d)
        for emp in problem.employees:
            if role not in emp.roles:
                continue
            why = availability.blocked_reason(emp, d, code)
            if why is None:
                for pin in pins_by_day.get((emp.id, d), []):
                    if pin.shift_code != code:
                        why = f"is pinned to {shift_label(problem, d, pin.shift_code)}"
                    elif pin.role is not None and pin.role != role:
                        why = f"is pinned to this shift as {role_label(pin.role)}"
            if why is None:
                for prior, label in history.get(emp.id, []):
                    if rest_conflict(prior, iv, min_rest):
                        why = f"needs rest after last week's {label} shift"
                        break
            if why is None:
                supply.available.append(emp)
            else:
                supply.blocked.append((emp, why))
        out[(d, code, role)] = supply
    return out


def _pin_issues(problem: Problem, availability: Availability) -> list[Issue]:
    issues: list[Issue] = []
    employees = {e.id: e for e in problem.employees}
    codes = {t.code for t in problem.templates}
    min_rest = int(problem.rules.min_rest_hours * 60)
    valid: list[tuple[Employee, int, str]] = []
    for pin in problem.pins:
        d = day_offset(problem.week_start, pin.day)
        if not 0 <= d <= 6 or pin.shift_code not in codes:
            continue  # pins outside this week or for deleted shifts are ignored
        emp = employees.get(pin.employee_id)
        if emp is None:
            continue
        where = shift_label(problem, d, pin.shift_code)
        if pin.role is not None and pin.role not in emp.roles:
            issues.append(Issue(
                "pin",
                f"{emp.name} is pinned to {where} as {role_label(pin.role)} but isn't qualified for that role",
                day=pin.day, shift_code=pin.shift_code, role=pin.role, employee_id=emp.id,
            ))
            continue
        why = availability.blocked_reason(emp, d, pin.shift_code)
        if why:
            issues.append(Issue(
                "pin",
                f"{emp.name} is pinned to {where} but {why}",
                day=pin.day, shift_code=pin.shift_code, employee_id=emp.id,
            ))
            continue
        valid.append((emp, d, pin.shift_code))

    by_emp: dict[int, list[tuple[int, str]]] = defaultdict(list)
    for emp, d, code in valid:
        by_emp[emp.id].append((d, code))
    for emp_id, slots in by_emp.items():
        emp = employees[emp_id]
        slots.sort(key=lambda s: shift_interval(problem.template(s[1]), s[0]).start)
        for i in range(len(slots)):
            for j in range(i + 1, len(slots)):
                (d1, c1), (d2, c2) = slots[i], slots[j]
                a = shift_interval(problem.template(c1), d1)
                b = shift_interval(problem.template(c2), d2)
                if d1 == d2:
                    msg = (f"{emp.name} is pinned to two shifts on {WEEKDAY_NAMES[d1]} "
                           f"({problem.template(c1).name} and {problem.template(c2).name}); max one per day")
                elif rest_conflict(a, b, min_rest):
                    gap = max(0, b.start - a.end) / 60
                    msg = (f"{emp.name} is pinned to {shift_label(problem, d1, c1)} and "
                           f"{shift_label(problem, d2, c2)}, only {gap:g} h apart "
                           f"(minimum rest is {problem.rules.min_rest_hours:g} h)")
                else:
                    continue
                issues.append(Issue("pin", msg, employee_id=emp.id, day=problem.days[d2], shift_code=c2))
    return issues


def precheck(problem: Problem) -> list[Issue]:
    availability = Availability(problem)
    issues = _pin_issues(problem, availability)
    supply = compute_supply(problem, availability)
    demand = problem.demand()
    short_days: set[tuple[int, str]] = set()

    def order(kv):
        (d, code, role), _ = kv
        return (d, problem.template(code).start_minute, role)

    for (d, code, role), need in sorted(demand.items(), key=order):
        s = supply[(d, code, role)]
        have = len(s.available)
        if have >= need:
            continue
        short_days.add((d, role))
        where = shift_label(problem, d, code)
        if have == 0 and not s.blocked:
            msg = (f"{where} needs {need} {role_label(role, need)} "
                   f"but nobody on staff is qualified as a {role_label(role)}")
        else:
            msg = f"{where} needs {need} {role_label(role, need)} but only {have} {_is_are(have)} available"
            if s.blocked:
                msg += f" ({_join_reasons(s.blocked)})"
        details = tuple(f"{e.name} {why}" for e, why in s.blocked)
        if s.available:
            details += ("Free and qualified: " + ", ".join(e.name for e in s.available),)
        issues.append(Issue("coverage", msg, details, day=problem.days[d], shift_code=code, role=role))

    # One shift per person per day: the day's total demand for a role can't
    # exceed the number of distinct people who could work any of its shifts.
    per_day: dict[tuple[int, str], int] = defaultdict(int)
    for (d, _code, role), need in demand.items():
        per_day[(d, role)] += need
    for (d, role), need in sorted(per_day.items()):
        if (d, role) in short_days:
            continue
        people = {
            e.id
            for (dd, _c, r), s in supply.items()
            if dd == d and r == role
            for e in s.available
        }
        if len(people) < need:
            issues.append(Issue(
                "day_coverage",
                f"{WEEKDAY_NAMES[d]} needs {need} {role_label(role, need)} across all shifts but only "
                f"{len(people)} can work that day (one shift per person per day)",
                day=problem.days[d], role=role,
            ))
    return issues
