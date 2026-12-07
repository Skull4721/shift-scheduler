from __future__ import annotations

import os
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from shift_scheduler.config import Settings
from shift_scheduler.domain import (
    CoverageRequirement,
    Employee,
    EmploymentType,
    Problem,
    Rules,
    ShiftTemplate,
)
from shift_scheduler.jobs import InlineExecutor
from shift_scheduler.main import create_app
from shift_scheduler.solver import SolverOptions

MONDAY = date(2026, 1, 5)
FAST = SolverOptions(time_limit_seconds=5, seed=1, num_workers=1, explain_time_limit_seconds=5)

DAY = ShiftTemplate("DAY", "Day", 7 * 60, 8 * 60)
EVE = ShiftTemplate("EVE", "Evening", 15 * 60, 8 * 60)
NIGHT = ShiftTemplate("NIGHT", "Overnight", 23 * 60, 8 * 60)
TEMPLATES = (DAY, EVE, NIGHT)


def day(i: int) -> date:
    return MONDAY + timedelta(days=i)


def emp(i: int, roles=("tech",), max_hours=48, min_hours=0, kind=EmploymentType.FULL_TIME, prefs=()) -> Employee:
    return Employee(i, f"Person{i} Test", tuple(roles), kind, min_hours, max_hours, frozenset(prefs))


def need(code: str, role: str = "tech", count: int = 1, days=None) -> CoverageRequirement:
    return CoverageRequirement(code, role, count, frozenset(range(7) if days is None else days))


def problem(employees, coverage, rules: Rules | None = None, **kw) -> Problem:
    return Problem(
        week_start=MONDAY,
        employees=tuple(employees),
        templates=TEMPLATES,
        coverage=tuple(coverage),
        rules=rules or Rules(),
        **kw,
    )


@pytest.fixture
def client(tmp_path):
    url = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{tmp_path / 'test.db'}"
    settings = Settings(
        database_url=url, solver_time_limit_seconds=3, solver_workers=1, frontend_dist=str(tmp_path / "none"),
    )
    app = create_app(settings, executor=InlineExecutor())
    app.state.db.drop_all()
    with TestClient(app) as c:
        yield c
    app.state.db.drop_all()


@pytest.fixture
def seeded(client):
    from shift_scheduler.seed import seed

    with client.app.state.db.sessions() as session:
        seed(session, date(2026, 12, 7))
    return client
