import type { Employee, Job, PinRec, Schedule, ScheduleSummary, ShiftTemplate, TimeOff, RoleMeta } from "./types";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  if (!res.ok) {
    let message = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      const detail = body.detail;
      message = typeof detail === "string" ? detail : detail?.message ?? JSON.stringify(detail);
    } catch {
      /* keep the status text */
    }
    throw new Error(message);
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

export const api = {
  employees: () => request<Employee[]>("/api/employees"),
  templates: () => request<ShiftTemplate[]>("/api/shift-templates"),
  meta: () => request<{ roles: RoleMeta[] }>("/api/meta"),
  timeOff: (week: string) => request<TimeOff[]>(`/api/time-off?week_start=${week}`),
  pins: (week: string) => request<PinRec[]>(`/api/pins?week_start=${week}`),
  addPin: (pin: Omit<PinRec, "id">) => request<PinRec>("/api/pins", { method: "POST", body: JSON.stringify(pin) }),
  removePin: (id: number) => request<void>(`/api/pins/${id}`, { method: "DELETE" }),
  schedules: (week: string) => request<ScheduleSummary[]>(`/api/schedules?week_start=${week}`),
  schedule: (id: number) => request<Schedule>(`/api/schedules/${id}`),
  publish: (id: number) => request<ScheduleSummary>(`/api/schedules/${id}/publish`, { method: "POST" }),
  solve: (week: string) =>
    request<Job>("/api/solve", { method: "POST", body: JSON.stringify({ week_start: week }) }),
  job: (id: string) => request<Job>(`/api/jobs/${id}`),
};

export async function waitForJob(id: string, intervalMs = 700, maxWaitMs = 180_000): Promise<Job> {
  const started = Date.now();
  for (;;) {
    const job = await api.job(id);
    if (job.status === "done" || job.status === "failed") return job;
    if (Date.now() - started > maxWaitMs) throw new Error("Solver is taking too long; check the server log.");
    await new Promise((r) => setTimeout(r, intervalMs));
  }
}
