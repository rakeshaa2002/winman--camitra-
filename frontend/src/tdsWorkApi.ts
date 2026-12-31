// The TDS workspace. The server sends rows, columns, lists and menus; the page draws them and sends one change at a time.
import { http, openFile, openForm } from "./api";
import type { Rights } from "./tdsApi";

export type WorkScreen = "deductor" | "deductee" | "challan" | "deduction" | "salary";
export interface Flags {
  /** must be filled */ r?: number; /** has a help mark */ h?: number; /** filled by the software */ a?: number; n?: number; d?: number; /** set in */ i?: number; lock?: number; head?: number; blank?: number;
  /** a small box beside the name */ box?: "no" | "rate" | "cess"; /** opens a window */ o?: string; /** opens the rows marked sub */ plus?: number; sub?: number;
}
export interface WorkRow { key: string; label: string; list: string; flags: Flags; value?: string }
export interface WorkColumn { id: string; cells: Record<string, string>; auto: string[]; bad: Record<string, string>; box: Record<string, string | number> }
export interface ListItem { label: string; code: string }
export interface WorkForm { purpose: string; number: string; old: string; tag: string; title: string; certificate: string; what: string }
export interface PickedChallan { id: number; no: number | ""; date: string; total: string; section: string; chosen: boolean }
export interface WorkTotals { amount: string; used: string; balance: string; count: number; shared: boolean }
/** What a change can alter. */
export interface WorkBody {
  rows: WorkRow[]; columns: WorkColumn[]; order: string[]; count: number; least: number; errors: number; wrong: (number | string)[];
  left: WorkRow[]; right: WorkRow[]; govt: WorkRow[]; challans?: PickedChallan[]; challan?: number | null; totals?: WorkTotals; now?: string;
}
export interface WorkPage extends WorkBody {
  file: { id: number; name: string; new: boolean; fy: string; demo: boolean; client: number | null; tan_id: number };
  ret: number; form: WorkForm; forms: WorkForm[]; quarter: number; screen: WorkScreen; title: string; year_word: string; old: boolean; locked: boolean; ready: boolean; nil: boolean; revised: string; salary: boolean;
  can: Rights; lists: Record<string, ListItem[]>; /** F3 adds to these */ own_text: string[]; /** a text of one's own is taken as well */ free: string[]; years: string[];
}
export interface MenuEntry { label: string; key?: string; act?: string; off?: string; indent?: number; revised?: boolean; line?: boolean; file?: number; below?: MenuEntry[] }
export interface Menus { menus: Record<string, MenuEntry[]>; order: string[]; right: Record<string, MenuEntry[]> }
export interface Where { file: "new" | number; id: number | null; purpose: string; form: string; quarter: number; screen: WorkScreen; recent: { id: number; name: string; fy: string }[]; has_demo: boolean }
export interface WorkFile { id: number; name: string; fy: string; client: string; tan: string; demo: boolean; filed: boolean }
export interface SaveData { id: number; name: string; new: boolean; suggest: string; pan: string; /** what the PAN or the deductor's type says */ status: string; statuses: { value: string; label: string; /** what its date is called */ born: string; /** without it the client is not made */ needs: boolean }[]; /** the date that stands there until one is given */ begins: string; clients: { value: number; label: string }[] }
export interface WorkError { text: string; screen: WorkScreen; where: string; no: number | ""; field: string; key: string; column: string; challan: number | null; challan_no: number; warning?: boolean }
export interface ErrorList { errors: WorkError[]; warnings: WorkError[]; search_in: string[]; form: WorkForm; quarter: number }
export interface Codes { tax: string; most: number; codes: { code: string; tax: string }[]; options: string[] }
/** A report or a small window that is a table: made on the server, the same for the screen and for Excel. */
export interface ReportColumn { label: string; kind?: "n" | "w" | ""; group?: string; key?: string }
export interface ReportLine { cells: string[]; tone?: "err" | "tot" | "head" | ""; copy?: number[]; /** a return */ id?: number; /** a kept file */ file?: number }
export interface ReportTab { name: string; note?: string; columns: ReportColumn[]; rows: ReportLine[] }
export interface Report { title: string; meta: [string, string][]; tabs: ReportTab[]; notes: string[]; excel: boolean; links: { label: string; url: string }[]; width?: number; paper?: string }

/** A window of the Salary screen. */
export interface SalaryColumn { key: string; label: string; kind: "item" | "amount" | "yes" | "auto" | "text" | "pan" | "date" | "rate" }
export interface SalaryLine { item: string; cells: Record<string, string>; fixed?: boolean; note?: string; minus?: boolean; flag?: string; auto?: boolean }
export interface SalaryWin { title: string; kind: string; who: string; name: string; notes: string[]; options: string[]; columns: SalaryColumn[]; rows: SalaryLine[]; total: Record<string, string> | null; regime: string; locked: boolean }
export interface Pasted { columns: string[]; rows: { cells: string[]; error: string; column: string; unfinished: boolean }[]; good: number; wrong: number }

const at = (file: string | number, form: string, quarter: number | string) => `/tds/work/${file}/${encodeURIComponent(form)}/${quarter}`;
const asked = (o: Record<string, string | number | null | undefined>) => { const p = new URLSearchParams(); Object.entries(o).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== "") p.set(k, String(v)); }); return p.size ? `?${p}` : ""; };

export interface Place { file: string; form: string; quarter: string; screen: WorkScreen }
export const pathOf = (p: Place) => `/tds/${p.file}/${encodeURIComponent(p.form)}/${p.quarter}/${p.screen}`;

export const work = {
  where: () => http.get<Where>("/tds/work"),
  menus: (form: string, fy: string) => http.get<Menus>(`/tds/work/menus${asked({ form, fy })}`),
  page: (p: Place, challan?: string | null, record?: string | null) => http.get<WorkPage>(`${at(p.file, p.form, p.quarter)}/${p.screen}${asked({ challan, record })}`),
  cell: (p: Place, d: { column?: string; key: string; text: string; challan?: number | null }) => http.post<WorkBody>(`${at(p.file, p.form, p.quarter)}/${p.screen}/cell`, d),
  remove: (p: Place, d: { column: string; challan?: number | null }) => http.post<WorkBody>(`${at(p.file, p.form, p.quarter)}/${p.screen}/delete`, d),
  copyAddress: (p: Place) => http.post<WorkBody>(`${at(p.file, p.form, p.quarter)}/copy-address`),
  errors: (p: Place) => http.get<ErrorList>(`${at(p.file, p.form, p.quarter)}/errors`),
  codes: (p: Place, challan: string) => http.get<Codes>(`${at(p.file, p.form, p.quarter)}/challans/${challan}/codes`),
  saveCodes: (p: Place, challan: string, codes: Codes["codes"]) => http.put<Codes>(`${at(p.file, p.form, p.quarter)}/challans/${challan}/codes`, { codes }),
  report: (p: Place, kind: string, more: Record<string, string | number | null | undefined> = {}) => http.get<Report>(`${at(p.file, p.form, p.quarter)}/report/${kind}${asked(more)}`),
  excel: (p: Place, kind: string, more: Record<string, string | number | null | undefined> = {}) => openFile(`${at(p.file, p.form, p.quarter)}/report/${kind}${asked({ ...more, as: "xlsx" })}`, undefined, true),
  keep: (p: Place, kind: string, more: Record<string, string | number | null | undefined> = {}) => http.post<{ id: number; name: string }>(`${at(p.file, p.form, p.quarter)}/report/${kind}${asked(more)}`),
  /** the name the portal shows for the TAN */
  noteDepartment: (p: Place, name: string) => http.put<void>(`${at(p.file, p.form, p.quarter)}/department-name`, { name }),
  help: (p: Place, topic: string, cell = false) => http.get<{ title: string; text: string[] }>(`${at(p.file, p.form, p.quarter)}/help/${encodeURIComponent(topic)}${asked({ cell: cell ? 1 : "", screen: cell ? p.screen : "" })}`),
  paste: (p: Place, d: { rows: string[][]; at: string[]; challan?: number | null; save: boolean }) => http.post<Pasted>(`${at(p.file, p.form, p.quarter)}/${p.screen}/paste`, d),
  salary: (p: Place, column: string, kind: string) => http.get<SalaryWin>(`${at(p.file, p.form, p.quarter)}/salary/${column}/${kind}`),
  saveSalary: (p: Place, column: string, kind: string, rows: Record<string, string>[], look: boolean) => http.put<SalaryWin>(`${at(p.file, p.form, p.quarter)}/salary/${column}/${kind}`, { rows, look }),
  blank: (p: Place) => openFile(`${at(p.file, p.form, p.quarter)}/blank`, undefined, true),
  merge: (files: File[]) => { const f = new FormData(); files.forEach((x) => f.append("file", x)); return openForm("/tds/work/merge", f); },
  banks: (rows: { bsr: string; name: string }[]) => http.put<void>("/tds/work/banks", { rows }),
  files: (text: string, fy: string) => http.get<{ files: WorkFile[]; years: string[] }>(`/tds/work/files${asked({ text, fy })}`),
  start: (fy?: string) => http.post<{ id: number; file: "new" }>("/tds/work/files", { fy }),
  file: (file: string) => http.get<SaveData>(`/tds/work/files/${file}`),
  save: (file: string, d: Record<string, unknown>) => http.patch<{ id: number; name: string }>(`/tds/work/files/${file}`, d),
  saveAs: (file: string, name: string) => http.post<{ id: number; name: string }>(`/tds/work/files/${file}/copy`, { name }),
  deleteFile: (file: number) => http.del<void>(`/tds/work/files/${file}`),
  year: (file: string, fy: string) => http.post<{ file: "new" | number; fy: string }>(`/tds/work/files/${file}/year`, { fy }),
  ofTan: (tan: number, fy: string) => http.get<{ id: number }>(`/tds/work/tans/${tan}/${fy}`),
  ofReturn: (ret: number) => http.get<{ file: "new" | number; form: string; quarter: number }>(`/tds/work/returns/${ret}`),
  addToList: (list: string, text: string) => http.post<{ id: number; label: string }>("/tds/work/lists", { list, text }),
  userLists: () => http.get<{ lists: { list: string; name: string; items: { id: number; label: string }[] }[] }>("/tds/work/lists"),
  dropFromList: (id: number) => http.del<void>(`/tds/work/lists/${id}`),
  demo: () => http.post<{ id: number }>("/tds/work/demo"),
  removeDemo: () => http.del<void>("/tds/work/demo"),
};
