// The accounting module's side of the API: what the server sends, and nothing about how it is worked out.
import { createContext, useContext } from "react";
import { http } from "../api";

export type Cell = string | { t: string; s?: string; sub?: string; red?: boolean | number; tone?: string; go?: string; chip?: string };
export interface Ask { ask: "sure" | "why" | "go"; title: string; text: string; yes?: string; code?: string; go?: string }
export interface WinField { key: string; l: string; k: string; v: unknown; a?: string; text?: string; must?: boolean; help?: string; opts?: string[]; cols?: [string, string, string[]?][]; add?: boolean }
export interface WinTable { cols: [string, number][]; rows: { key: string; v: string[]; amt?: string; tick?: boolean }[] }
export interface WinSpec { do: string; title: string; fields: WinField[]; yes: string; note?: string; table?: WinTable; wide?: number; search?: number; danger?: number }
export interface Answer {
  go?: string; win?: WinSpec; toast?: string; say?: { title: string; text: string }; ask?: Ask; download?: string; print?: [string, string][]; how?: string; copies?: string[]; mailto?: string; open?: string; tab?: string; menu?: [string, string][];
  link?: { title: string; path: string; text: string }; attach?: { page: string; key: string }; clear?: number; cheque?: Cheque; cheques?: Cheque[];
}
export interface Cheque { payee: string; amount: string; words: string; date: string; no?: string; digits: string; pay: string; at: Record<string, number[]> }
export interface Col { c: string; r?: boolean | number; w?: number; off?: boolean }
export interface ListData {
  page: string; title: string; one: string; view: string; views: { name: string; n: number; own?: boolean; mine?: boolean; fav?: boolean }[]; sort: string; dir: number; n: number; all: number; pg: number; per: number;
  cols: Col[]; rows: { id: string; v: Cell[] }[]; ids: string[]; menu: string[]; bulk: string[]; new: boolean; sorts: string[];
}
export interface Strip { view: string; n: number; rows: { id: string; name: string; amt: string; small: string; state: string }[] }
export type Block = { b: string } & Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any
export interface RecordData {
  page: string; key: string; title: string; title_page: string; state: string; approved?: string; buttons: string[]; main?: string | null; more: string[]; files: number; next?: { text: string; do: string[]; names?: Record<string, string> } | null;
  flags: { text: string; tone: string }[]; tabs: string[]; tab: string; blocks: Block[]; can: { c: boolean; e: boolean };
}
export interface Row0 { [k: string]: unknown }
export interface FormState {
  page: string; key: string; v: Record<string, unknown>; lines: Record<string, unknown>[]; al: Record<string, { amt: string; tds: string }>; x: Record<string, unknown>; g: Record<string, unknown[][]>; tab: number; sub?: number; files?: { key: string; name: string }[];
  [k: string]: unknown;
}
export interface FormField {
  l: string; name: string; k: string; a: string; must: boolean; v: unknown; text?: string; help?: string; opts?: string[]; key?: string; cols?: GridCol[]; rows?: unknown[][]; parts?: { l: string; ph: string; v: string; text?: string; date?: boolean }[];
  files?: { key: string; name: string }[]; full?: { v: string; text: string }; link?: { text: string; do: string };
}
export interface GridCol { c: string; k: string; text?: Record<string, string> }
export interface LineCell { k: string; key?: string; of?: string; v?: string; text?: string; ph?: string; sub?: string; red?: boolean; r?: boolean; free?: boolean; desc?: string; unit?: string; tick?: { key: string; v: boolean; text: string } | null; span?: number; full?: boolean }
export interface FormTable { kind: "lines" | "open" | "grid" | "note"; title?: string; text?: string; cols: (GridCol & { w?: number; r?: boolean })[]; rows: any[]; add?: string[] | number; key?: string; fixed?: boolean; paste?: boolean } // eslint-disable-line @typescript-eslint/no-explicit-any
export interface TotalRow { text: string; v: string; mid?: string; bold?: boolean; tone?: string; note?: boolean; input?: { key: string; v: string; unit?: string; ph?: string } | null; pick?: { key: string; of: string; v: string; text: string } }
export interface PaperBeside { key: string; name: string; show: string; file: boolean; rows: [string, string][]; unsure: string }
export interface FormDrawn {
  paper?: PaperBeside | null;
  title: string; tabs: string[]; subtabs: string[]; sub: number; sections: { title: string; fields: FormField[] }[]; table: FormTable | null; below: FormField[]; buttons: { do: string; text: string; main?: boolean; off?: boolean }[]; hint: string; said: string; num: string; date: string; note: string;
  totals: { rows: TotalRow[]; notes?: { key: string; text: string; v: string }[]; paid?: { v: boolean; mode: string; to: string; text: string; split: unknown[] } } | null;
}
export interface FormData0 { s: FormState; form: FormDrawn }
export interface Saved { page: string; key: string; say: string; number?: string; mail?: number; print?: string; again?: number; recur?: number; text?: string; ask?: Ask; go?: string }
export interface Picks { items: [string, string, string, string][]; new: string; newText: string }
export interface NavItem { text: string; page?: string; n?: number; sub?: { text: string; page: string; new: boolean }[] }
export interface Frame {
  client: number; name: string; short: string; gstin: string; btype: string; year: string; today: string; demo: boolean; start: string; nav: NavItem[]; plus: Record<string, { text: string; go: string }[]>; role: string; own: string; user: string; roles: string[];
  notes: [string, string][]; recent: [string, string][]; find: { text: string; page: string }[]; state: string; home: string; vouchers: boolean; outside: boolean;
}
export interface FirmPage { cols: string[]; rows: { id: number; v: string[]; demo: boolean }[]; filters: string[]; filter: string; canSetUp: boolean; demos: number; outside: boolean }

const q = (o?: Record<string, string | number | undefined>) => {
  const p = new URLSearchParams();
  Object.entries(o ?? {}).forEach(([k, v]) => v !== undefined && v !== "" && p.set(k, String(v)));
  const s = p.toString();
  return s ? `?${s}` : "";
};
const e = encodeURIComponent;

const pause = (ms: number) => new Promise((f) => setTimeout(f, ms));
interface Job { state: "run" | "done" | "failed"; doing?: string; done?: number; total?: number; answer?: unknown; error?: string }
const tell = (x: Job | null) => window.dispatchEvent(new CustomEvent("ac-progress", { detail: x }));
/** Long work goes on in the background: the server answers with its number, and this asks until it is finished. */
async function finished<T>(at: string, x: T): Promise<T> {
  const id = (x as { job?: number } | null)?.job;
  if (typeof id !== "number") return x;
  let lost = 0;
  try {
    for (let n = 0; ; n++) {
      await pause(n < 4 ? 400 : 1000);
      let j: Job;
      try { j = await http.get<Job>(`${at}/job/${id}`); lost = 0; } catch (e) { if (++lost > 5) throw e; continue; }
      if (j.state === "done") return j.answer as T;
      if (j.state === "failed") throw new Error(j.error);
      tell(j);
    }
  } finally { tell(null); }
}

export const books = (client: number | string) => {
  const at = `/accounting/${client}`;
  return {
    at,
    frame: () => http.get<Frame>(`${at}/frame`),
    get: <T>(path: string, o?: Record<string, string | number | undefined>) => http.get<T>(`${at}/${path}${q(o)}`),
    post: <T>(path: string, body?: unknown) => http.post<T>(`${at}/${path}`, body).then((x) => finished(at, x)),
    list: (page: string, o: Record<string, string | number | undefined>) => http.get<ListData>(`${at}/list/${page}${q(o)}`),
    strip: (page: string, key: string, o: Record<string, string | undefined>) => http.get<Strip>(`${at}/strip/${page}/${e(key)}${q(o)}`),
    record: (page: string, key: string, tab: string) => http.get<RecordData>(`${at}/record/${page}/${e(key)}${q({ tab })}`),
    act: (page: string, key: string, body: unknown) => http.post<Answer>(`${at}/act/${page}/${e(key)}`, body),
    bulk: (page: string, body: unknown) => http.post<Answer>(`${at}/bulk/${page}`, body),
    pick: (kind: string, of: string, o?: Record<string, string>) => http.get<Picks>(`${at}/pick/${kind}${q({ of, ...o })}`),
    upload: (form: FormData) => http.upload<{ files: { key: string; name: string }[] }>(`${at}/upload`, form),
  };
};
export const demoClients = () => http.post<{ made: string[] }>("/accounting/demo", {});
export const firmPage = (filter: string) => http.get<FirmPage>(`/accounting${q({ filter })}`);
export const token = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;

/** What every page of the module needs: the client, where to go, and how to say something. */
export interface Here {
  client: number; api: ReturnType<typeof books>; frame: Frame;
  /** an address inside these books, such as "invoices/new?party=c1" */
  go: (to: string, replace?: boolean) => void;
  toast: (text: string, bad?: boolean) => void;
  /** reads everything again that may have changed */
  fresh: () => void;
}
export const HereContext = createContext<Here | null>(null);
export const useHere = () => useContext(HereContext)!;
/** Text of a cell that may carry more than text. */
export const plain = (c: Cell | undefined) => (c == null ? "" : typeof c === "string" ? c : c.t);
