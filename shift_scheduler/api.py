"""HTTP endpoints. Thin layer: validate input, load data, call pure logic."""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import models as m
from . import schemas as s
from .config import Settings
from .domain import WEEKDAY_NAMES, Assignment, role_label
from .exports import ExportRow, employee_ics, schedule_csv
from .precheck import precheck
from .repository import load_problem, rules_from_dict
from .solver import SolverOptions, coverage_cells, employee_stats
from .validate import validate

router = APIRouter(prefix="/api")


def get_session(request: Request):
    yield from request.app.state.db.session()


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


DB = Annotated[Session, Depends(get_session)]


def _monday(week_start: date) -> date:
    if week_start.weekday() != 0:
        raise HTTPException(422, "week_start must be a Monday")
    return week_start


def _get(session: Session, model, obj_id):
    obj = session.get(model, obj_id)
    if obj is None:
        raise HTTPException(404, f"{model.__tablename__[:-1].replace('_', ' ')} {obj_id} not found")
    return obj


def _commit(session: Session) -> None:
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(409, "conflicts with existing data (duplicate or unknown reference)") from exc


def _create(session: Session, model, body: BaseModel):
    obj = model(**body.model_dump(mode="python"))
    session.add(obj)
    _commit(session)
    session.refresh(obj)
    return obj


def _update(session: Session, obj, body: BaseModel):
    for k, v in body.model_dump(mode="python").items():
        setattr(obj, k, v)
    _commit(session)
    return obj


def _delete(session: Session, model, obj_id) -> Response:
    session.delete(_get(session, model, obj_id))
    _commit(session)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _require_employee(session: Session, employee_id: int) -> m.EmployeeRow:
    emp = session.get(m.EmployeeRow, employee_id)
    if emp is None:
        raise HTTPException(422, f"employee {employee_id} does not exist")
    return emp


def _require_template(session: Session, code: str) -> None:
    if session.scalar(select(m.ShiftTemplateRow).where(m.ShiftTemplateRow.code == code)) is None:
        raise HTTPException(422, f"shift template {code!r} does not exist")


# -- reference data -------------------------------------------------------

@router.get("/health")
def health(session: DB) -> dict:
    session.execute(select(1))
    return {"status": "ok"}


@router.get("/employees", response_model=list[s.EmployeeOut])
def list_employees(session: DB):
    return session.scalars(select(m.EmployeeRow).order_by(m.EmployeeRow.id)).all()


@router.post("/employees", response_model=s.EmployeeOut, status_code=201)
def create_employee(body: s.EmployeeIn, session: DB):
    return _create(session, m.EmployeeRow, body)


@router.put("/employees/{employee_id}", response_model=s.EmployeeOut)
def update_employee(employee_id: int, body: s.EmployeeIn, session: DB):
    return _update(session, _get(session, m.EmployeeRow, employee_id), body)


@router.delete("/employees/{employee_id}", status_code=204)
def delete_employee(employee_id: int, session: DB):
    return _delete(session, m.EmployeeRow, employee_id)


@router.get("/shift-templates", response_model=list[s.ShiftTemplateOut])
def list_templates(session: DB):
    return session.scalars(select(m.ShiftTemplateRow).order_by(m.ShiftTemplateRow.start_minute)).all()


@router.post("/shift-templates", response_model=s.ShiftTemplateOut, status_code=201)
def create_template(body: s.ShiftTemplateIn, session: DB):
    return _create(session, m.ShiftTemplateRow, body)


@router.delete("/shift-templates/{template_id}", status_code=204)
def delete_template(template_id: int, session: DB):
    return _delete(session, m.ShiftTemplateRow, template_id)


@router.get("/coverage", response_model=list[s.CoverageOut])
def list_coverage(session: DB):
    return session.scalars(select(m.CoverageRow).order_by(m.CoverageRow.id)).all()


@router.post("/coverage", response_model=s.CoverageOut, status_code=201)
def create_coverage(body: s.CoverageIn, session: DB):
    _require_template(session, body.shift_code)
    return _create(session, m.CoverageRow, body)


@router.delete("/coverage/{coverage_id}", status_code=204)
def delete_coverage(coverage_id: int, session: DB):
    return _delete(session, m.CoverageRow, coverage_id)


@router.get("/unavailability", response_model=list[s.UnavailabilityOut])
def list_unavailability(session: DB):
    return session.scalars(select(m.UnavailabilityRow).order_by(m.UnavailabilityRow.id)).all()


@router.post("/unavailability", response_model=s.UnavailabilityOut, status_code=201)
def create_unavailability(body: s.UnavailabilityIn, session: DB):
    _require_employee(session, body.employee_id)
    return _create(session, m.UnavailabilityRow, body)


@router.delete("/unavailability/{row_id}", status_code=204)
def delete_unavailability(row_id: int, session: DB):
    return _delete(session, m.UnavailabilityRow, row_id)


@router.get("/time-off", response_model=list[s.TimeOffOut])
def list_time_off(session: DB, week_start: date | None = None):
    q = select(m.TimeOffRow).order_by(m.TimeOffRow.start_date, m.TimeOffRow.id)
    if week_start:
        q = q.where(m.TimeOffRow.end_date >= week_start, m.TimeOffRow.start_date <= week_start + timedelta(days=6))
    return session.scalars(q).all()


@router.post("/time-off", response_model=s.TimeOffOut, status_code=201)
def create_time_off(body: s.TimeOffIn, session: DB):
    _require_employee(session, body.employee_id)
    return _create(session, m.TimeOffRow, body)


@router.patch("/time-off/{row_id}", response_model=s.TimeOffOut)
def set_time_off_status(row_id: int, body: s.TimeOffStatusIn, session: DB):
    return _update(session, _get(session, m.TimeOffRow, row_id), body)


@router.delete("/time-off/{row_id}", status_code=204)
def delete_time_off(row_id: int, session: DB):
    return _delete(session, m.TimeOffRow, row_id)


@router.get("/pins", response_model=list[s.PinOut])
def list_pins(session: DB, week_start: Annotated[date, Query()]):
    week_start = _monday(week_start)
    return session.scalars(
        select(m.PinRow)
        .where(m.PinRow.day >= week_start, m.PinRow.day < week_start + timedelta(days=7))
        .order_by(m.PinRow.day, m.PinRow.id)
    ).all()


@router.post("/pins", response_model=s.PinOut, status_code=201)
def create_pin(body: s.PinIn, session: DB):
    emp = _require_employee(session, body.employee_id)
    _require_template(session, body.shift_code)
    if body.role is not None and body.role not in emp.roles:
        raise HTTPException(422, f"{emp.name} is not qualified as {role_label(body.role)}")
    # One pin per person per day: replace any existing pin that day.
    for old in session.scalars(select(m.PinRow).where(m.PinRow.employee_id == emp.id, m.PinRow.day == body.day)):
        session.delete(old)
    session.flush()
    return _create(session, m.PinRow, body)


@router.delete("/pins/{pin_id}", status_code=204)
def delete_pin(pin_id: int, session: DB):
    return _delete(session, m.PinRow, pin_id)


# -- solving --------------------------------------------------------------

@router.get("/weeks/{week_start}/precheck", response_model=s.PrecheckOut)
def week_precheck(week_start: date, session: DB):
    problem = load_problem(session, _monday(week_start))
    issues = precheck(problem)
    return s.PrecheckOut(
        week_start=week_start,
        ok=not issues,
        issues=[s.IssueOut(**{**i.__dict__, "details": list(i.details)}) for i in issues],
    )


@router.post("/solve", response_model=s.JobOut, status_code=202)
def start_solve(body: s.SolveRequest, request: Request, session: DB):
    settings: Settings = request.app.state.settings
    active = session.scalar(
        select(m.SolveJobRow).where(
            m.SolveJobRow.week_start == body.week_start, m.SolveJobRow.status.in_(("queued", "running"))
        )
    )
    if active is not None:
        return active  # don't stack duplicate solves for the same week
    job = m.SolveJobRow(week_start=body.week_start)
    session.add(job)
    session.commit()
    session.refresh(job)
    options = SolverOptions(
        time_limit_seconds=body.time_limit_seconds or settings.solver_time_limit_seconds,
        seed=body.seed if body.seed is not None else settings.solver_seed,
        num_workers=settings.solver_workers,
    )
    request.app.state.jobs.submit(job.id, body.week_start, rules_from_dict(body.rules.model_dump()), options)
    session.refresh(job)
    return job


@router.get("/jobs/{job_id}", response_model=s.JobOut)
def get_job(job_id: str, session: DB):
    return _get(session, m.SolveJobRow, job_id)


# -- schedules ------------------------------------------------------------

@router.get("/schedules", response_model=list[s.ScheduleSummary])
def list_schedules(session: DB, week_start: date | None = None):
    q = select(m.ScheduleRow).order_by(m.ScheduleRow.id.desc())
    if week_start:
        q = q.where(m.ScheduleRow.week_start == week_start)
    return session.scalars(q.limit(50)).all()


def _schedule_parts(session: Session, row: m.ScheduleRow):
    problem = load_problem(session, row.week_start, rules_from_dict(row.rules))
    assignments = tuple(Assignment(a.employee_id, a.day, a.shift_code, a.role) for a in row.assignments)
    return problem, assignments


@router.get("/schedules/{schedule_id}", response_model=s.ScheduleOut)
def get_schedule(schedule_id: int, session: DB):
    row = _get(session, m.ScheduleRow, schedule_id)
    problem, assignments = _schedule_parts(session, row)
    pins = {(p.employee_id, p.day, p.shift_code) for p in problem.pins}
    known = {e.id for e in problem.employees}
    return s.ScheduleOut(
        id=row.id,
        week_start=row.week_start,
        state=row.state,
        solver_status=row.solver_status,
        created_at=row.created_at,
        published_at=row.published_at,
        wall_time_seconds=row.wall_time_seconds,
        metrics=row.metrics or {},
        explanation=row.explanation,
        assignments=[
            s.AssignmentOut(**a.__dict__, pinned=(a.employee_id, a.day, a.shift_code) in pins)
            for a in assignments if a.employee_id in known
        ],
        coverage=[
            s.CoverageCellOut(
                **c.__dict__,
                status="short" if c.assigned < c.required else "over" if c.assigned > c.required else "met",
            )
            for c in coverage_cells(problem, assignments)
        ],
        employee_stats=[
            s.EmployeeStatsOut(**{k: v for k, v in st.__dict__.items() if k != "unpreferred_shifts"})
            for st in employee_stats(problem, assignments)
        ],
    )


@router.post("/schedules/{schedule_id}/publish", response_model=s.ScheduleSummary)
def publish_schedule(schedule_id: int, session: DB):
    row = _get(session, m.ScheduleRow, schedule_id)
    if row.state == "published":
        return row
    if row.solver_status not in ("optimal", "feasible"):
        raise HTTPException(409, "This draft has coverage gaps; fix the conflicts and solve again before publishing.")
    problem, assignments = _schedule_parts(session, row)
    violations = validate(problem, assignments)
    if violations:
        raise HTTPException(
            409,
            {"message": "The data changed since this schedule was built. Solve again.",
             "violations": [v.message for v in violations[:20]]},
        )
    for old in session.scalars(
        select(m.ScheduleRow).where(m.ScheduleRow.week_start == row.week_start, m.ScheduleRow.state == "published")
    ):
        old.state = "superseded"
    row.state = "published"
    row.published_at = m.utcnow()
    _commit(session)
    return row


def _export_rows(session: Session, row: m.ScheduleRow, employee_id: int | None = None) -> list[ExportRow]:
    templates = {t.code: t for t in load_problem(session, row.week_start).templates}
    names = {e.id: e.name for e in session.scalars(select(m.EmployeeRow))}
    return [
        ExportRow(a.day, templates[a.shift_code], a.employee_id, names.get(a.employee_id, f"#{a.employee_id}"), a.role)
        for a in row.assignments
        if a.shift_code in templates and (employee_id is None or a.employee_id == employee_id)
    ]


@router.get("/schedules/{schedule_id}/export.csv")
def export_csv(schedule_id: int, session: DB):
    row = _get(session, m.ScheduleRow, schedule_id)
    body = schedule_csv(_export_rows(session, row))
    return Response(
        body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="schedule-{row.week_start}.csv"'},
    )


@router.get("/schedules/{schedule_id}/employees/{employee_id}.ics")
def export_ics(schedule_id: int, employee_id: int, session: DB, settings: Annotated[Settings, Depends(get_settings)]):
    row = _get(session, m.ScheduleRow, schedule_id)
    emp = _get(session, m.EmployeeRow, employee_id)
    body = employee_ics(
        _export_rows(session, row, employee_id),
        schedule_id=row.id,
        calendar_name=f"{emp.name} shifts, week of {row.week_start}",
        timezone=settings.timezone,
        stamp=row.published_at or row.created_at,
    )
    slug = re.sub(r"[^a-z0-9]+", "-", emp.name.lower()).strip("-") or "employee"
    return Response(
        body,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{slug}-{row.week_start}.ics"'},
    )


@router.get("/meta")
def meta(session: DB) -> dict:
    roles = sorted({r for e in session.scalars(select(m.EmployeeRow)) for r in e.roles})
    return {
        "weekdays": list(WEEKDAY_NAMES),
        "roles": [{"code": r, "label": role_label(r), "plural": role_label(r, 2)} for r in roles],
    }
