export type Role = string;

export interface Employee {
  id: number;
  name: string;
  roles: Role[];
  employment_type: "full_time" | "part_time" | "per_diem";
  min_hours: number;
  max_hours: number;
  preferred_shifts: string[];
  active: boolean;
}

export interface ShiftTemplate {
  id: number;
  code: string;
  name: string;
  start_minute: number;
  duration_minutes: number;
  color: string;
}

export interface TimeOff {
  id: number;
  employee_id: number;
  start_date: string;
  end_date: string;
  status: "pending" | "approved" | "denied";
  reason: string;
}

export interface PinRec {
  id: number;
  employee_id: number;
  day: string;
  shift_code: string;
  role: string | null;
}

export interface AssignmentRec {
  employee_id: number;
  day: string;
  shift_code: string;
  role: Role;
  pinned: boolean;
}

export interface CoverageCell {
  day: string;
  shift_code: string;
  role: Role;
  required: number;
  assigned: number;
  status: "met" | "short" | "over";
}

export interface EmployeeStats {
  employee_id: number;
  shifts: number;
  hours: number;
  weekend_shifts: number;
  overnight_shifts: number;
  overtime_hours: number;
}

export interface Issue {
  kind: string;
  message: string;
  details: string[];
  day: string | null;
  shift_code: string | null;
  role: string | null;
  employee_id: number | null;
}

export interface Conflict {
  source: "precheck" | "solver";
  summary: string;
  issues: Issue[];
}

export interface Explanation {
  summary: string;
  complete: boolean;
  conflicts: Conflict[];
}

export interface ScheduleSummary {
  id: number;
  week_start: string;
  state: "draft" | "published" | "superseded";
  solver_status: "optimal" | "feasible" | "infeasible" | "unknown";
  created_at: string;
  published_at: string | null;
}

export interface Schedule extends ScheduleSummary {
  wall_time_seconds: number;
  metrics: Record<string, number>;
  explanation: Explanation | null;
  assignments: AssignmentRec[];
  coverage: CoverageCell[];
  employee_stats: EmployeeStats[];
}

export interface Job {
  id: string;
  status: "queued" | "running" | "done" | "failed";
  schedule_id: number | null;
  error: string | null;
}

export interface RoleMeta {
  code: string;
  label: string;
  plural: string;
}
