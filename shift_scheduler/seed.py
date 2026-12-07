"""Load the demo clinic into the database.

    python -m shift_scheduler.seed            # next Monday + the week after
    python -m shift_scheduler.seed --week 2026-12-07 --reset
"""

from __future__ import annotations

import argparse
from datetime import date, timedelta

from sqlalchemy.orm import Session

from . import models as m
from .config import get_settings
from .db import Database
from .demo import COVERAGE, EMPLOYEES, TEMPLATE_COLORS, TEMPLATES, UNAVAILABILITY, demo_weeks


def next_monday(today: date) -> date:
    return today + timedelta(days=(7 - today.weekday()) % 7)


def seed(session: Session, week1: date) -> None:
    for t in TEMPLATES:
        session.add(m.ShiftTemplateRow(
            code=t.code, name=t.name, start_minute=t.start_minute,
            duration_minutes=t.duration_minutes, color=TEMPLATE_COLORS[t.code],
        ))
    for e in EMPLOYEES:
        session.add(m.EmployeeRow(
            id=e.id, name=e.name, roles=list(e.roles), employment_type=e.employment_type.value,
            min_hours=e.min_hours, max_hours=e.max_hours, preferred_shifts=sorted(e.preferred_shifts),
        ))
    session.flush()
    for c in COVERAGE:
        session.add(m.CoverageRow(shift_code=c.shift_code, role=c.role, count=c.count, weekdays=sorted(c.weekdays)))
    for u in UNAVAILABILITY:
        session.add(m.UnavailabilityRow(
            employee_id=u.employee_id, weekday=u.weekday, start_minute=u.start_minute,
            end_minute=u.end_minute, note=u.note,
        ))
    for week in demo_weeks(week1):
        for t in week.time_off:
            session.add(m.TimeOffRow(
                employee_id=t.employee_id, start_date=t.start_date, end_date=t.end_date,
                status=t.status.value, reason=t.reason,
            ))
        for p in week.pins:
            session.add(m.PinRow(employee_id=p.employee_id, day=p.day, shift_code=p.shift_code, role=p.role))
    session.commit()
    _fix_sequences(session)


def _fix_sequences(session: Session) -> None:
    """Explicit ids were inserted; move PostgreSQL's sequence past them."""
    if session.get_bind().dialect.name == "postgresql":
        from sqlalchemy import text

        session.execute(text(
            "SELECT setval(pg_get_serial_sequence('employees', 'id'), (SELECT MAX(id) FROM employees))"
        ))
        session.commit()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--week", type=date.fromisoformat, help="Monday of the first demo week")
    parser.add_argument("--reset", action="store_true", help="drop and recreate all tables first")
    args = parser.parse_args(argv)
    week1 = args.week or next_monday(date.today())
    if week1.weekday() != 0:
        parser.error("--week must be a Monday")

    db = Database(get_settings().database_url)
    if args.reset:
        db.drop_all()
    db.create_all()
    with db.sessions() as session:
        if session.query(m.EmployeeRow).count():
            parser.error("database already has data; use --reset to start over")
        seed(session, week1)
    print(f"Seeded 14 staff. Week 1 (workable): {week1}. Week 2 (infeasible on purpose): {week1 + timedelta(days=7)}.")


if __name__ == "__main__":
    main()
