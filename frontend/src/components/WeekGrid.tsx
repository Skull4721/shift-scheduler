import { useState } from "react";
import type { EmployeeStats, PinRec, RoleMeta, ShiftTemplate } from "../types";
import { type GridCell, type GridRow, WEEKDAYS, shiftTimeLabel, textColorFor } from "../lib/schedule";

interface Props {
  rows: GridRow[];
  days: string[];
  templates: ShiftTemplate[];
  stats: Map<number, EmployeeStats>;
  roles: Map<string, RoleMeta>;
  highlight: Set<string>; // "employeeId|day" or "employeeId|*"
  onPin: (pin: Omit<PinRec, "id">) => void;
  onUnpin: (pin: PinRec) => void;
}

const ROLE_SHORT: Record<string, string> = { dvm: "DVM", tech: "Tech", reception: "Front" };

export function WeekGrid({ rows, days, templates, stats, roles, highlight, onPin, onUnpin }: Props) {
  const [open, setOpen] = useState<string | null>(null);
  const byCode = new Map(templates.map((t) => [t.code, t]));

  function renderCell(row: GridRow, cell: GridCell) {
    const id = `${row.employee.id}|${cell.day}`;
    const a = cell.assignment;
    const t = a ? byCode.get(a.shift_code) : undefined;
    const pinnedTemplate = cell.pin ? byCode.get(cell.pin.shift_code) : undefined;
    const classes = ["cell"];
    if (cell.timeOff) classes.push(`off-${cell.timeOff}`);
    if (highlight.has(id) || highlight.has(`${row.employee.id}|*`)) classes.push("flagged");
    return (
      <td key={cell.day} className={classes.join(" ")}>
        <button
          type="button"
          className="cell-btn"
          aria-label={`${row.employee.name} on ${cell.day}`}
          onClick={() => setOpen(open === id ? null : id)}
        >
          {a && t ? (
            <span className="chip" style={{ background: t.color, color: textColorFor(t.color) }}>
              {t.name}
              <small>{ROLE_SHORT[a.role] ?? roles.get(a.role)?.label ?? a.role}</small>
              {cell.pin && <span className="pin-mark" title="Pinned by manager">PIN</span>}
            </span>
          ) : pinnedTemplate ? (
            <span className="chip ghost" style={{ borderColor: pinnedTemplate.color }}>
              {pinnedTemplate.name}
              <span className="pin-mark" title="Pinned, not yet scheduled">PIN</span>
            </span>
          ) : cell.timeOff ? (
            <span className="off-label">{cell.timeOff === "approved" ? "Time off" : "Requested off"}</span>
          ) : (
            <span className="empty">·</span>
          )}
        </button>
        {open === id && (
          <div className="pin-menu" role="menu">
            <div className="pin-menu-title">Pin {row.employee.name.split(" ")[0]}</div>
            {templates.map((tpl) =>
              row.employee.roles.map((role) => (
                <button
                  key={`${tpl.code}-${role}`}
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setOpen(null);
                    onPin({ employee_id: row.employee.id, day: cell.day, shift_code: tpl.code, role });
                  }}
                >
                  <span className="swatch" style={{ background: tpl.color }} />
                  {tpl.name} <span className="muted">{shiftTimeLabel(tpl)}</span>
                  {row.employee.roles.length > 1 && <span className="muted"> as {roles.get(role)?.label ?? role}</span>}
                </button>
              )),
            )}
            {cell.pin && (
              <button
                type="button"
                role="menuitem"
                className="danger"
                onClick={() => {
                  setOpen(null);
                  onUnpin(cell.pin!);
                }}
              >
                Remove pin
              </button>
            )}
          </div>
        )}
      </td>
    );
  }

  return (
    <table className="grid">
      <thead>
        <tr>
          <th className="name-col">Staff</th>
          {days.map((d, i) => (
            <th key={d} className={i >= 5 ? "weekend" : undefined}>
              {WEEKDAYS[i]}
              <span className="date">{d.slice(5).replace("-", "/")}</span>
            </th>
          ))}
          <th className="num">Hours</th>
          <th className="num" title="Weekend shifts">Wknd</th>
          <th className="num" title="Overnight shifts">Nights</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => {
          const s = stats.get(row.employee.id);
          const over = s && s.hours > row.employee.max_hours;
          return (
            <tr key={row.employee.id}>
              <th className="name-col" scope="row">
                <span className="person">{row.employee.name}</span>
                <span className="muted">
                  {row.employee.roles.map((r) => roles.get(r)?.label ?? r).join(" + ")} ·{" "}
                  {row.employee.employment_type.replace("_", " ")} · max {row.employee.max_hours}h
                </span>
              </th>
              {row.cells.map((c) => renderCell(row, c))}
              <td className={`num${over ? " bad" : ""}${s && s.overtime_hours > 0 ? " ot" : ""}`}>
                {s ? s.hours : "–"}
              </td>
              <td className="num">{s ? s.weekend_shifts : "–"}</td>
              <td className="num">{s ? s.overnight_shifts : "–"}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
