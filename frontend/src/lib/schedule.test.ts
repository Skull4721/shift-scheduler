import { describe, expect, it } from "vitest";
import type { CoverageCell, Employee, ShiftTemplate } from "../types";
import {
  addDays,
  buildGrid,
  combineStatus,
  coverageRows,
  coverageTotals,
  nextMonday,
  shiftTimeLabel,
  textColorFor,
  weekDays,
} from "./schedule";

const emp = (id: number, active = true): Employee => ({
  id,
  name: `E${id}`,
  roles: ["tech"],
  employment_type: "full_time",
  min_hours: 0,
  max_hours: 40,
  preferred_shifts: [],
  active,
});

const tpl = (code: string, start: number, color = "#5b4b8a"): ShiftTemplate => ({
  id: start,
  code,
  name: code,
  start_minute: start,
  duration_minutes: 720,
  color,
});

const cell = (day: string, shift_code: string, role: string, required: number, assigned: number): CoverageCell => ({
  day,
  shift_code,
  role,
  required,
  assigned,
  status: assigned < required ? "short" : assigned > required ? "over" : "met",
});

describe("dates", () => {
  it("adds days across month and year ends", () => {
    expect(addDays("2026-12-28", 7)).toBe("2027-01-04");
    expect(addDays("2028-02-28", 1)).toBe("2028-02-29");
    expect(weekDays("2026-12-07")).toHaveLength(7);
    expect(weekDays("2026-12-07")[6]).toBe("2026-12-13");
  });

  it("finds the next Monday, or today if it is Monday", () => {
    expect(nextMonday(new Date(2026, 11, 5))).toBe("2026-12-07"); // Saturday
    expect(nextMonday(new Date(2026, 11, 7))).toBe("2026-12-07"); // Monday
    expect(nextMonday(new Date(2026, 11, 8))).toBe("2026-12-14"); // Tuesday
  });
});

describe("shift labels and colors", () => {
  it("marks shifts that end the next day", () => {
    expect(shiftTimeLabel({ start_minute: 1140, duration_minutes: 720 })).toBe("19:00–07:00 (+1)");
    expect(shiftTimeLabel({ start_minute: 420, duration_minutes: 720 })).toBe("07:00–19:00");
  });

  it("picks readable text colors", () => {
    expect(textColorFor("#f2c14e")).toBe("#1d1d1f");
    expect(textColorFor("#5b4b8a")).toBe("#ffffff");
  });
});

describe("buildGrid", () => {
  it("places assignments, pins and time off in the right cells", () => {
    const days = weekDays("2026-12-07");
    const rows = buildGrid(
      [emp(1), emp(2), emp(3, false)],
      days,
      [{ employee_id: 1, day: "2026-12-08", shift_code: "DAY", role: "tech", pinned: false }],
      [{ id: 1, employee_id: 2, day: "2026-12-07", shift_code: "NIGHT", role: null }],
      [
        { id: 1, employee_id: 2, start_date: "2026-12-10", end_date: "2026-12-11", status: "approved", reason: "" },
        { id: 2, employee_id: 1, start_date: "2026-12-13", end_date: "2026-12-13", status: "denied", reason: "" },
      ],
    );
    expect(rows.map((r) => r.employee.id)).toEqual([1, 2]); // inactive hidden
    expect(rows[0].cells[1].assignment?.shift_code).toBe("DAY");
    expect(rows[0].cells[0].assignment).toBeUndefined();
    expect(rows[1].cells[0].pin?.shift_code).toBe("NIGHT");
    expect(rows[1].cells.map((c) => c.timeOff ?? "-")).toEqual(["-", "-", "-", "approved", "approved", "-", "-"]);
    expect(rows[0].cells[6].timeOff).toBeUndefined(); // denied requests are ignored
  });
});

describe("coverage", () => {
  it("worst status wins for a shift", () => {
    expect(combineStatus([])).toBe("none");
    expect(combineStatus([{ status: "met", required: 1 }, { status: "short", required: 2 }])).toBe("short");
    expect(combineStatus([{ status: "met", required: 1 }, { status: "over", required: 0 }])).toBe("over");
    expect(combineStatus([{ status: "met", required: 1 }])).toBe("met");
  });

  it("groups cells by shift (sorted by start time) and day", () => {
    const days = weekDays("2026-12-07");
    const cells = [
      cell("2026-12-07", "NIGHT", "tech", 2, 1),
      cell("2026-12-07", "NIGHT", "dvm", 1, 1),
      cell("2026-12-07", "DAY", "tech", 1, 1),
    ];
    const rows = coverageRows(cells, [tpl("NIGHT", 1140), tpl("DAY", 420)], days);
    expect(rows.map((r) => r.template.code)).toEqual(["DAY", "NIGHT"]);
    expect(rows[1].slots[0].items.map((i) => i.role)).toEqual(["dvm", "tech"]);
    expect(rows[1].slots[0].status).toBe("short");
    expect(rows[0].slots[0].status).toBe("met");
    expect(rows[0].slots[1].status).toBe("none");
    expect(coverageTotals(cells)).toEqual({ required: 4, filled: 3, shortSlots: 1 });
  });
});
