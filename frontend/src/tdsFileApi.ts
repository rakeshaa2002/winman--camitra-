// The way of a TDS return out of the office: the payment sheet of a month, the draft with the client's yes, and the return file with what
// the official checking utility said. Every figure, address and form number comes from the server.
import { http, openFile } from "./api";
import type { GstPaper } from "./gstApi";
import type { Rights, Screen, TdsFile, YearOf } from "./tdsApi";
import type { Choice2 } from "./types";

type Taxes = Record<"tax" | "surcharge" | "cess" | "interest", string>;
export interface PayLine extends Taxes { code: string; label: string; name: string; total: string; count: number }
export interface PayGroup extends Taxes {
  key: string; purpose: string; form: string; title: string; major_head: string; major_label: string; minor_head: string; minor_label: string; lines: PayLine[]; fee: string; total: string; due: string | null; days_left: number | null;
}
export interface Payment {
  id: number; purpose: string; form: string; title: string; major_head: string; major_label: string; minor_head: string; lines: (Taxes & { code: string; label: string })[]; fee: string; other: string; total: string; count: number;
  state: "GENERATED" | "PAID" | "EXPIRED"; state_label: string; crn: string; made_on: string; valid_until: string; days_left: number; challan: { id: number; date: string; bsr: string; serial_no: string } | null;
}
export interface PaySheet {
  month: string; label: string; fy: string; groups: PayGroup[]; made: Payment[]; as_on: string; words: Record<string, string>; portal: { label?: string; url?: string }; states: Record<string, string>; total: string;
  paid: { id: number; date: string; bsr: string; serial_no: string; total: string; purpose: string; count: number; here: string }[]; spare: { id: number; return: number; date: string; serial_no: string; balance: string }[];
  months: { value: string; label: string; open: string }[]; years: YearOf[]; can: Rights;
}
export interface Approval {
  id: number; sent_on: string; sent_to: string; way: string; answer: "" | "APPROVED" | "CHANGES"; answer_label: string; answered_on: string | null; answered_by: string; note: string; by: string; current: boolean;
  draft: { id: number; name: string }; evidence: { id: number; name: string } | null;
}
export interface Approvals { rows: Approval[]; ways: Choice2[]; approved: boolean; can: Rights }
export interface OpenChallan { id: number; date: string; bsr: string; serial_no: string; deposited: string; used: string; balance: string }
export interface FileTotals { challans: number; rows: number; salaries: number; amount: string; deducted: string; deposited: string; interest: string; fee: string; other: string; paid: string; elsewhere: string; unused: string; open: OpenChallan[] }
export interface MakeError { line: number | null; field: string; code: string; text: string; screen: Screen; row: number | null; where: string }
export interface Make { id: number; state: "RUNNING" | "BY_HAND" | "WRONG" | "GOOD" | "FAILED"; state_label: string; said: string; at: string; by: string; layout: string; checker: string; totals: FileTotals; errors: MakeError[]; current: boolean | null; files: TdsFile[] }
export interface FileWindow {
  form: string; cannot: string; released: boolean; not_released: string; answers: { earlier_filed: string; earlier_token: string; from: string }; needs_csi: boolean; correction: { types: { type: string; label: string; records: number }[]; conso: TdsFile } | null; nil: boolean; layout: string; checker: string; checker_missing: string;
  totals: FileTotals | null; notes: string[]; csi: TdsFile[]; makes: Make[]; nil_reason: string; nil_reasons: Choice2[]; links: Record<string, { label: string; url: string }>; locked: boolean; can: Rights;
}

const at = (ret: number) => `/tds/returns/${ret}`;
const form = (data: Record<string, string>, files: File[]) => { const f = new FormData(); Object.entries(data).forEach(([k, v]) => v && f.append(k, v)); files.forEach((x) => f.append("file", x)); return f; };
export const out = {
  sheet: (tan: number, month: string) => http.get<PaySheet>(`/tds/tans/${tan}/payments${month ? `?month=${month}` : ""}`),
  generated: (tan: number, data: { month: string; key: string; crn: string; made_on: string }) => http.post<Payment>(`/tds/tans/${tan}/payments`, data),
  paid: (id: number, data: { date: string; bsr: string; serial_no: string }) => http.post<{ challan: number; notes: string[] }>(`/tds/payments/${id}`, data),
  forget: (id: number) => http.del<void>(`/tds/payments/${id}`),
  draft: (ret: number, full: boolean) => http.get<GstPaper>(`${at(ret)}/paper/draft${full ? "?full=1" : ""}`),
  draftFile: (ret: number, full: boolean, as: "xlsx" | "docx") => openFile(`${at(ret)}/paper/draft?as=${as}${full ? "&full=1" : ""}`, "", true),
  approvals: (ret: number) => http.get<Approvals>(`${at(ret)}/approvals`),
  sentDraft: (ret: number, data: { way: string; sent_to: string; sent_on: string; full: boolean }) => http.post<Approval>(`${at(ret)}/approvals`, data),
  answered: (id: number, data: Record<string, string>, file: File | null) => http.upload<Approval>(`/tds/approvals/${id}`, form(data, file ? [file] : [])),
  window: (ret: number) => http.get<FileWindow>(`${at(ret)}/file`),
  make: (ret: number, data: Record<string, string>, csi: File | null) => http.upload<Make>(`${at(ret)}/file`, form(data, csi ? [csi] : [])),
  one: (id: number) => http.get<Make>(`/tds/makes/${id}`),
  results: (id: number, files: File[]) => http.upload<Make>(`/tds/makes/${id}`, form({}, files)),
  nil: (ret: number, reason: string, note: string) => http.post<unknown>(`${at(ret)}/nil`, { reason, note }),
  notNil: (ret: number) => http.del<unknown>(`${at(ret)}/nil`),
};
