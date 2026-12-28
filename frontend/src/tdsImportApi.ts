// Bringing files into a TDS return. What a file is, what each row would do, what is wrong with it and every total come from the server.
import { http, openFile } from "./api";
import type { Choice2 } from "./types";

export type Mode = "ADD" | "REPLACE";
export type Action = "add" | "change" | "same" | "error" | "skip";
export type TableKey = "H" | "C" | "D" | "S"; // deductor, challans, deductions, salaries
export type ImportState = "reading" | "columns" | "parsed" | "needs_password" | "unmatched" | "refused" | "failed" | "posted" | "discarded" | "undone";
export interface Job { id: number; what: string; state: "RUNNING" | "DONE" | "FAILED"; doing: string; done: number; total: number; error: string; details: { code?: string; removes?: Record<string, number> } }
export interface Outcome {
  mode?: Mode; stale?: boolean; stopped?: string; form?: string; fy?: string; quarter?: number; new_payees?: number; later?: number;
  counts?: Partial<Record<TableKey, Partial<Record<Action, number>>>>; removes?: Record<string, number>;
  sums?: { challans: { tax: string; interest: string }; rows: { amount: string; tax: string }; salaries?: { income: string; tax: string } };
}
export interface ImportHead {
  id: number; kind: "TDS_BOOK" | "TDS_OWN" | "TDS_FILE" | "TDS_PAID"; kind_label: string; name: string; status: ImportState; status_label: string; error: string; at: string; by: string;
  tan_id: number | null; tan: string; client_name: string; demo: boolean; ret: number | null; period: { purpose: string; fy: string; quarter: number; form: string; words: Record<string, string> } | null; outcome: Outcome; job: Job | null;
}
export interface FileColumn { key: string; label: string; kind: string; width: number; options?: Choice2[] }
export interface Offers { move?: { tan: number; client_name: string }; client?: { id: number; name: string }; new?: { name: string; pan: string; statuses: { value: string; label: string; fits: boolean; born: boolean }[] } }
export interface Mapping { sheet: string; sheets: string[]; head: number; rows: number; version: number; entries: { column: string; to: string; how: "" | "saved" | "suggested"; sample: string[] }[]; targets: { value: string; label: string; needed: boolean }[] }
export interface TdsImport extends ImportHead {
  tables: { kind: TableKey; title: string; columns: FileColumn[] }[]; exceptions: { field: string; figure: string; reason: string; todo: string }[]; offers: Offers; undo: { can: boolean; why_not: string };
  columns: Mapping | null; range: [string, string] | null; unknown: string[]; token: string; wrong_file: boolean;
}
export interface Detail { key: string; title: string; columns: FileColumn[]; rows: { at: [string, number]; cells: Record<string, string>; errors: Record<string, string> }[] }
export interface FileRow {
  key: string; at: (string | number)[]; label: string; cells: Record<string, string>; errors: Record<string, string>; notes: { level: string; field: string; text: string }[]; details: Detail[]; action: Action; was: Record<string, string>;
  worked: { rate?: string; tax?: string; why?: string; code?: string; new_payee?: boolean; total_income?: string; net_tax?: string; left?: string; changes?: string[] }; skip: boolean; again: boolean; corrected: boolean;
}
export interface FileRows { total: number; page: number; pages: number; rows: FileRow[] }
export interface OfReturn { imports: ImportHead[]; last: number | null; range: [string, string]; salary: boolean }
export type RowChange = { key: string; cells?: Record<string, string>; detail?: [string, number]; skip?: boolean; again?: boolean };

/** For a column of the client's own file that is not used. */
export const NOT_USED = "-";
const form = (files: File[], more: Record<string, string>) => { const f = new FormData(); files.forEach((x) => f.append("files", x)); Object.entries(more).forEach(([k, v]) => v && f.append(k, v)); return f; };
const at = (id: number) => `/tds/imports/${id}`;
export const intake = {
  workbook: (ret: number, what: "blank" | "mine" | "only", year = false) => openFile(`/tds/returns/${ret}/workbook/${what}${year ? "?year=1" : ""}`, "", true),
  ofReturn: (ret: number) => http.get<OfReturn>(`/tds/returns/${ret}/imports`),
  bring: (ret: number, files: File[], kind = "") => http.upload<{ imports: ImportHead[] }>(`/tds/returns/${ret}/imports`, form(files, { kind })),
  many: (batch: string) => http.get<{ imports: (ImportHead & { offers: Offers })[] }>(`/tds/imports${batch ? `?batch=${batch}` : ""}`),
  bringMany: (files: File[], password: string) => http.upload<{ batch: string; imports: ImportHead[] }>("/tds/imports", form(files, { password })),
  saveMany: (imports: number[]) => http.post<{ imports: ImportHead[] }>("/tds/imports/save", { imports }),
  one: (id: number) => http.get<TdsImport>(at(id)),
  discard: (id: number) => http.del<void>(at(id)),
  rows: (id: number, table: TableKey, show: string, page: number) => http.get<FileRows>(`${at(id)}/rows?table=${table}&show=${show}&page=${page}`),
  change: (id: number, changes: RowChange[]) => http.patch<TdsImport>(`${at(id)}/rows`, { changes }),
  step: (id: number, what: "review" | "save" | "undo" | "columns" | "range" | "password" | "place", data: object = {}) => http.post<TdsImport>(`${at(id)}/${what}`, data),
  marked: (id: number) => openFile(`${at(id)}/marked`, "", true),
};
export const running = (i: { status: ImportState; job: Job | null } | undefined) => !!i && (i.status === "reading" || i.job?.state === "RUNNING");
