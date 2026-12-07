"""CSV and iCalendar (.ics) export. Pure functions: data in, text out."""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .domain import WEEKDAY_NAMES, ShiftTemplate, role_label


@dataclass(frozen=True)
class ExportRow:
    day: date
    template: ShiftTemplate
    employee_id: int
    employee_name: str
    role: str


def _local_bounds(day: date, template: ShiftTemplate) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time()) + timedelta(minutes=template.start_minute)
    return start, start + timedelta(minutes=template.duration_minutes)


def _safe_cell(value: str) -> str:
    """Stop spreadsheet formula injection from names typed into the app."""
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


def schedule_csv(rows: Iterable[ExportRow]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(["date", "weekday", "shift", "start", "end", "employee", "role", "hours"])
    for r in sorted(rows, key=lambda r: (r.day, r.template.start_minute, r.role, r.employee_name)):
        start, end = _local_bounds(r.day, r.template)
        writer.writerow([
            r.day.isoformat(),
            WEEKDAY_NAMES[r.day.weekday()],
            r.template.name,
            start.strftime("%Y-%m-%d %H:%M"),
            end.strftime("%Y-%m-%d %H:%M"),
            _safe_cell(r.employee_name),
            role_label(r.role),
            f"{r.template.hours:g}",
        ])
    return out.getvalue()


def _escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
        .replace("\r\n", "\\n").replace("\n", "\\n")
    )


def _fold(line: str) -> str:
    """RFC 5545 3.1: lines longer than 75 octets are folded with CRLF + space."""
    raw = line.encode("utf-8")
    if len(raw) <= 75:
        return line
    parts, current = [], b""
    for ch in line:
        b = ch.encode("utf-8")
        limit = 75 if not parts else 74
        if len(current) + len(b) > limit:
            parts.append(current.decode("utf-8"))
            current = b""
        current += b
    parts.append(current.decode("utf-8"))
    return "\r\n ".join(parts)


def _utc(dt: datetime, tz: ZoneInfo) -> str:
    return dt.replace(tzinfo=tz).astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def employee_ics(
    rows: Iterable[ExportRow],
    *,
    schedule_id: int,
    calendar_name: str,
    timezone: str,
    stamp: datetime,
    location: str = "",
) -> str:
    """One VCALENDAR with a VEVENT per shift. Times are written in UTC
    (converted from the clinic's local zone, so DST is handled)."""
    tz = ZoneInfo(timezone)
    if stamp.tzinfo is None:  # SQLite drops tzinfo; stored values are UTC
        stamp = stamp.replace(tzinfo=UTC)
    dtstamp = stamp.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//shift-scheduler//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{_escape(calendar_name)}",
    ]
    for r in sorted(rows, key=lambda r: (r.day, r.template.start_minute)):
        start, end = _local_bounds(r.day, r.template)
        lines += [
            "BEGIN:VEVENT",
            f"UID:{schedule_id}-{r.employee_id}-{r.day.isoformat()}-{r.template.code}@shift-scheduler",
            f"DTSTAMP:{dtstamp}",
            f"DTSTART:{_utc(start, tz)}",
            f"DTEND:{_utc(end, tz)}",
            f"SUMMARY:{_escape(f'{r.template.name} shift ({role_label(r.role)})')}",
        ]
        if location:
            lines.append(f"LOCATION:{_escape(location)}")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(line) for line in lines) + "\r\n"
