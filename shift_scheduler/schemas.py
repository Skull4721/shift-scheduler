"""Pydantic request/response models for the HTTP API."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .domain import EmploymentType, TimeOffStatus

RoleName = Field(min_length=1, max_length=40, pattern=r"^[a-z][a-z0-9_]*$")


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class EmployeeIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    roles: list[str] = Field(min_length=1)
    employment_type: EmploymentType = EmploymentType.FULL_TIME
    min_hours: int = Field(0, ge=0, le=80)
    max_hours: int = Field(40, ge=0, le=80)
    preferred_shifts: list[str] = []
    active: bool = True

    @field_validator("roles")
    @classmethod
    def _roles(cls, v: list[str]) -> list[str]:
        clean = []
        for r in v:
            r = r.strip().lower()
            if not r or not r.replace("_", "").isalnum():
                raise ValueError(f"invalid role {r!r}")
            if r not in clean:
                clean.append(r)
        return clean

    @model_validator(mode="after")
    def _hours(self) -> EmployeeIn:
        if self.min_hours > self.max_hours:
            raise ValueError("min_hours cannot exceed max_hours")
        return self


class EmployeeOut(EmployeeIn, _Out):
    id: int


class ShiftTemplateIn(BaseModel):
    code: str = Field(min_length=1, max_length=20, pattern=r"^[A-Z0-9_]+$")
    name: str = Field(min_length=1, max_length=60)
    start_minute: int = Field(ge=0, lt=1440)
    duration_minutes: int = Field(gt=0, le=16 * 60)
    color: str = Field("#888888", pattern=r"^#[0-9a-fA-F]{6}$")


class ShiftTemplateOut(ShiftTemplateIn, _Out):
    id: int


class CoverageIn(BaseModel):
    shift_code: str
    role: str = RoleName
    count: int = Field(ge=1, le=50)
    weekdays: list[int] = Field(default_factory=lambda: list(range(7)), min_length=1)

    @field_validator("weekdays")
    @classmethod
    def _days(cls, v: list[int]) -> list[int]:
        if any(d < 0 or d > 6 for d in v):
            raise ValueError("weekdays are 0 (Monday) to 6 (Sunday)")
        return sorted(set(v))


class CoverageOut(CoverageIn, _Out):
    id: int


class UnavailabilityIn(BaseModel):
    employee_id: int
    weekday: int = Field(ge=0, le=6)
    start_minute: int = Field(0, ge=0, lt=1440)
    end_minute: int = Field(1440, gt=0, le=1440)
    note: str = Field("", max_length=200)

    @model_validator(mode="after")
    def _order(self) -> UnavailabilityIn:
        if self.end_minute <= self.start_minute:
            raise ValueError("end_minute must be after start_minute")
        return self


class UnavailabilityOut(UnavailabilityIn, _Out):
    id: int


class TimeOffIn(BaseModel):
    employee_id: int
    start_date: date
    end_date: date
    status: TimeOffStatus = TimeOffStatus.PENDING
    reason: str = Field("", max_length=200)

    @model_validator(mode="after")
    def _order(self) -> TimeOffIn:
        if self.end_date < self.start_date:
            raise ValueError("end_date must not be before start_date")
        if (self.end_date - self.start_date).days > 60:
            raise ValueError("time off longer than 60 days should be handled as leave")
        return self


class TimeOffOut(TimeOffIn, _Out):
    id: int


class TimeOffStatusIn(BaseModel):
    status: TimeOffStatus


class PinIn(BaseModel):
    employee_id: int
    day: date
    shift_code: str
    role: str | None = None


class PinOut(PinIn, _Out):
    id: int


class WeightsIn(BaseModel):
    weekend_fairness: int = Field(30, ge=0, le=1000)
    overnight_fairness: int = Field(30, ge=0, le=1000)
    preference: int = Field(10, ge=0, le=1000)
    overtime_per_hour: int = Field(8, ge=0, le=1000)
    stability: int = Field(4, ge=0, le=1000)
    pending_time_off: int = Field(40, ge=0, le=1000)
    min_hours_per_hour: int = Field(6, ge=0, le=1000)
    overstaffing: int = Field(25, ge=0, le=1000)


class RulesIn(BaseModel):
    min_rest_hours: float = Field(10, ge=0, le=24)
    max_consecutive_days: int = Field(5, ge=1, le=7)
    overtime_after_hours: int = Field(40, ge=0, le=80)
    weights: WeightsIn = WeightsIn()


class SolveRequest(BaseModel):
    week_start: date
    time_limit_seconds: float | None = Field(None, gt=0, le=120)
    seed: int | None = Field(None, ge=0)
    rules: RulesIn = RulesIn()

    @field_validator("week_start")
    @classmethod
    def _monday(cls, v: date) -> date:
        if v.weekday() != 0:
            raise ValueError("week_start must be a Monday")
        return v


class JobOut(_Out):
    id: str
    week_start: date
    status: Literal["queued", "running", "done", "failed"]
    schedule_id: int | None
    error: str | None
    created_at: datetime
    finished_at: datetime | None


class AssignmentOut(BaseModel):
    employee_id: int
    day: date
    shift_code: str
    role: str
    pinned: bool


class CoverageCellOut(BaseModel):
    day: date
    shift_code: str
    role: str
    required: int
    assigned: int
    status: Literal["met", "short", "over"]


class EmployeeStatsOut(BaseModel):
    employee_id: int
    shifts: int
    hours: float
    weekend_shifts: int
    overnight_shifts: int
    overtime_hours: float


class IssueOut(BaseModel):
    kind: str
    message: str
    details: list[str] = []
    day: date | None = None
    shift_code: str | None = None
    role: str | None = None
    employee_id: int | None = None


class ConflictOut(BaseModel):
    source: str
    summary: str
    issues: list[IssueOut]


class ExplanationOut(BaseModel):
    summary: str
    complete: bool = True
    conflicts: list[ConflictOut] = []


class ScheduleSummary(_Out):
    id: int
    week_start: date
    state: str
    solver_status: str
    created_at: datetime
    published_at: datetime | None


class ScheduleOut(ScheduleSummary):
    wall_time_seconds: float
    metrics: dict[str, float]
    explanation: ExplanationOut | None
    assignments: list[AssignmentOut]
    coverage: list[CoverageCellOut]
    employee_stats: list[EmployeeStatsOut]


class PrecheckOut(BaseModel):
    week_start: date
    ok: bool
    issues: list[IssueOut]
