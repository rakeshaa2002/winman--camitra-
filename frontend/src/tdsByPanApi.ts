// Forms by PAN: Form 141, and 26QB to 26QE before it. The payer needs no TAN. Every figure comes from the server.
import { http, openFile } from "./api";
import type { Rights } from "./tdsApi";
import type { Choice2 } from "./types";

export interface PanBox { key: string; label: string; size: number; kind: "text" | "digits" | "amount" | "percent" | "date" | "choice" | "list"; needed: boolean; hint: string; options: Choice2[]; when: { key: string; values: string[] }[] }
export type PanValues = Record<string, string>;
export interface PanFormHead {
  id: number; client: number; client_name: string; pan: string; demo: boolean; purpose: string; purpose_label: string; form: string; schedule: string; title: string; certificate: string; fy: string; year_word: string;
  month: string; month_label: string; status: "DRAFT" | "FILED" | "NOT_FILED"; status_label: string; locked: boolean; due: string | null; ack_no: string; filed_on: string | null;
}
export interface PanFormLine extends PanFormHead { payees: string[]; tax: string; late: boolean; to_give: number; given: number; certificate_late: boolean }
export interface PanFormList { forms: PanFormLine[]; total: number; years: string[]; purposes: Choice2[]; show: Choice2[]; can: Rights }
export interface Payee { id: number; name: string; pan: string; pan_state_label: string; email: string; phone: string; address: string; country: string; tin: string }
export interface PanRow {
  id: number; deductee: number; payee: Payee; values: PanValues; amount: string; before: string; taxed_on: string; rate: string; tax: string; surcharge: string; cess: string; total: string; why: string;
  paid_on: string; deducted_on: string; share: string | null;
}
export interface Buyer { id?: number; name: string; pan: string; share: string; client?: number | null }
export interface Problem { level: "error" | "note"; text: string; where: string; row: number | null }
export interface PanCert { id: number; name: string; email: string; state: string; state_label: string; file: number | null; given: string; given_on: string | null; overdue: boolean }
interface Other { id: number; month_label: string; status_label: string; ack_no: string }
export interface PanForm extends PanFormHead {
  act: string; words: Record<string, string>; day: string; share: string; shared: boolean; data: PanValues; pay_on: string | null; boxes: PanBox[]; payee_boxes: PanBox[]; abroad: boolean; countries: Choice2[]; buyers: Buyer[]; rows: PanRow[]; fresh: PanValues;
  payees: { id: number; name: string; pan: string }[]; totals: { tax: string; amount: string; taxed_on: string; late_deduction: string; late_payment: string; interest: string; fee: string; days_late: number; total: string; as_on: string };
  problems: Problem[]; previous: Other | null; next: Other | null; can_go_on: boolean; paid: Partial<Record<"bsr" | "serial_no" | "tax" | "interest" | "fee", string>>; remarks: string;
  files: { id: number; kind: string; kind_label: string; name: string; note: string; at: string }[]; certificates: PanCert[]; certificate_due: string | null; links: Record<string, { label: string; url: string }>;
  can: Rights & { CHANGE: boolean };
}
export interface SheetLine { label: string; value: string; copy: string; secret: { what: "payee" | "payer" | "buyer"; id: number } | null }
export interface Worksheet { sections: { title: string; lines: SheetLine[]; note: string }[]; steps: string[]; portal: { label: string; url: string } | null }
export type PanFilter = Record<"fy" | "purpose" | "show" | "search" | "client", string>;

/** Whether a box is asked, with what stands in the others. */
export const isAsked = (b: PanBox, values: PanValues) => b.when.every((w) => w.values.includes(values[w.key] ?? ""));

const at = (id: number) => `/tds/by-pan/${id}`;
const query = (data: Record<string, string>) => { const p = new URLSearchParams(Object.entries(data).filter(([, v]) => v)).toString(); return p ? `?${p}` : ""; };
const packed = (data: PanValues, file?: File | null) => { const f = new FormData(); Object.entries(data).forEach(([k, v]) => f.append(k, v)); if (file) f.append("file", file); return f; };
export const byPan = {
  list: (f: PanFilter) => http.get<PanFormList>(`/tds/by-pan${query(f)}`),
  open: (data: PanValues) => http.post<{ id: number }>("/tds/by-pan", data),
  get: (id: number) => http.get<PanForm>(at(id)),
  change: (id: number, data: { data?: PanValues; share?: string; pay_on?: string }) => http.patch<PanForm>(at(id), data),
  remove: (id: number) => http.del<void>(at(id)),
  buyers: (id: number, share: string, buyers: Buyer[]) => http.put<PanForm>(`${at(id)}/buyers`, { share, buyers }),
  saveRow: (id: number, data: PanValues, row?: number) => http.post<PanForm>(`${at(id)}/rows`, { ...data, ...(row ? { id: row } : {}) }),
  tryRow: (id: number, data: PanValues, row?: number) => http.post<PanRow>(`${at(id)}/rows`, { ...data, try: "1", ...(row ? { id: row } : {}) }),
  removeRow: (id: number, row: number) => http.del<PanForm>(`${at(id)}/rows/${row}`),
  worksheet: (id: number) => http.get<Worksheet>(`${at(id)}/worksheet`),
  sheetFile: (id: number, as: string, full: boolean) => openFile(`${at(id)}/worksheet${query({ as, full: full ? "1" : "" })}`, "", true),
  next: (id: number, data: PanValues) => http.post<{ id: number }>(`${at(id)}/next`, data),
  otherBuyer: (id: number, buyer: number) => http.post<{ id: number }>(`${at(id)}/other-buyer`, { buyer }),
  filed: (id: number, data: PanValues, file: File | null) => http.upload<PanForm>(`${at(id)}/filed`, packed(data, file)),
  receipt: (id: number, data: PanValues) => http.post<PanForm>(`${at(id)}/receipt`, data),
  notFiled: (id: number, reason: string) => http.post<{ id: number }>(`${at(id)}/not-filed`, { reason }),
  certState: (id: number, payee: number, state: string) => http.post<PanForm>(`${at(id)}/certificates/${payee}`, { state }),
  certFile: (id: number, payee: number, file: File) => http.upload<PanForm>(`${at(id)}/certificates/${payee}`, packed({}, file)),
  certGiven: (id: number, payee: number, given: string, on: string) => http.post<PanForm>(`${at(id)}/certificates/${payee}`, { given, on }),
};
