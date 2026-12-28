// The certificates of a TDS return: who has to get one, taking in what TRACES gave, signing, and sending. Whose a certificate is, is read by
// the server in the file itself, and once more right before it is sent.
import { http, openFile } from "./api";
import type { Rights } from "./tdsApi";
import type { Asked, Links } from "./tdsFilingApi";
import type { Choice2 } from "./types";

export type CertState = "NEEDED" | "REQUESTED" | "READY" | "DOWNLOADED" | "SIGNED" | "SENT" | "NO_PAN";
export interface Note { level: "warning" | "error"; text: string }
export interface Sending { to: string; on: string; at: string; by: string; state: "SENDING" | "SENT" | "FAILED"; label: string; way: string; error: string }
export interface CertLine {
  id: number; name: string; pan: string; tax: string; amount: string; state: CertState; label: string; notes: Note[]; email: string; file: number | null; part_b_file: number | null; part_b: { state: string; label: string; why: string } | null;
  number: string; signed: boolean; matching: Record<string, number>; came_on: string | null; sent_to: string; sent_on: string | null; sendings: Sending[];
}
export interface CertPage {
  id: number; form: string; why: string; due: string | null; late: boolean; salary: boolean; links: Links; states: { value: CertState; label: string }[]; lines: CertLine[]; counts: Partial<Record<CertState, number>>; needed: number; overdue: number;
  requests: Asked[]; can_ask_for: Choice2[]; filed_on: string | null; not_processed: boolean; correction: string; mail: boolean; mail_why: string; can: Rights;
}
export type FoundAction = "new" | "again" | "same" | "doubt" | "nobody" | "bad";
export interface FoundFile { name: string; action: FoundAction; why: string; payee: number | null; payee_name: string; pan: string; number: string; signed: boolean; parts: string; matching: Record<string, number>; tax: string | null }
export interface Found { files: FoundFile[]; count: Record<FoundAction, number>; missing: string[]; saved: boolean }
export interface ToSend { id: number; name: string; email: string; why: string; notes: string[]; mark: string; files: string[] }
export interface SendList { lines: ToSend[]; ready: number; mail: boolean; mail_why: string; from: string }
export interface FirmRow {
  id: number; client_name: string; branch: string; tan: string; form: string; of_form: string; fy: string; quarter: number; yearly: boolean; status: string; status_label: string; needed: number; without_pan: number; needed_now: number; requested: number; ready: number;
  downloaded: number; signed: number; sent: number; due: string | null; late: boolean; overdue: number; wrong: number; look_now: boolean; demo: boolean;
}
export type Counted = "needed" | "needed_now" | "requested" | "ready" | "downloaded" | "signed" | "sent" | "overdue" | "wrong";
export interface FirmList { rows: FirmRow[]; total: number; sum: Record<Counted, number>; look_now: number; years: string[]; forms: Choice2[]; shows: Choice2[]; shown: number; links: Links; can: Rights }
export type FirmFilter = Record<"fy" | "purpose" | "quarter" | "show" | "search", string>;

const at = (ret: number) => `/tds/returns/${ret}/certificates`;
const query = (data: Record<string, string>) => { const p = new URLSearchParams(Object.entries(data).filter(([, v]) => v)).toString(); return p ? `?${p}` : ""; };
const bring = (ret: number, files: File[], more: Record<string, string>) => { const f = new FormData(); files.forEach((x) => f.append("files", x)); Object.entries(more).forEach(([k, v]) => v && f.append(k, v)); return http.upload<Found>(at(ret), f); };
export const certs = {
  page: (ret: number) => http.get<CertPage>(at(ret)),
  look: (ret: number, files: File[], password: string) => bring(ret, files, { password }),
  save: (ret: number, files: File[], password: string, doubts: boolean) => bring(ret, files, { password, save: "1", doubts: doubts ? "1" : "" }),
  toSign: (ret: number, ids: number[]) => openFile(`${at(ret)}/to-sign${query({ ids: ids.join(",") })}`, "", true),
  draft: (ret: number, payee: number) => openFile(`${at(ret)}/${payee}`),
  remove: (ret: number, payee: number) => http.del<void>(`${at(ret)}/${payee}`),
  list: (ret: number, ids: number[]) => http.post<SendList>(`${at(ret)}/list`, { ids }),
  send: (ret: number, payee: number, mark: string) => http.post<{ state: string; error: string; to: string }>(`${at(ret)}/send`, { payee, mark }),
  given: (ret: number, ids: number[], how: string, on: string) => http.post<{ given: number }>(`${at(ret)}/given`, { ids, how, on }),
  notGiven: (ret: number, payee: number) => http.post<void>(`${at(ret)}/given`, { undo: payee }),
  firm: (f: FirmFilter) => http.get<FirmList>(`/tds/certificates${query(f)}`),
  firmFile: (f: FirmFilter, as: "xlsx" | "pdf") => openFile(`/tds/certificates${query({ ...f, as })}`, "", true),
};
