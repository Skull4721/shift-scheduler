// Pure helpers for the weekly grid and coverage display. No React, no fetch.
import type { AssignmentRec, CoverageCell, Employee, PinRec, ShiftTemplate, TimeOff } from "../types";

export const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

/** Add days to an ISO date (YYYY-MM-DD) without time-zone drift. */
export function addDays(iso: string, n: number): string {
  const [y, m, d] = iso.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d + n));
  return dt.toISOString().slice(0, 10);
}

export function weekDays(weekStart: string): string[] {
  return Array.from({ length: 7 }, (_, i) => addDays(weekStart, i));
}

/** Monday on or after the given date (matches the seed script). */
export function nextMonday(today: Date): string {
  const utc = new Date(Date.UTC(today.getFullYear(), today.getMonth(), today.getDate()));
  const offset = (8 - utc.getUTCDay()) % 7; // getUTCDay: 0=Sun, 1=Mon
  utc.setUTCDate(utc.getUTCDate() + offset);
  return utc.toISOString().slice(0, 10);
}

export function formatMinutes(m: number): string {
  const mm = ((m % 1440) + 1440) % 1440;
  return `${String(Math.floor(mm / 60)).padStart(2, "0")}:${String(mm % 60).padStart(2, "0")}`;
}

export function shiftTimeLabel(t: Pick<ShiftTemplate, "start_minute" | "duration_minutes">): string {
  const end = t.start_minute + t.duration_minutes;
  return `${formatMinutes(t.start_minute)}–${formatMinutes(end)}${end > 1440 ? " (+1)" : ""}`;
}

/** Black or white text, whichever reads better on the background. */
export function textColorFor(hex: string): string {
  const v = hex.replace("#", "");
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(v.slice(i, i + 2), 16) / 255);
  const lin = (c: number) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
  const lum = 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
  return lum > 0.4 ? "#1d1d1f" : "#ffffff";
}

export interface GridCell {
  day: string;
  assignment?: AssignmentRec;
  pin?: PinRec;
  timeOff?: TimeOff["status"];
}

export interface GridRow {
  employee: Employee;
  cells: GridCell[];
}

export function buildGrid(
  employees: Employee[],
  days: string[],
  assignments: AssignmentRec[],
  pins: PinRec[],
  timeOff: TimeOff[],
): GridRow[] {
  const key = (e: number, d: string) => `${e}|${d}`;
  const byCell = new Map(assignments.map((a) => [key(a.employee_id, a.day), a]));
  const pinByCell = new Map(pins.map((p) => [key(p.employee_id, p.day), p]));
  return employees
    .filter((e) => e.active)
    .map((employee) => ({
      employee,
      cells: days.map((day) => {
        const off = timeOff
          .filter((t) => t.employee_id === employee.id && t.status !== "denied")
          .filter((t) => t.start_date <= day && day <= t.end_date)
          .sort((a) => (a.status === "approved" ? -1 : 1))[0];
        return {
          day,
          assignment: byCell.get(key(employee.id, day)),
          pin: pinByCell.get(key(employee.id, day)),
          timeOff: off?.status,
        };
      }),
    }));
}

export type CoverageStatus = "met" | "short" | "over" | "none";

export interface CoverageSlot {
  day: string;
  items: CoverageCell[];
  status: CoverageStatus;
}

export interface CoverageRow {
  template: ShiftTemplate;
  slots: CoverageSlot[];
}

/** Worst status wins: one short role makes the whole shift short. */
export function combineStatus(items: Pick<CoverageCell, "status" | "required">[]): CoverageStatus {
  const relevant = items.filter((i) => i.required > 0 || i.status === "over");
  if (relevant.length === 0) return "none";
  if (relevant.some((i) => i.status === "short")) return "short";
  if (relevant.some((i) => i.status === "over")) return "over";
  return "met";
}

export function coverageRows(cells: CoverageCell[], templates: ShiftTemplate[], days: string[]): CoverageRow[] {
  return [...templates]
    .sort((a, b) => a.start_minute - b.start_minute)
    .map((template) => ({
      template,
      slots: days.map((day) => {
        const items = cells
          .filter((c) => c.day === day && c.shift_code === template.code)
          .sort((a, b) => a.role.localeCompare(b.role));
        return { day, items, status: combineStatus(items) };
      }),
    }));
}

export function coverageTotals(cells: CoverageCell[]): { required: number; filled: number; shortSlots: number } {
  let required = 0;
  let filled = 0;
  let shortSlots = 0;
  for (const c of cells) {
    required += c.required;
    filled += Math.min(c.assigned, c.required);
    if (c.assigned < c.required) shortSlots += 1;
  }
  return { required, filled, shortSlots };
}
