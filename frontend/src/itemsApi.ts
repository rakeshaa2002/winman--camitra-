// The computation sheet of the five statuses. The server works out every figure and says which line shows it (apps/sheet).
import { http } from "./api";

export type Box = { k: string; l: string; t: "n" | "p" | "d" | "c" | "t" | "o"; o?: [string, string][]; /** behind the … button */ x?: 1; v?: string | boolean };
export type Line =
  | { t: "head"; s: string; label: string; o?: string; empty?: 1 }
  | { t: "row"; s: string; id: number; code: string; label: string; v: string; src: string; boxes: Box[]; filled?: 1; errors: string[]; notes: string[]; need?: { open: number; form: boolean; text: string } }
  | { t: "blank"; s: string; code: string; label: string; box?: string; hint?: string; more?: 1 }
  | { t: "pick"; s: string }
  | { t: "auto" | "note" | "total" | "sub" | "big"; label: string; v?: string; o?: string; errors?: string[]; notes?: string[] };
export type MenuItem = { k: string; l: string; /** its blank row is open in the sheet */ open?: 1; /** allowed once and already there */ gone?: 1; tag?: string };
export type SheetDocument = { id: string; text: string; form: boolean; by: string; maybe: string; answer: "" | "yes" | "no"; rows: string[]; file: { id: number; name: string } | null };
/** a line of the computation on paper: amounts in brackets are taken off */
export type PaperLine = { t: "head" | "row" | "note" | "total" | "green" | "big"; label: string; v: string; o: string; more?: string };
export type ItemPayload = {
  paper: PaperLine[];
  lines: Line[]; menus: Record<string, MenuItem[]>;
  result: { itr: string; ti: string; tax: string; interest: string; out: string; amount: string; late: boolean };
  compare: { title: string; list: { label: string; now: boolean; closed: boolean; tax: string }[] };
  errors: { id: number | null; row: string; text: string }[]; notes: string[]; documents: SheetDocument[]; ask: string;
  figures: { ti: number; tax: number };
  return: { id: number; ay: string; who: "i" | "h" | "f" | "d" | "x"; status: string; state: string; locked: boolean };
  client: { id: number; name: string; pan: string; born: string; residence: string; address: string };
  head: { regime: string; filed: string; due: string; employer?: string; opt?: string; turn?: string; country?: string; pe?: string };
  carried: { on: string; rows: number; left: { label: string; amount: string | number; why: string }[]; ti?: number; tax?: number; changed: boolean } | null;
  /** the lines of Part A that came from the books of the client (Accounting, Final Accounts) */ accounts: { on: string; by: string; rows: [string, string, string][]; note: string } | null;
  added?: number | null;
  /** the Form 16s read into this return */ form16: { employer: string; report: [string, string, string][] }[]; payroll: string;
  /** deductors of Form 26AS that are not in the sheet, or with another amount */ tds26as: { name: string; tan: string; amount: string; sheet: string | null }[]; tds_without_tan: boolean;
};
export type Form16Read = {
  typed: boolean; problems: { file: string; text: string }[]; filled?: number;
  forms?: { employer: string; error?: string; added: string[]; notes: string[]; warnings: string[]; missing: string[]; compare: { label: string; form: string; sheet: string; same: boolean }[]; report: [string, string, string][] }[];
};
export type Change =
  | { op: "add"; code: string; boxes?: Record<string, unknown> } | { op: "set"; row: number; box: string; value: unknown } | { op: "remove"; row: number }
  | { op: "head"; field: string; value: unknown } | { op: "document"; code: string; answer: string } | { op: "carry" } | { op: "tds" };

export const itemsApi = {
  form16: (id: string, files: File[], pages: unknown, mode: string) => {
    const f = new FormData();
    files.forEach((x) => f.append("files", x));
    f.append("pages", new File([JSON.stringify(pages)], "pages.json", { type: "application/json" }));
    f.append("mode", mode);
    return http.upload<ItemPayload & { read: Form16Read }>(`/computations/${id}/items/form16`, f);
  },
  get: (id: string) => http.get<ItemPayload>(`/computations/${id}/items`),
  change: (id: string, changes: Change[]) => http.post<ItemPayload>(`/computations/${id}/items`, { changes }),
  attach: (id: string, code: string, file: File) => { const f = new FormData(); f.append("file", file); return http.upload<ItemPayload>(`/computations/${id}/items/documents/${code}`, f); },
};
