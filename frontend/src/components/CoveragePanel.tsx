import type { CoverageCell, RoleMeta, ShiftTemplate } from "../types";
import { WEEKDAYS, coverageRows, shiftTimeLabel } from "../lib/schedule";

interface Props {
  cells: CoverageCell[];
  templates: ShiftTemplate[];
  days: string[];
  roles: Map<string, RoleMeta>;
}

const STATUS_TEXT = { met: "Covered", short: "Short", over: "Overstaffed", none: "No requirement" };

export function CoveragePanel({ cells, templates, days, roles }: Props) {
  const rows = coverageRows(cells, templates, days);
  return (
    <table className="coverage">
      <thead>
        <tr>
          <th>Shift</th>
          {days.map((d, i) => (
            <th key={d}>{WEEKDAYS[i]}</th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={row.template.code}>
            <th scope="row">
              <span className="swatch" style={{ background: row.template.color }} /> {row.template.name}
              <span className="muted block">{shiftTimeLabel(row.template)}</span>
            </th>
            {row.slots.map((slot) => (
              <td key={slot.day} className={`cov cov-${slot.status}`} title={STATUS_TEXT[slot.status]}>
                {slot.items
                  .filter((i) => i.required > 0 || i.assigned > 0)
                  .map((i) => (
                    <div key={i.role} className={i.assigned < i.required ? "short-line" : undefined}>
                      <span className="cov-role">{roles.get(i.role)?.label ?? i.role}</span>
                      <span className="cov-count">
                        {i.assigned}/{i.required}
                      </span>
                    </div>
                  ))}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
