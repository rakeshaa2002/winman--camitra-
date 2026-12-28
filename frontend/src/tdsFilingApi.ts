// What happens to a TDS return once its file is good: approval, the portal, the receipt, what the department says, what is asked for at
// TRACES, the defaults, and the correction. The portal and TRACES are used by a person; this only knows what they brought back.
import { http, openFile } from "./api";
import type { GstPaper } from "./gstApi";
import type { Rights, Screen, TdsFile } from "./tdsApi";
import type { Choice2 } from "./types";

export type StepKey = "FILE" | "REVIEWED" | "UPLOADED" | "VERIFIED" | "RECEIPT";
export interface Step { key: StepKey; label: string; done: boolean; by: string; at: string | null; note: string }
export interface Facts { accepted: boolean | null; processed: boolean | null; defaults: boolean | null }
export interface Limit { until: string | null; sure: boolean; over: boolean; text: string }
export interface Asked { id: number; source: string; source_label: string; status: string; status_label: string; reference: string; asked_on: string; by: string; look_on: string | null; look_now: boolean; open: boolean }
export interface Links { [code: string]: { label: string; url: string } }
export interface FilingPage {
  id: number; called: string; status: string; status_label: string; locked: boolean; steps: Step[]; why: string; changed: boolean; make: number | null; values: { label: string; value: string }[]; package: boolean; package_name: string;
  portal: { label?: string; url?: string }; submits: boolean; links: Links; ways: Choice2[]; prepared_by: string; own: boolean; asked: { by: string; at: string; note: string } | null; accepted_warnings: { text: string; reason: string; by: string }[];
  fee: { days: number; fee: string; left: string } | null; token_no: string; ack_no: string; filed_on: string | null; receipt: TdsFile | null; facts: Facts; look_on: string | null; look_now: boolean;
  events: { status: string; label: string; note: string; on: string | null; at: string; by: string }[]; said: Choice2[]; elsewhere: boolean; token_known: string; again: boolean; correct: boolean; nil: boolean; demo: boolean; can_approve: boolean; can: Rights;
  requests: Asked[]; can_ask_for: Choice2[]; limit: Limit | null; no_correction: string; defaults: number;
}
export type Do = { do: "ask" | "take_back" | "approve" | "send_back" | "uploaded" | "verified" | "undo"; note?: string; how?: string; step?: string };
export interface Receipt { found: Partial<Record<"token_no" | "ack_no" | "filed_on", string>>; why: string; tan: string; form: string; quarter: number | null; fy: string }
export interface ReceiptData { token_no: string; ack_no: string; filed_on: string; elsewhere?: boolean; go_on?: boolean }
export interface Proof {
  token_no: string; form: string; fy: string; quarter: number; most: number; full: boolean; note: string; none: string; others: { value: number; label: string }[];
  challan: { id: number; no: number; bsr: string; date: string; serial_no: string; total: string; book_entry: boolean; pans: number; pairs: { name: string; pan: string; amount: string; rows: number }[] } | null;
}

export interface DefaultLine { kind: string; label?: string; amount: string; challan: number | null; deduction: number | null; details: Record<string, unknown> }
export type DefaultAction = "PAY" | "CHALLAN" | "PAN" | "LINK";
export interface DefaultRow {
  id: number; kind: string; label: string; amount: string; text: string; actions: { value: DefaultAction; label: string }[]; settled: string; challan: { id: number; date: string; serial_no: string; bsr: string; total: string } | null;
  payee: { id: number; name: string; pan: string } | null; details: Record<string, unknown>;
}
export interface DefaultsPage {
  rows: DefaultRow[]; by_kind: { kind: string; label: string; amount: string }[]; total: string; net: string; said_net: string | null; differs: boolean; kinds: Choice2[]; note: string; file: TdsFile | null; challans: { value: number; label: string }[];
  links: Links; pay_as: Choice2 | null; can: Rights;
}

export interface ChangeField { name: string; label: string; was: string; now: string; pan: boolean }
export interface ChangeItem { kind: "deductor" | "challan" | "payment" | "salary"; did: string; did_label: string; types: string[]; where: string; row: number | null; key: string; back: boolean; old: boolean; fields: ChangeField[] }
export interface ChangesPage {
  corrects: string; corrects_id: number; token_no: string; file: TdsFile; said: string[]; limit: Limit; types: Choice2[]; items: ChangeItem[]; before: ChangeItem[]; differs_too: boolean; problems: { screen: Screen; row: number | null; field: string; where: string; text: string; column: string }[]; notes: string[]; full: boolean; locked: boolean;
  can_change: boolean; cannot: string;
}

export interface StatusRow {
  id: number; client: number; client_name: string; branch: string; tan: string; form: string; fy: string; quarter: number; called: string; status: string; status_label: string; filed_on: string | null; token_no: string; on: string | null; note: string; facts: Facts;
  look_on: string | null; look_now: boolean; demo: boolean;
}
export interface StatusList { rows: StatusRow[]; total: number; count: Record<string, number>; look_now: number; years: string[]; statuses: Choice2[]; forms: Choice2[]; shown: number; links: Links; can: Rights }
export interface SaidLine { n: number; tan: string; name: string; form: string; quarter: string; said: string; filed_on: string; note: string; return: number | null; called: string; now: string; status: string; status_label: string; action: "change" | "same" | "none"; why: string }
export interface SaidList { lines: SaidLine[]; total: number; count: Record<"change" | "same" | "none", number>; saved: boolean }
export type StatusFilter = Record<"fy" | "purpose" | "quarter" | "status" | "search", string>;

const at = (ret: number) => `/tds/returns/${ret}`;
const form = (data: object, file: File | null) => {
  const f = new FormData();
  Object.entries(data).forEach(([k, v]) => { if (v !== "" && v !== undefined && v !== null && v !== false) f.append(k, v === true ? "1" : String(v)); });
  if (file) f.append("file", file);
  return f;
};
const query = (data: Record<string, string>) => { const p = new URLSearchParams(Object.entries(data).filter(([, v]) => v)).toString(); return p ? `?${p}` : ""; };
export const filing = {
  page: (ret: number) => http.get<FilingPage>(`${at(ret)}/filing`),
  do: (ret: number, what: Do) => http.post<{ status: string }>(`${at(ret)}/filing`, what),
  package: (ret: number) => openFile(`${at(ret)}/package`, "", true),
  readReceipt: (ret: number, file: File) => http.upload<Receipt>(`${at(ret)}/receipt`, form({}, file)),
  saveReceipt: (ret: number, data: ReceiptData, file: File | null) => http.upload<{ status: string; token_no: string }>(`${at(ret)}/receipt`, form({ ...data, save: true }, file)),
  status: (ret: number, data: { status: string; on: string; note: string }) => http.post<{ status: string }>(`${at(ret)}/status`, data),
  again: (ret: number) => http.post<{ id: number }>(`${at(ret)}/again`, {}),
  ask: (ret: number, data: { source: string; reference: string; on: string }) => http.post<Asked>(`${at(ret)}/requests`, data),
  changeAsked: (id: number, data: { reference?: string; status?: string }) => http.patch<Asked>(`/tds/requests/${id}`, data),
  proof: (ret: number, challan: number | null, full: boolean) => http.get<Proof>(`${at(ret)}/proof${query({ challan: challan ? String(challan) : "", full: full ? "1" : "" })}`),
  defaults: (ret: number) => http.get<DefaultsPage>(`${at(ret)}/defaults`),
  readDefaults: (ret: number, file: File) => http.upload<{ lines: DefaultLine[]; net: string | null }>(`${at(ret)}/defaults`, form({}, file)),
  saveDefaults: (ret: number, lines: DefaultLine[], net: string | null, file: File | null) => http.upload<{ status: string }>(`${at(ret)}/defaults`, form({ save: true, lines: JSON.stringify(lines), net }, file)),
  settle: (id: number, note: string) => http.patch<{ settled: string }>(`/tds/defaults/${id}`, { note }),
  correct: (ret: number, file: File, data: { password: string; go_on: boolean }) => http.upload<{ id: number }>(`${at(ret)}/correction`, form(data, file)),
  discard: (ret: number) => http.del<{ id: number; said: string }>(`${at(ret)}/correction`),
  changes: (ret: number, full: boolean) => http.get<ChangesPage>(`${at(ret)}/changes${full ? "?full=1" : ""}`),
  takeBack: (ret: number, what: { kind: string; key: string } | { differs_too: boolean }) => http.post<{ ok: boolean }>(`${at(ret)}/changes`, what),
  changesPaper: (ret: number, full: boolean) => http.get<GstPaper>(`${at(ret)}/paper/changes${full ? "?full=1" : ""}`),
  changesFile: (ret: number, full: boolean, as: "xlsx" | "docx") => openFile(`${at(ret)}/paper/changes?as=${as}${full ? "&full=1" : ""}`, "", true),
  statuses: (f: StatusFilter) => http.get<StatusList>(`/tds/status${query(f)}`),
  statusFile: (f: StatusFilter) => openFile(`/tds/status${query({ ...f, as: "xlsx" })}`, "", true),
  statusList: (file: File, fy: string, save: boolean) => http.upload<SaidList>("/tds/status", form({ fy, save }, file)),
};
