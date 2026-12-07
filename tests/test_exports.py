import csv
import io
from datetime import UTC, date, datetime

from icalendar import Calendar

from shift_scheduler.exports import ExportRow, _fold, employee_ics, schedule_csv

from .conftest import DAY, NIGHT


def rows():
    return [
        ExportRow(date(2026, 3, 7), NIGHT, 1, "Jordan Kim", "tech"),  # overnight across the DST change
        ExportRow(date(2026, 3, 5), DAY, 1, "Jordan Kim", "tech"),
        ExportRow(date(2026, 3, 5), DAY, 2, "=HYPERLINK(\"x\")", "dvm"),
    ]


def test_csv_sorted_with_header_and_formula_guard():
    data = list(csv.reader(io.StringIO(schedule_csv(rows()))))
    assert data[0] == ["date", "weekday", "shift", "start", "end", "employee", "role", "hours"]
    assert [r[0] for r in data[1:]] == ["2026-03-05", "2026-03-05", "2026-03-07"]
    assert data[1][5].startswith("'=")  # neutralised
    assert data[3][3:5] == ["2026-03-07 23:00", "2026-03-08 07:00"]
    assert data[2][6] == "vet tech" and data[2][7] == "8"


def test_ics_is_valid_and_in_utc():
    text = employee_ics(
        [r for r in rows() if r.employee_id == 1],
        schedule_id=9, calendar_name="Jordan Kim; week, 1", timezone="America/Denver",
        stamp=datetime(2026, 3, 1, 12, tzinfo=UTC), location="Clinic, Main St",
    )
    assert text.endswith("\r\n") and "\n" not in text.replace("\r\n", "")
    cal = Calendar.from_ical(text)
    assert cal["VERSION"] == "2.0" and cal["PRODID"]
    events = list(cal.walk("VEVENT"))
    assert len(events) == 2
    for ev in events:
        for prop in ("UID", "DTSTAMP", "DTSTART", "DTEND", "SUMMARY"):
            assert prop in ev
    day_ev, night_ev = events
    assert day_ev.decoded("DTSTART") == datetime(2026, 3, 5, 14, tzinfo=UTC)  # 07:00 MST
    # 23:00 MST Saturday -> 07:00 MDT Sunday: 7 real hours, UTC handles it.
    assert night_ev.decoded("DTSTART") == datetime(2026, 3, 8, 6, tzinfo=UTC)
    assert night_ev.decoded("DTEND") == datetime(2026, 3, 8, 13, tzinfo=UTC)
    assert str(cal["X-WR-CALNAME"]) == "Jordan Kim; week, 1"
    assert str(day_ev["LOCATION"]) == "Clinic, Main St"
    assert len({str(e["UID"]) for e in events}) == 2


def test_ics_naive_stamp_and_long_line_folding():
    text = employee_ics([], schedule_id=1, calendar_name="x" * 200, timezone="UTC", stamp=datetime(2026, 1, 1))
    assert all(len(line.encode()) <= 75 for line in text.split("\r\n"))
    assert str(Calendar.from_ical(text)["X-WR-CALNAME"]) == "x" * 200
    folded = _fold("SUMMARY:" + "é" * 80)
    assert all(len(part.encode()) <= 75 for part in folded.split("\r\n"))
