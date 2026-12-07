import { useCallback, useEffect, useMemo, useState } from "react";
import { api, waitForJob } from "./api";
import { CoveragePanel } from "./components/CoveragePanel";
import { ExplanationPanel } from "./components/ExplanationPanel";
import { WeekGrid } from "./components/WeekGrid";
import { addDays, buildGrid, coverageTotals, nextMonday, weekDays } from "./lib/schedule";
import type { Employee, PinRec, RoleMeta, Schedule, ShiftTemplate, TimeOff } from "./types";

function initialWeek(): string {
  const fromUrl = new URLSearchParams(window.location.search).get("week");
  return fromUrl && /^\d{4}-\d{2}-\d{2}$/.test(fromUrl) ? fromUrl : nextMonday(new Date());
}

const STATUS_LABEL: Record<string, string> = {
  optimal: "Optimal",
  feasible: "Good (time limit reached)",
  infeasible: "Impossible as specified",
  unknown: "No answer in time",
};

export default function App() {
  const [week, setWeek] = useState(initialWeek);
  const [employees, setEmployees] = useState<Employee[]>([]);
  const [templates, setTemplates] = useState<ShiftTemplate[]>([]);
  const [roles, setRoles] = useState<Map<string, RoleMeta>>(new Map());
  const [timeOff, setTimeOff] = useState<TimeOff[]>([]);
  const [pins, setPins] = useState<PinRec[]>([]);
  const [schedule, setSchedule] = useState<Schedule | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pinsDirty, setPinsDirty] = useState(false);
  const [highlight, setHighlight] = useState<Set<string>>(new Set());

  const days = useMemo(() => weekDays(week), [week]);

  useEffect(() => {
    Promise.all([api.employees(), api.templates(), api.meta()])
      .then(([e, t, m]) => {
        setEmployees(e);
        setTemplates(t);
        setRoles(new Map(m.roles.map((r) => [r.code, r])));
      })
      .catch((e: Error) => setError(e.message));
  }, []);

  const loadWeek = useCallback(async (w: string) => {
    setError(null);
    const [off, p, list] = await Promise.all([api.timeOff(w), api.pins(w), api.schedules(w)]);
    setTimeOff(off);
    setPins(p);
    const preferred = list.find((s) => s.state === "published") ?? list[0];
    setSchedule(preferred ? await api.schedule(preferred.id) : null);
    setPinsDirty(false);
  }, []);

  useEffect(() => {
    const url = new URL(window.location.href);
    url.searchParams.set("week", week);
    window.history.replaceState(null, "", url);
    loadWeek(week).catch((e: Error) => setError(e.message));
  }, [week, loadWeek]);

  async function run(label: string, fn: () => Promise<void>) {
    setBusy(label);
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  const build = () =>
    run("Building schedule…", async () => {
      const job = await waitForJob((await api.solve(week)).id);
      if (job.status === "failed" || job.schedule_id == null) throw new Error(job.error ?? "Solver failed");
      setSchedule(await api.schedule(job.schedule_id));
      setPinsDirty(false);
    });

  const publish = () =>
    run("Publishing…", async () => {
      if (!schedule) return;
      await api.publish(schedule.id);
      setSchedule(await api.schedule(schedule.id));
    });

  const pin = (p: Omit<PinRec, "id">) =>
    run("Saving pin…", async () => {
      await api.addPin(p);
      setPins(await api.pins(week));
      setPinsDirty(true);
    });

  const unpin = (p: PinRec) =>
    run("Removing pin…", async () => {
      await api.removePin(p.id);
      setPins(await api.pins(week));
      setPinsDirty(true);
    });

  const rows = buildGrid(employees, days, schedule?.assignments ?? [], pins, timeOff);
  const stats = new Map((schedule?.employee_stats ?? []).map((s) => [s.employee_id, s]));
  const totals = coverageTotals(schedule?.coverage ?? []);
  const canPublish = schedule && schedule.state === "draft" && ["optimal", "feasible"].includes(schedule.solver_status);

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <h1>Shift Scheduler</h1>
          <span className="muted">Weekly staffing for a 24/7 clinic</span>
        </div>
        <nav className="week-nav" aria-label="Week">
          <button type="button" onClick={() => setWeek(addDays(week, -7))} aria-label="Previous week">
            ‹
          </button>
          <span className="week-label">
            Week of <strong>{week}</strong>
          </span>
          <button type="button" onClick={() => setWeek(addDays(week, 7))} aria-label="Next week">
            ›
          </button>
        </nav>
        <div className="actions">
          <button type="button" className="primary" onClick={build} disabled={!!busy}>
            {schedule ? "Rebuild schedule" : "Build schedule"}
          </button>
          <button type="button" onClick={publish} disabled={!canPublish || !!busy}>
            Publish
          </button>
          {schedule && (
            <a className="button" href={`/api/schedules/${schedule.id}/export.csv`}>
              Export CSV
            </a>
          )}
        </div>
      </header>

      {busy && <div className="notice busy">{busy}</div>}
      {error && <div className="notice error">{error}</div>}
      {pinsDirty && !busy && <div className="notice">Pins changed. Rebuild the schedule to apply them.</div>}

      {schedule && (
        <section className="summary">
          <span className={`status status-${schedule.solver_status}`}>{STATUS_LABEL[schedule.solver_status]}</span>
          <span className={`state state-${schedule.state}`}>{schedule.state}</span>
          <span>
            Coverage <strong>{totals.filled}</strong>/{totals.required} positions
            {totals.shortSlots > 0 && <span className="bad"> · {totals.shortSlots} short</span>}
          </span>
          <span>Overtime {schedule.metrics.overtime_hours ?? 0} h</span>
          <span>Weekend spread {schedule.metrics.weekend_spread ?? 0}</span>
          <span>Overnight spread {schedule.metrics.overnight_spread ?? 0}</span>
          <span className="muted">Solved in {schedule.wall_time_seconds.toFixed(1)} s</span>
        </section>
      )}

      {schedule?.explanation && schedule.solver_status === "infeasible" && (
        <ExplanationPanel explanation={schedule.explanation} onFocus={setHighlight} />
      )}

      <section className="card">
        <div className="card-head">
          <h2>Schedule</h2>
          <span className="muted small">Click a cell to pin a shift. Pinned shifts are kept when you rebuild.</span>
        </div>
        {!schedule && <p className="muted">No schedule for this week yet. Press “Build schedule”.</p>}
        <div className="scroll">
          <WeekGrid
            rows={rows}
            days={days}
            templates={templates}
            stats={stats}
            roles={roles}
            highlight={highlight}
            onPin={pin}
            onUnpin={unpin}
          />
        </div>
      </section>

      {schedule && (
        <section className="card">
          <div className="card-head">
            <h2>Coverage</h2>
            <span className="muted small">Assigned / required per shift and role</span>
          </div>
          <div className="scroll">
            <CoveragePanel cells={schedule.coverage} templates={templates} days={days} roles={roles} />
          </div>
          {schedule.state === "published" && (
            <p className="small">
              Calendar files:{" "}
              {employees.map((e, i) => (
                <span key={e.id}>
                  {i > 0 && " · "}
                  <a href={`/api/schedules/${schedule.id}/employees/${e.id}.ics`}>{e.name}</a>
                </span>
              ))}
            </p>
          )}
        </section>
      )}
    </div>
  );
}
