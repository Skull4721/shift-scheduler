"""Translate between database rows and pure domain objects."""

from __future__ import annotations

from dataclasses import asdict
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from .domain import (
    Assignment,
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
    Weights,
)
from .precheck import Issue
from .solver import Explanation, SolveResult


def rules_from_dict(data: dict | None) -> Rules:
    data = dict(data or {})
    weights = Weights(**data.pop("weights", {}) or {})
    return Rules(weights=weights, **data)


def rules_to_dict(rules: Rules) -> dict:
    return asdict(rules)


def employee_to_domain(row: m.EmployeeRow) -> Employee:
    return Employee(
        id=row.id,
        name=row.name,
        roles=tuple(row.roles),
        employment_type=EmploymentType(row.employment_type),
        min_hours=row.min_hours,
        max_hours=row.max_hours,
        preferred_shifts=frozenset(row.preferred_shifts or []),
    )


def template_to_domain(row: m.ShiftTemplateRow) -> ShiftTemplate:
    return ShiftTemplate(row.code, row.name, row.start_minute, row.duration_minutes)


def history_for(session: Session, week_start: date) -> tuple[Assignment, ...]:
    """Assignments from the published schedule of the previous week."""
    prev = session.scalars(
        select(m.ScheduleRow)
        .where(m.ScheduleRow.week_start == week_start - timedelta(days=7), m.ScheduleRow.state == "published")
        .order_by(m.ScheduleRow.id.desc())
    ).first()
    if prev is None:
        return ()
    return tuple(Assignment(a.employee_id, a.day, a.shift_code, a.role) for a in prev.assignments)


def load_problem(session: Session, week_start: date, rules: Rules | None = None) -> Problem:
    week_end = week_start + timedelta(days=7)
    employees = session.scalars(select(m.EmployeeRow).where(m.EmployeeRow.active).order_by(m.EmployeeRow.id)).all()
    ids = {e.id for e in employees}
    templates = session.scalars(select(m.ShiftTemplateRow).order_by(m.ShiftTemplateRow.start_minute)).all()
    coverage = session.scalars(select(m.CoverageRow)).all()
    unavailability = session.scalars(select(m.UnavailabilityRow)).all()
    # A day either side so shifts crossing midnight at the week edges are checked.
    time_off = session.scalars(
        select(m.TimeOffRow).where(
            m.TimeOffRow.end_date >= week_start - timedelta(days=1),
            m.TimeOffRow.start_date <= week_end,
        )
    ).all()
    pins = session.scalars(
        select(m.PinRow).where(m.PinRow.day >= week_start, m.PinRow.day < week_end)
    ).all()
    return Problem(
        week_start=week_start,
        employees=tuple(employee_to_domain(e) for e in employees),
        templates=tuple(template_to_domain(t) for t in templates),
        coverage=tuple(CoverageRequirement(c.shift_code, c.role, c.count, frozenset(c.weekdays)) for c in coverage),
        unavailability=tuple(
            Unavailability(u.employee_id, u.weekday, u.start_minute, u.end_minute, u.note)
            for u in unavailability if u.employee_id in ids
        ),
        time_off=tuple(
            TimeOff(t.employee_id, t.start_date, t.end_date, TimeOffStatus(t.status), t.reason)
            for t in time_off if t.employee_id in ids
        ),
        pins=tuple(Pin(p.employee_id, p.day, p.shift_code, p.role) for p in pins if p.employee_id in ids),
        history=tuple(a for a in history_for(session, week_start) if a.employee_id in ids),
        rules=rules or Rules(),
    )


def _issue_dict(issue: Issue) -> dict:
    return {
        "kind": issue.kind,
        "message": issue.message,
        "details": list(issue.details),
        "day": issue.day.isoformat() if issue.day else None,
        "shift_code": issue.shift_code,
        "role": issue.role,
        "employee_id": issue.employee_id,
    }


def explanation_to_dict(e: Explanation | None) -> dict | None:
    if e is None:
        return None
    return {
        "summary": e.summary,
        "complete": e.complete,
        "conflicts": [
            {"source": c.source, "summary": c.summary, "issues": [_issue_dict(i) for i in c.issues]}
            for c in e.conflicts
        ],
    }


def save_result(session: Session, problem: Problem, result: SolveResult) -> m.ScheduleRow:
    row = m.ScheduleRow(
        week_start=problem.week_start,
        state="draft",
        solver_status=result.status.value,
        objective=result.objective,
        wall_time_seconds=result.wall_time_seconds,
        metrics=dict(result.metrics),
        rules=rules_to_dict(problem.rules),
        explanation=explanation_to_dict(result.explanation),
    )
    row.assignments = [
        m.AssignmentRow(employee_id=a.employee_id, day=a.day, shift_code=a.shift_code, role=a.role)
        for a in result.assignments
    ]
    session.add(row)
    session.flush()
    return row
