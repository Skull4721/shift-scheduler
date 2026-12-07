"""CP-SAT model for weekly shift scheduling, plus infeasibility explanation.

The same builder produces three variants of the model:

* ``strict``  - every rule is a hard constraint; soft goals in the objective.
* ``explain`` - each *requirement group* (one coverage need, one pin, one
  person's hour cap / rest rule / streak cap) is guarded by an assumption
  literal. When the strict model is infeasible, CP-SAT returns a subset of
  assumptions that is already infeasible; we then shrink it to a minimal
  conflicting set by deletion, so every listed item matters.
* ``relaxed`` - coverage and pins become soft with a large penalty, so the
  manager still gets a best-effort draft that shows exactly where the gaps are.

Facts about people (qualifications, approved time off, recurring
unavailability, one shift per day) stay hard in every variant: they are not
requirements a manager can trade away when building a schedule.
"""

from __future__ import annotations

import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum

from ortools.sat.python import cp_model

from .domain import (
    DAYS_IN_WEEK,
    WEEKEND_DAYS,
    Assignment,
    EmploymentType,
    Problem,
    role_label,
    shift_label,
)
from .precheck import Issue, compute_supply, history_intervals, precheck
from .timeline import Availability, day_offset, rest_conflict, shift_interval

SHORTAGE_PENALTY = 100_000
PIN_MISS_PENALTY = 200_000


class SolveStatus(StrEnum):
    OPTIMAL = "optimal"
    FEASIBLE = "feasible"  # good schedule, time limit hit before proving optimal
    INFEASIBLE = "infeasible"
    UNKNOWN = "unknown"  # time limit hit before any schedule was found


@dataclass(frozen=True)
class SolverOptions:
    time_limit_seconds: float = 20.0
    seed: int = 7
    num_workers: int = 2
    explain_time_limit_seconds: float = 10.0
    explain_max_iterations: int = 60
    max_conflicts: int = 4


@dataclass(frozen=True)
class CoverageCell:
    day: date
    shift_code: str
    role: str
    required: int
    assigned: int

    @property
    def short(self) -> int:
        return max(0, self.required - self.assigned)


@dataclass(frozen=True)
class EmployeeStats:
    employee_id: int
    shifts: int
    hours: float
    weekend_shifts: int
    overnight_shifts: int
    overtime_hours: float
    unpreferred_shifts: int


@dataclass(frozen=True)
class Conflict:
    """One independent reason the week can't be scheduled."""

    source: str  # "precheck" (supply vs demand) | "solver" (minimal conflicting set)
    summary: str
    issues: tuple[Issue, ...]


@dataclass(frozen=True)
class Explanation:
    summary: str
    conflicts: tuple[Conflict, ...] = ()
    complete: bool = True  # False if the search for more conflicts stopped early


@dataclass(frozen=True)
class SolveResult:
    status: SolveStatus
    assignments: tuple[Assignment, ...]
    coverage: tuple[CoverageCell, ...]
    employee_stats: tuple[EmployeeStats, ...]
    wall_time_seconds: float
    objective: float | None = None
    explanation: Explanation | None = None
    metrics: dict[str, float] = field(default_factory=dict)

    @property
    def is_schedule(self) -> bool:
        return self.status in (SolveStatus.OPTIMAL, SolveStatus.FEASIBLE)


@dataclass(frozen=True)
class _Group:
    kind: str
    message: str
    day: int | None = None
    shift_code: str | None = None
    role: str | None = None
    employee_id: int | None = None
    need: int = 0


class _Builder:
    def __init__(self, problem: Problem, mode: str) -> None:
        assert mode in ("strict", "explain", "relaxed")
        self.p = problem
        self.mode = mode
        self.m = cp_model.CpModel()
        self.avail = Availability(problem)
        self.demand = problem.demand()
        self.x: dict[tuple[int, int, str, str], cp_model.IntVar] = {}
        self.y: dict[tuple[int, int, str], list[cp_model.IntVar]] = defaultdict(list)
        self.groups: list[tuple[cp_model.IntVar, _Group]] = []
        self.objective: list = []
        self.shortage: dict[tuple[int, str, str], cp_model.IntVar] = {}
        self._pins_in_week = [
            pin for pin in problem.pins
            if 0 <= day_offset(problem.week_start, pin.day) < DAYS_IN_WEEK
            and pin.shift_code in {t.code for t in problem.templates}
            and pin.employee_id in {e.id for e in problem.employees}
        ]
        self._build()

    # -- helpers ---------------------------------------------------------
    def _guard(self, group: _Group) -> cp_model.IntVar | None:
        if self.mode != "explain":
            return None
        lit = self.m.new_bool_var(f"{group.kind}:{len(self.groups)}")
        self.groups.append((lit, group))
        return lit

    def _require(self, ok: bool | cp_model.BoundedLinearExpression, lit) -> None:
        """Add a constraint, enforced by ``lit`` if given. Handles the case
        where the expression collapsed to a Python bool (no variables)."""
        if isinstance(ok, bool):
            if ok:
                return
            if lit is None:
                self.m.add_bool_or([])  # unconditionally false
            else:
                self.m.add_bool_or([lit.Not()])
            return
        ct = self.m.add(ok)
        if lit is not None:
            ct.only_enforce_if(lit)

    def y_sum(self, e: int, d: int, code: str):
        return sum(self.y.get((e, d, code), []))

    def _hours_expr(self, e: int):
        return sum(
            v * self.p.template(code).duration_minutes
            for (ee, _d, code), vs in self.y.items() if ee == e for v in vs
        )

    # -- model -----------------------------------------------------------
    def _build(self) -> None:
        p = self.p
        roles_needed: dict[tuple[int, str], set[str]] = defaultdict(set)
        for (d, code, role) in self.demand:
            roles_needed[(d, code)].add(role)
        pinned: dict[tuple[int, int, str], set[str | None]] = defaultdict(set)
        for pin in self._pins_in_week:
            pinned[(pin.employee_id, day_offset(p.week_start, pin.day), pin.shift_code)].add(pin.role)

        for emp in p.employees:
            for d in range(DAYS_IN_WEEK):
                for t in p.templates:
                    if self.avail.blocked_reason(emp, d, t.code):
                        continue
                    roles = roles_needed.get((d, t.code), set()) & set(emp.roles)
                    pin_roles = pinned.get((emp.id, d, t.code), set())
                    roles |= {r for r in pin_roles if r is not None and r in emp.roles}
                    if None in pin_roles and not roles:
                        roles = {emp.primary_role}
                    for role in sorted(roles):
                        v = self.m.new_bool_var(f"x_{emp.id}_{d}_{t.code}_{role}")
                        self.x[(emp.id, d, t.code, role)] = v
                        self.y[(emp.id, d, t.code)].append(v)

        # One shift per person per day (a fact, always hard).
        for emp in p.employees:
            for d in range(DAYS_IN_WEEK):
                vs = [v for t in p.templates for v in self.y.get((emp.id, d, t.code), [])]
                if len(vs) > 1:
                    self.m.add_at_most_one(vs)

        self._coverage()
        self._pins()
        for emp in p.employees:
            self._max_hours(emp)
            self._rest(emp)
            self._consecutive(emp)
        if self.mode != "explain":
            self._soft_objective()
            self.m.minimize(sum(self.objective))

    def _coverage(self) -> None:
        w = self.p.rules.weights
        for (d, code, role), need in self.demand.items():
            vars_ = [v for (e, dd, c, r), v in self.x.items() if dd == d and c == code and r == role]
            expr = sum(vars_)
            if self.mode == "relaxed":
                short = self.m.new_int_var(0, need, f"short_{d}_{code}_{role}")
                self.shortage[(d, code, role)] = short
                self.m.add(expr + short >= need)
                self.objective.append(SHORTAGE_PENALTY * short)
            else:
                lit = self._guard(_Group(
                    "coverage",
                    f"{shift_label(self.p, d, code)} needs {need} {role_label(role, need)}",
                    day=d, shift_code=code, role=role, need=need,
                ))
                self._require(expr >= need, lit)
            if self.mode != "explain" and vars_:
                # Extra people beyond the requirement cost money.
                self.objective.append(60 * w.overstaffing * expr)

    def _pins(self) -> None:
        for pin in self._pins_in_week:
            d = day_offset(self.p.week_start, pin.day)
            vars_ = [
                v for (e, dd, c, r), v in self.x.items()
                if e == pin.employee_id and dd == d and c == pin.shift_code
                and (pin.role is None or r == pin.role)
            ]
            if self.mode == "relaxed":
                if vars_:
                    self.objective.append(PIN_MISS_PENALTY * (1 - sum(vars_)))
                continue
            emp = self.p.employee(pin.employee_id)
            lit = self._guard(_Group(
                "pin", f"{emp.name} is pinned to {shift_label(self.p, d, pin.shift_code)}",
                day=d, shift_code=pin.shift_code, role=pin.role, employee_id=emp.id,
            ))
            self._require(sum(vars_) == 1, lit)

    def _max_hours(self, emp) -> None:
        hours = self._hours_expr(emp.id)
        if isinstance(hours, int):
            return
        lit = self._guard(_Group(
            "max_hours", f"{emp.name} can work at most {emp.max_hours} h/week", employee_id=emp.id,
        ))
        self._require(hours <= emp.max_hours * 60, lit)

    def _rest(self, emp) -> None:
        min_rest = int(self.p.rules.min_rest_hours * 60)
        slots = [
            (d, code, shift_interval(self.p.template(code), d))
            for (e, d, code) in self.y if e == emp.id
        ]
        pairs = []
        for i in range(len(slots)):
            for j in range(i + 1, len(slots)):
                (d1, c1, a), (d2, c2, b) = slots[i], slots[j]
                if d1 != d2 and rest_conflict(a, b, min_rest):
                    pairs.append(((d1, c1), (d2, c2)))
        prior = history_intervals(self.p).get(emp.id, [])
        blocked_by_history = [
            (d, c) for d, c, iv in slots if any(rest_conflict(h, iv, min_rest) for h, _ in prior)
        ]
        if not pairs and not blocked_by_history:
            return
        lit = self._guard(_Group(
            "rest",
            f"{emp.name} needs at least {self.p.rules.min_rest_hours:g} h rest between shifts",
            employee_id=emp.id,
        ))
        for (d1, c1), (d2, c2) in pairs:
            self._require(self.y_sum(emp.id, d1, c1) + self.y_sum(emp.id, d2, c2) <= 1, lit)
        for d, c in blocked_by_history:
            self._require(self.y_sum(emp.id, d, c) == 0, lit)

    def _consecutive(self, emp) -> None:
        k = self.p.rules.max_consecutive_days
        hist_days = {
            day_offset(self.p.week_start, a.day)
            for a in self.p.history
            if a.employee_id == emp.id and -k <= day_offset(self.p.week_start, a.day) < 0
        }
        worked = {
            d: sum(v for t in self.p.templates for v in self.y.get((emp.id, d, t.code), []))
            for d in range(DAYS_IN_WEEK)
        }
        constraints = []
        for start in range(-k, DAYS_IN_WEEK - k):
            window = range(start, start + k + 1)
            expr = sum(worked[d] for d in window if d >= 0)
            if isinstance(expr, int):
                continue
            fixed = sum(1 for d in window if d < 0 and d in hist_days)
            constraints.append(expr <= k - fixed)
        if not constraints:
            return
        streak = 0
        while -(streak + 1) in hist_days:
            streak += 1
        msg = f"{emp.name} can work at most {k} days in a row"
        if streak:
            msg += f" (already worked the last {streak} day{'s' if streak != 1 else ''} of last week)"
        lit = self._guard(_Group("max_consecutive", msg, employee_id=emp.id))
        for ct in constraints:
            self._require(ct, lit)

    def _soft_objective(self) -> None:
        p, w = self.p, self.p.rules.weights
        horizon = 7 * 24 * 60
        for emp in p.employees:
            hours = self._hours_expr(emp.id)
            if isinstance(hours, int):
                continue
            ot = self.m.new_int_var(0, horizon, f"ot_{emp.id}")
            self.m.add(ot >= hours - p.rules.overtime_after_hours * 60)
            self.objective.append(w.overtime_per_hour * ot)
            if emp.min_hours > 0:
                under = self.m.new_int_var(0, emp.min_hours * 60, f"under_{emp.id}")
                self.m.add(under >= emp.min_hours * 60 - hours)
                self.objective.append(w.min_hours_per_hour * under)
            for (e, d, code), vs in self.y.items():
                if e != emp.id:
                    continue
                if emp.preferred_shifts and code not in emp.preferred_shifts:
                    self.objective.append(60 * w.preference * sum(vs))
                if self.avail.pending_conflict(emp, d, code):
                    self.objective.append(60 * w.pending_time_off * sum(vs))

        # Fairness: within each primary-role group, keep the spread between
        # the busiest and least busy person small for weekends and overnights.
        overnight_codes = {t.code for t in p.templates if t.is_overnight}
        for label, weight, pick in (
            ("weekend", w.weekend_fairness, lambda d, c: d in WEEKEND_DAYS),
            ("overnight", w.overnight_fairness, lambda d, c: c in overnight_codes),
        ):
            groups: dict[str, list] = defaultdict(list)
            for emp in p.employees:
                if emp.employment_type == EmploymentType.PER_DIEM:
                    continue
                vs = [v for (e, d, c), lst in self.y.items() if e == emp.id and pick(d, c) for v in lst]
                if vs:
                    groups[emp.primary_role].append(sum(vs))
            for role, counts in groups.items():
                if len(counts) < 2:
                    continue
                hi = self.m.new_int_var(0, DAYS_IN_WEEK, f"{label}_hi_{role}")
                lo = self.m.new_int_var(0, DAYS_IN_WEEK, f"{label}_lo_{role}")
                for c in counts:
                    self.m.add(hi >= c)
                    self.m.add(lo <= c)
                self.objective.append(60 * weight * (hi - lo))

        # Stability: prefer the same pattern as last week (Hamming distance).
        last_week = {
            (a.employee_id, day_offset(p.week_start, a.day) + 7, a.shift_code)
            for a in p.history
            if -7 <= day_offset(p.week_start, a.day) < 0
        }
        if last_week:
            for key, vs in self.y.items():
                sign = -1 if key in last_week else 1
                self.objective.append(sign * 60 * w.stability * sum(vs))


def _params(solver: cp_model.CpSolver, options: SolverOptions, time_limit: float, workers: int) -> None:
    solver.parameters.max_time_in_seconds = time_limit
    solver.parameters.random_seed = options.seed
    solver.parameters.num_workers = workers


def _extract(builder: _Builder, solver: cp_model.CpSolver) -> tuple[Assignment, ...]:
    days = builder.p.days
    out = [
        Assignment(e, days[d], code, role)
        for (e, d, code, role), v in builder.x.items()
        if solver.value(v)
    ]
    order = {t.code: t.start_minute for t in builder.p.templates}
    return tuple(sorted(out, key=lambda a: (a.day, order[a.shift_code], a.role, a.employee_id)))


def coverage_cells(problem: Problem, assignments: tuple[Assignment, ...]) -> tuple[CoverageCell, ...]:
    counts: dict[tuple[int, str, str], int] = defaultdict(int)
    for a in assignments:
        counts[(day_offset(problem.week_start, a.day), a.shift_code, a.role)] += 1
    demand = problem.demand()
    keys = set(demand) | set(counts)
    order = {t.code: t.start_minute for t in problem.templates}
    return tuple(
        CoverageCell(problem.days[d], code, role, demand.get((d, code, role), 0), counts.get((d, code, role), 0))
        for (d, code, role) in sorted(keys, key=lambda k: (k[0], order.get(k[1], 0), k[2]))
    )


def employee_stats(problem: Problem, assignments: tuple[Assignment, ...]) -> tuple[EmployeeStats, ...]:
    out = []
    for emp in problem.employees:
        mine = [a for a in assignments if a.employee_id == emp.id]
        minutes = sum(problem.template(a.shift_code).duration_minutes for a in mine)
        out.append(EmployeeStats(
            employee_id=emp.id,
            shifts=len(mine),
            hours=minutes / 60,
            weekend_shifts=sum(1 for a in mine if a.day.weekday() in WEEKEND_DAYS),
            overnight_shifts=sum(1 for a in mine if problem.template(a.shift_code).is_overnight),
            overtime_hours=max(0.0, minutes / 60 - problem.rules.overtime_after_hours),
            unpreferred_shifts=sum(
                1 for a in mine if emp.preferred_shifts and a.shift_code not in emp.preferred_shifts
            ),
        ))
    return tuple(out)


def schedule_metrics(problem: Problem, assignments: tuple[Assignment, ...]) -> dict[str, float]:
    """Plain numbers a manager can read: fairness spreads, overtime, changes."""
    stats = employee_stats(problem, assignments)
    by_id = {e.id: e for e in problem.employees}

    def spread(attr: str) -> int:
        groups: dict[str, list[int]] = defaultdict(list)
        for s in stats:
            emp = by_id[s.employee_id]
            if emp.employment_type != EmploymentType.PER_DIEM:
                groups[emp.primary_role].append(getattr(s, attr))
        return max((max(v) - min(v) for v in groups.values() if len(v) > 1), default=0)

    last_week = {
        (a.employee_id, a.day.weekday(), a.shift_code)
        for a in problem.history
        if -7 <= day_offset(problem.week_start, a.day) < 0
    }
    this_week = {(a.employee_id, a.day.weekday(), a.shift_code) for a in assignments}
    return {
        "total_hours": sum(s.hours for s in stats),
        "overtime_hours": sum(s.overtime_hours for s in stats),
        "weekend_spread": spread("weekend_shifts"),
        "overnight_spread": spread("overnight_shifts"),
        "unpreferred_shifts": sum(s.unpreferred_shifts for s in stats),
        "changes_from_last_week": len(last_week ^ this_week) if last_week else 0,
    }


def _result(problem, status, assignments, wall, objective=None, explanation=None) -> SolveResult:
    return SolveResult(
        status=status,
        assignments=assignments,
        coverage=coverage_cells(problem, assignments),
        employee_stats=employee_stats(problem, assignments),
        wall_time_seconds=round(wall, 3),
        objective=objective,
        explanation=explanation,
        metrics=schedule_metrics(problem, assignments),
    )


def _relaxed_draft(problem: Problem, options: SolverOptions) -> tuple[Assignment, ...]:
    builder = _Builder(problem, "relaxed")
    solver = cp_model.CpSolver()
    _params(solver, options, options.time_limit_seconds, options.num_workers)
    status = solver.solve(builder.m)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return ()
    return _extract(builder, solver)


def _group_key(g: _Group) -> tuple:
    return (g.kind, g.employee_id, g.day, g.shift_code, g.role)


def _skip_keys(problem: Problem, issues: list[Issue]) -> set[tuple]:
    """Groups already explained by the pre-check; the solver looks past them."""
    keys: set[tuple] = set()
    demand = problem.demand()
    for issue in issues:
        d = day_offset(problem.week_start, issue.day) if issue.day else None
        if issue.kind == "coverage":
            keys.add(("coverage", None, d, issue.shift_code, issue.role))
        elif issue.kind == "day_coverage":
            keys |= {("coverage", None, d, c, r) for (dd, c, r) in demand if dd == d and r == issue.role}
        elif issue.kind == "pin":
            keys |= {
                ("pin", issue.employee_id, day_offset(problem.week_start, p.day), p.shift_code, p.role)
                for p in problem.pins if p.employee_id == issue.employee_id
            }
    return keys


def find_conflicts(
    problem: Problem, options: SolverOptions, skip: set[tuple] = frozenset(),
) -> tuple[list[list[_Group]], bool]:
    """Find up to ``options.max_conflicts`` independent minimal conflicts.

    Each requirement group is guarded by an assumption literal. CP-SAT returns
    a subset of assumptions that is already infeasible; deletion-based
    shrinking then makes it minimal (drop each member in turn; if the rest is
    still infeasible the member was not needed). That conflict's groups are
    then switched off and the search repeats to find the next one.

    Returns (conflicts, complete). ``complete`` is False when the time or
    count budget ran out before the remaining requirements became feasible.
    """
    builder = _Builder(problem, "explain")
    by_index = {lit.Index(): (lit, g) for lit, g in builder.groups}
    solver = cp_model.CpSolver()
    _params(solver, options, options.explain_time_limit_seconds, 1)
    deadline = time.monotonic() + options.explain_time_limit_seconds * 3

    def check(indices: list[int]) -> tuple[str, list[int]]:
        builder.m.clear_assumptions()
        builder.m.add_assumptions([by_index[i][0] for i in indices])
        status = solver.solve(builder.m)
        if status == cp_model.INFEASIBLE:
            return "infeasible", list(solver.sufficient_assumptions_for_infeasibility())
        if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return "feasible", []
        return "unknown", []

    active = [lit.Index() for lit, g in builder.groups if _group_key(g) not in skip]
    conflicts: list[list[_Group]] = []
    iterations = 0
    while True:
        if len(conflicts) >= options.max_conflicts or time.monotonic() > deadline:
            return conflicts, False
        state, core = check(active)
        if state == "feasible":
            return conflicts, True
        if state == "unknown" or not core:
            return conflicts, False
        core = [i for i in core if i in set(active)]
        i = 0
        while i < len(core) and iterations < options.explain_max_iterations and time.monotonic() < deadline:
            iterations += 1
            trial = core[:i] + core[i + 1:]
            state, smaller = check(trial)
            if state == "infeasible":
                keep = set(smaller) & set(trial)
                core = [idx for idx in trial if idx in keep]
            else:
                i += 1
        conflicts.append([by_index[idx][1] for idx in core])
        removed = set(core)
        active = [idx for idx in active if idx not in removed]


def _conflict_from_groups(problem: Problem, groups: list[_Group], supply) -> Conflict:
    order = {"coverage": 0, "pin": 1, "max_hours": 2, "rest": 3, "max_consecutive": 4}
    issues = []
    for g in sorted(groups, key=lambda g: (order.get(g.kind, 9), g.day or 0, g.shift_code or "", g.employee_id or 0)):
        details: tuple[str, ...] = ()
        if g.kind == "coverage" and g.day is not None:
            s = supply[(g.day, g.shift_code, g.role)]
            if s.available:
                details += ("Free and qualified: " + ", ".join(e.name for e in s.available),)
            details += tuple(f"{e.name} {why}" for e, why in s.blocked)
        issues.append(Issue(
            kind=g.kind,
            message=g.message,
            details=details,
            day=problem.days[g.day] if g.day is not None else None,
            shift_code=g.shift_code,
            role=g.role,
            employee_id=g.employee_id,
        ))
    coverage = [g for g in groups if g.kind == "coverage"]
    roles = {g.role for g in coverage}
    capped = [problem.employee(g.employee_id) for g in groups if g.kind == "max_hours"]
    if len(coverage) >= 4 and len(roles) == 1 and capped:
        role = roles.pop()
        hours = sum(g.need * problem.template(g.shift_code).duration_minutes for g in coverage) / 60
        shifts = sum(g.need for g in coverage)
        plural = role_label(role, 2)
        summary = (
            f"{plural[0].upper()}{plural[1:]} can't cover all {shifts} of these shifts "
            f"({hours:g} h). "
            f"{', '.join(e.first_name for e in capped)} can work at most "
            f"{sum(e.max_hours for e in capped)} h combined, and nobody else can take the remaining shifts. "
            f"Changing any one of these {len(issues)} requirements resolves this conflict."
        )
    elif len(issues) == 1:
        summary = f"{issues[0].message}, which can't be met under the other rules."
    else:
        summary = (
            f"These {len(issues)} requirements can't all be met together. "
            "Changing any one of them resolves this conflict."
        )
    return Conflict("solver", summary, tuple(issues))


def explain(problem: Problem, options: SolverOptions, issues: list[Issue]) -> Explanation:
    conflicts = [Conflict("precheck", issue.message, (issue,)) for issue in issues]
    found, complete = find_conflicts(problem, options, _skip_keys(problem, issues))
    supply = compute_supply(problem)
    conflicts += [_conflict_from_groups(problem, g, supply) for g in found]
    n = len(conflicts)
    if n == 0:
        summary = "No valid schedule exists, but the conflict could not be narrowed down within the time limit."
    else:
        summary = f"No valid schedule exists. Found {n} independent conflict{'s' if n != 1 else ''}."
        if not complete:
            summary += " There may be more; fix these and run again."
    return Explanation(summary, tuple(conflicts), complete)


def solve(problem: Problem, options: SolverOptions | None = None) -> SolveResult:
    """Build the best schedule for the week, or explain why none exists."""
    options = options or SolverOptions()
    started = time.monotonic()

    issues = precheck(problem)
    if not issues:
        builder = _Builder(problem, "strict")
        solver = cp_model.CpSolver()
        _params(solver, options, options.time_limit_seconds, options.num_workers)
        status = solver.solve(builder.m)
        if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return _result(
                problem,
                SolveStatus.OPTIMAL if status == cp_model.OPTIMAL else SolveStatus.FEASIBLE,
                _extract(builder, solver),
                time.monotonic() - started,
                objective=solver.objective_value,
            )
        if status != cp_model.INFEASIBLE:
            return _result(
                problem, SolveStatus.UNKNOWN, (), time.monotonic() - started,
                explanation=Explanation(
                    f"No schedule was found within {options.time_limit_seconds:g} s. "
                    "Try a longer time limit or fewer pins.",
                    complete=False,
                ),
            )

    explanation = explain(problem, options, issues)
    draft = _relaxed_draft(problem, options)
    return _result(problem, SolveStatus.INFEASIBLE, draft, time.monotonic() - started, explanation=explanation)
