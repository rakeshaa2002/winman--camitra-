// The firm's view of TDS and TCS: dashboard, reminders, tasks, reports, and the TDS part of the tax audit report.
import { http, openFile } from "./api";
import type { GstPaper } from "./gstApi";
import type { Rights } from "./tdsApi";
import type { Choice2 } from "./types";

export interface NextDue { day: string | null; late: boolean; form: string; period: string; amount: string; count: number; number: number; link: string; begun: boolean }
export interface QuarterForm { id: number | null; form: string; purpose: string; status: string; label: string; late: boolean; due: string | null; filed: boolean }
export interface BoardRow {
  id: number; client_name: string; branch: string; tan: string; in_charge: number | null; in_charge_name: string; demo: boolean; deposit: NextDue | null; statement: NextDue | null; quarters: QuarterForm[][];
  challans: { wrong: number; unchecked: number }; pans: number; defaults: { count: number; amount: string; returns: number }; certificates: NextDue | null; late: boolean;
}
export interface Board {
  rows: BoardRow[]; from: number; total: number; all: number; fy: string; years: string[]; show: Choice2[]; users: Choice2[]; can: Rights;
  sum: { deposit: string; statement: number; late: number; challans: number; pans: number; defaults: string; certificates: number };
}
export type BoardFilter = Record<"fy" | "search" | "who" | "show" | "from", string>;
export interface Reminder { id: number; text: string; act_by: string | null; late: boolean; link: string; to: number | null; to_name: string; emailed_at: string | null; email_note: string }
export interface Reminders { rows: Reminder[]; late: number; mail: boolean }
export interface Task {
  id: number; name: string; client_name: string; branch: string; tan: string; tan_id: number; form: string; fy: string; quarter: number; by: "PREPARER" | "REVIEWER"; by_label: string; who: number | null; who_name: string; due: string | null; late: boolean;
  done: boolean; state: "OPEN" | "DONE" | "SKIPPED"; fact: string; fact_label: string; said: string; note: string; ret: number | null; demo: boolean;
}
export interface TaskList { rows: Task[]; from: number; total: number; count: { open: number; late: number; done: number }; years: string[]; show: Choice2[]; any: boolean; users: (Choice2 & { reviews: boolean })[]; me: number; forms: Choice2[]; can: Rights }
export type TaskFilter = Record<"fy" | "quarter" | "who" | "show" | "search" | "tan" | "from", string>;
export interface Step { name: string; by: string; what: string; days: number; fact: string }
export interface Template { steps: Step[]; own: boolean; by: Choice2[]; what: Choice2[]; facts: Choice2[]; can: Rights }
export interface ReportList { clients: { id: number; name: string; tans: { id: number; tan: string }[] }[]; years: { fy: string; label: string }[]; reports: (Choice2 & { pans: boolean })[]; forms: Choice2[]; can: Rights }
export interface AuditLine {
  tan: string; tan_id: number; purpose: string; code: string; form: string; label: string; name: string; total: string | null; liable: string | null; taxed: string; tax: string; low_taxed: string; low_tax: string; not_deposited: string; only_books: boolean;
  at_least: { total: string; liable: string };
}
export interface Audit {
  client: string; client_id: number; fy: string; year: string; form: string; code: string; demo: boolean; clauses: Record<string, string>; clause_open: string[]; clause_names: { key: string; label: string }[]; lines: AuditLine[]; missing: number; note: string;
  statements: { tan: string; form: string; quarter: number; due: string | null; filed_on: string | null; complete: boolean; why: string; link: number | null }[]; interest: { tan: string; form: string; quarter: number; payable: string; paid: string; dates: string[] }[];
  without: { form: string; quarter: number; name: string; code: string; paid_on: string; amount: string; tax: string; why: string; link: number }[]; differs: { where: string; what: string; a: string; b: string }[];
  confirmed: { by: string; at: string } | null; changed?: boolean; natures: Choice2[]; tans: { id: number; tan: string }[]; can: Rights;
}
export interface AuditClients { rows: { id: number; name: string; tans: { id: number; tan: string }[]; state: "" | "draft" | "confirmed"; by: string }[]; fy: string; years: { fy: string; label: string }[] }
export type AuditChange = { lines?: { tan: number; purpose: string; code: string; total?: string; liable?: string; remove?: boolean }[]; clauses?: Record<string, string>; note?: string };
export type FileKind = "xlsx" | "pdf" | "docx";

const query = (data: Record<string, string | undefined>) => { const p = new URLSearchParams(Object.entries(data).filter((x): x is [string, string] => !!x[1])).toString(); return p ? `?${p}` : ""; };
const audit = (client: number, fy: string) => `/tds/audit/${client}/${fy}`;
export const firm = {
  board: (f: BoardFilter) => http.get<Board>(`/tds/dashboard${query(f)}`),
  boardFile: (f: BoardFilter, as: FileKind) => openFile(`/tds/dashboard${query({ ...f, from: "", as })}`, "", true),
  reminders: (all = false) => http.get<Reminders>(`/tds/reminders${all ? "?all=1" : ""}`),
  remindAgain: () => http.post<Reminders>("/tds/reminders", {}),
  reminderSeen: (id: number) => http.post<void>(`/tds/reminders/${id}/seen`, {}),
  tasks: (f: TaskFilter) => http.get<TaskList>(`/tds/tasks${query(f)}`),
  makeTasks: (data: Record<string, string>) => http.post<{ made: number; returns: number; nobody: number; same: number }>("/tds/tasks", data),
  changeTasks: (ids: number[], data: { state?: string; note?: string; who?: string; due?: string }) => http.patch<{ changed: number }>("/tds/tasks", { ids, ...data }),
  steps: () => http.get<Template>("/tds/task-steps"),
  saveSteps: (steps: Step[] | null) => http.put<Template>("/tds/task-steps", { steps }),
  reports: () => http.get<ReportList>("/tds/reports"),
  report: (client: string, kind: string, f: Record<string, string>) => http.get<GstPaper>(`/tds/reports/${client}/${kind}${query(f)}`),
  reportFile: (client: string, kind: string, f: Record<string, string>, as: FileKind) => openFile(`/tds/reports/${client}/${kind}${query({ ...f, as })}`, "", true),
  audits: (fy: string) => http.get<AuditClients>(`/tds/audit${query({ fy })}`),
  audit: (client: number, fy: string) => http.get<Audit>(audit(client, fy)),
  changeAudit: (client: number, fy: string, data: AuditChange) => http.patch<Audit>(audit(client, fy), data),
  auditStep: (client: number, fy: string, step: "confirm" | "open") => http.post<Audit>(`${audit(client, fy)}/${step}`, {}),
  auditFile: (client: number, fy: string, as: FileKind) => openFile(`${audit(client, fy)}?as=${as}`, "", true),
};
