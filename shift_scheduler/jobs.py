"""Background solve jobs.

The solver can take several seconds, so ``POST /api/solve`` returns a job id
straight away and the work runs on a small thread pool (CP-SAT releases the
GIL while it searches). Job state lives in the database so any API worker can
answer ``GET /api/jobs/{id}``.
"""

from __future__ import annotations

import logging
from concurrent.futures import Executor, Future, ThreadPoolExecutor
from datetime import date

from .db import Database
from .domain import Rules
from .models import SolveJobRow, utcnow
from .repository import load_problem, save_result
from .solver import SolverOptions, solve

log = logging.getLogger(__name__)


class InlineExecutor(Executor):
    """Runs work immediately in the caller's thread (tests, CLI)."""

    def submit(self, fn, /, *args, **kwargs) -> Future:
        fut: Future = Future()
        try:
            fut.set_result(fn(*args, **kwargs))
        except BaseException as exc:  # pragma: no cover - surfaced via job row
            fut.set_exception(exc)
        return fut


class JobRunner:
    def __init__(self, db: Database, executor: Executor | None = None) -> None:
        self.db = db
        self.executor = executor or ThreadPoolExecutor(max_workers=1, thread_name_prefix="solver")

    def submit(self, job_id: str, week_start: date, rules: Rules, options: SolverOptions) -> None:
        self.executor.submit(self._run, job_id, week_start, rules, options)

    def _run(self, job_id: str, week_start: date, rules: Rules, options: SolverOptions) -> None:
        with self.db.sessions() as session:
            job = session.get(SolveJobRow, job_id)
            if job is None:  # pragma: no cover - deleted before it ran
                return
            job.status = "running"
            session.commit()
            try:
                problem = load_problem(session, week_start, rules)
                result = solve(problem, options)
                schedule = save_result(session, problem, result)
                job.status = "done"
                job.schedule_id = schedule.id
            except Exception as exc:
                log.exception("solve job %s failed", job_id)
                session.rollback()
                job = session.get(SolveJobRow, job_id)
                job.status = "failed"
                job.error = f"{type(exc).__name__}: {exc}"
            job.finished_at = utcnow()
            session.commit()

    def shutdown(self) -> None:
        self.executor.shutdown(wait=False, cancel_futures=True)
