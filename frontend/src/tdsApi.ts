// The TDS side of the API. Form numbers, rates, limits, dates and every word that depends on the Act come from the server: none is
// written here. A PAN or TAN comes masked; the full one only from reveal(), which is logged.
import { http, openFile } from "./api";
import type { Block, GstPaper, ListEntry, Values } from "./gstApi";
import type { Tried } from "./components/GstGrid";
import type { Choice2 } from "./types";

export type Rights = Record<"VIEW" | "PREPARE" | "REVIEW" | "FILE" | "RATES" | "PAN" | "PASSWORDS" | "SEND", boolean>;
export interface Tan {
  id: number; tan: string; client: number; client_name: string; branch: string; deductor_type: string; deductor_type_label: string; valid_from: string | null; valid_to: string | null; in_charge: number | null; in_charge_name: string; demo: boolean;
}
export interface TanList { tans: Tan[]; types: Choice2[]; users: { value: number; label: string }[]; can: Rights }
export interface YearOf { fy: string; label: string; law: string }
export interface Quarter { quarter: number; period: string; return: number | null; status: string; status_label: string; kind: string; number: number; rows: number; tax: string; due_date: string | null; begun_yet: boolean }
export interface TanYear extends Tan { years: YearOf[]; can: Rights; fy: string; forms: { purpose: string; form: string; earlier: string; title: string; quarters: Quarter[] }[] }
export interface Header {
  id: number; tan_id: number; tan: string; demo: boolean; client: number; client_name: string; branch: string; deductor_type: string; purpose: string; fy: string; quarter: number; law: string; form: string; earlier: string; title: string; certificate: string;
  words: Record<string, string>; act: string; period: { start: string; end: string; label: string }; number: number; kind: string; nil: boolean; nil_reason: string; status: string; status_label: string; locked: boolean; due_date: string | null; late: boolean; salary: boolean;
  chain: { id: number; number: number; label: string; status: string; status_label: string; locked: boolean }[];
  totals: { rows: number; amount: string; tax: string; no_challan: number; challans: number; deposited: string; used: string; used_here: string; balance: string };
  tans: { id: number; label: string }[]; years: YearOf[]; forms: { purpose: string; form: string; earlier: string; title: string }[]; can: Rights;
}
export interface Box { key: string; label: string; size: number; kind: string; needed: boolean; hint: string; options: Choice2[] }
export type BoxValues = Record<string, string | boolean>;
export interface Deductor {
  deductor: Box[]; person: Box[]; since_last: Box[]; answers: Record<string, string>; data: BoxValues; deductor_type: string; types: Choice2[]; missing: { key: string; label: string }[]; copied: boolean; client_has: BoxValues; differs: string[]; locked: boolean;
}
export type Held = ListEntry & { deposited?: string; used?: string; balance?: string };
export interface TableOf { block: Block; lists: Record<string, Held[]> }
export type TableName = "payees" | "challans" | "deductions";
export interface Saved { saved: number[]; changed?: number[]; new_payees?: number[] }
export interface Payee {
  id: number; name: string; pan: string; has_pan: boolean; pan_state_label: string; kind_label: string; email: string; phone: string; address: string; check_label: string; check_name: string;
  more: {
    in: string[]; others: ListEntry[]; certificates: { id: number; tan: number; number: string; code: string; rate: string; limit: string; used_before: string; used: string; valid_from: string; valid_to: string }[];
    declarations: { id: number; tan: number; form: string; fy: string; uin: string; amount: string; date: string }[];
  };
}
export interface ChallanUse { id: number; date: string; serial_no: string; bsr: string; tax: string; most: number; codes: { code: string; tax: string; label: string }[]; deposited: string; used: string; balance: string; lines: { form: string; fy: string; quarter: number; used: string; rows: number }[] }

export type RateKind = "rules" | "params" | "dues";
export interface LawRow { id: number; own: boolean; valid_from: string; valid_to: string | null; source: string; ca_confirmed: boolean; state: string; confirmed_at: string | null }
export interface Rule extends LawRow {
  law: string; code: string; section: string; table_ref: string; old_section: string; nature: string; short: string; payee: string; payee_label: string; payer_condition: string; rate: string | null; limit_type: string; limit_type_label: string;
  single_limit: string | null; limit: string | null; limit_included: boolean; no_pan_rate: string | null; declaration_allowed: boolean; forms: string[]; missing: string;
}
export interface Param extends LawRow { parameter: string; option: string; value: string; unit: string; description: string }
export interface Due extends LawRow { what: string; what_label: string; purpose: string; purpose_label: string; group: string; quarter: number; month: number; months_later: number; day: number; days_later: number; only_for: string | null; date: string | null; description: string }
export interface RateBook { fy: string; act: string; words: Record<string, string>; years: YearOf[]; rules: Rule[]; params: Param[]; dues: Due[]; to_confirm: number; count: number; limit_types: Choice2[]; payees: Choice2[]; forms: Choice2[]; can: Rights }
export type Revealed = "tan" | "payee" | "deductor" | "person" | "party" | "payer" | "buyer";
export interface RightTable { roles: Choice2[]; rights: Choice2[]; given: { role: string; right: string }[]; partner: boolean }

export interface SalaryTable extends TableOf { not_loaded: string; note: string }
export interface Party { id?: number; kind: "LANDLORD" | "LENDER"; name: string; pan: string }
type Figures = { key: string; label: string } & Record<string, string>;
export interface SalaryOf {
  id: number; return: number; deductee: number; name: string; employee_id: string; computation: number; locked: boolean; regime: string; regimes: Choice2[]; windows: Record<string, number | null>; compare: Figures[]; notes: string[];
  tds: { here: string; quarters: { quarter: number; tax: string }[]; other_tds: string; source_tds: string; fund_tds: string; left: string }; monthly: { months: number; from: string; amount: string; open: string };
  fund: { fund_name: string; fund_from: string | null; fund_to: string | null; fund_amount: string; fund_rate: string; fund_tds: string }; parties: Party[]; found_parties: Party[];
  own: { client: number; name: string; computation: number | null } | null; consents: { way: string; given_on: string; how: string; by: string; at: string }[];
}
export interface TwoRecords { client: number; name: string; computation: number | null; same: boolean; here_filled: boolean; there_filled: boolean; notes: string[]; lines: { key: string; label: string; here: string; there: string | null; differs: boolean }[] }
export interface Fill { way: "IN" | "OUT"; consent: { given_on: string; how: string }; replace: boolean }

export type Result = "short" | "excess" | "right" | "by_hand";
export interface CheckLine { id: number; deductee: number; challan: number | null; name: string; pan: string; code: string; amount: string; rate_used: string | null; tax: string; rate_due: string | null; tax_due: string | null; short: string; result: Result; why: string; note: string }
export interface EmployeeLine { id: number; deductee: number; name: string; pan: string; salary: boolean; income: string | null; tax_due: string | null; tax: string; elsewhere: string; short: string; result: Result; note: string }
export interface ChallanLine { id: number; no: number; date: string; serial_no: string; bsr: string; code: string; deposited: string; used: string; short: string; result: Result; check_state: string; check_label: string; checked_at: string | null; differs: Record<string, string> }
export interface PanLine { id: number; deductee: number; name: string; pan: string; state: string; said: string; check_name: string; checked_at: string | null; source: string; rows: number; note: string }
export interface Counted { payment_months: number; payment: string; deduction_months: number; deduction: string; total: string }
export interface InterestLine {
  id: number; name: string; pan: string; code: string; amount: string; paid_on: string; deducted_on: string | null; deposited_on: string | null; due: string | null; challan: number | null; tax: string;
  actual: Counted; department: Counted; differs: string; asked: string; paid: string; left: string;
}
type Sums = { payment: string; deduction: string; total: string };
export interface InterestOf { lines: InterestLine[]; total: { tax: string; asked: string; differs: string; left: string; paid: string; too_much: string; actual: Sums; department: Sums }; by: "department" | "actual"; note: string; as_on: string; open: number }
export interface LateFee { due: string | null; on: string; filed: boolean; days: number; per_day: string; by_days: string; tax: string; fee: string; paid: string; left: string; note: string }
export interface TdsFile { id: number; kind: string; kind_label: string; name: string; size: number; version: number; note: string; at: string; by: string }
export type PanSummary = Record<"all" | "VALID" | "NAME_DIFFERS" | "INVALID" | "INOPERATIVE" | "UNCHECKED", number>;
export interface CheckReport {
  deductions: CheckLine[]; employees: EmployeeLine[]; challans: ChallanLine[]; pans: PanLine[]; note: string; interest: InterestOf; late_fee: LateFee; service: boolean; pan_summary: PanSummary; files: TdsFile[];
  sums: { short: string; excess: string; by_hand: number; challan_short: string; challan_left: string; unmatched: number; pans: number };
}
export type Screen = "deductor" | "payees" | "challans" | "deductions" | "salary" | "check";
export interface Finding {
  level: "error" | "warning" | "note"; code: string; screen: Screen; row: number | null; field: string; column: string; where: string; text: string; key: string;
  accepted: { id: number; reason: string; by: string; at: string } | null;
}
export interface Findings { findings: Finding[]; count: { errors: number; warnings: number; accepted: number; notes: number }; ready: boolean }
export interface PanFile { rows: { id: number; name: string; pan: string; said: string; check_name: string; state: string; label: string; changes: boolean }[]; unknown: number; missing: string[] }
export interface BankPayment { date: string | null; serial_no: string; bsr: string; total: string; code: string }
export interface BankFile { rows: { id: number; date: string; serial_no: string; bsr: string; total: string; state: string; label: string; differs: Record<string, string> }[]; not_here: BankPayment[]; found: number; saved?: number }

/** A file, and whether what is in it is saved or only shown. */
const sent = (file: File, save: boolean, only?: number) => { const f = new FormData(); f.append("file", file); if (save) f.append("save", "1"); if (only) f.append("only", String(only)); return f; };
const at = (ret: number) => `/tds/returns/${ret}`;
/** A text about tax deducted, in the words of the return: collected, collector and collectee for TCS. All of them have the same stem. */
export const told = (of: { purpose: string }, text: string) => of.purpose === "TCS" ? text.replace(/Deduct/g, "Collect").replace(/deduct/g, "collect") : text;

export const tds = {
  tans: () => http.get<TanList>("/tds/tans"),
  addTan: (data: Values) => http.post<Tan>("/tds/tans", data),
  tan: (id: number, fy?: string) => http.get<TanYear>(`/tds/tans/${id}${fy ? `?fy=${fy}` : ""}`),
  changeTan: (id: number, data: Values) => http.patch<TanYear>(`/tds/tans/${id}`, data),
  removeTan: (id: number) => http.del<void>(`/tds/tans/${id}`),
  open: (tan: number, where: { purpose: string; fy: string; quarter: number }) => http.post<{ id: number }>(`/tds/tans/${tan}/open`, where),
  header: (ret: number) => http.get<Header>(at(ret)),
  deductor: (ret: number) => http.get<Deductor>(`${at(ret)}/deductor`),
  saveDeductor: (ret: number, body: { data: BoxValues; deductor_type?: string; answers?: Record<string, string> }) => http.put<Deductor>(`${at(ret)}/deductor`, body),
  fromClient: (ret: number, over: string[]) => http.post<{ taken: string[] }>(`${at(ret)}/deductor/from-client`, { over }),
  table: (ret: number, what: TableName) => http.get<TableOf>(`${at(ret)}/${what}`),
  addRows: (ret: number, what: TableName, rows: Values[]) => http.post<Saved>(`${at(ret)}/${what}`, { rows }),
  changePayee: (id: number, data: Values) => http.patch<Payee>(`/tds/payees/${id}`, data),
  payee: (id: number) => http.get<Payee>(`/tds/payees/${id}`),
  removePayee: (id: number) => http.del<void>(`/tds/payees/${id}`),
  join: (keep: number, other: number) => http.post<Payee>("/tds/payees/join", { keep, other }),
  addCertificate: (ret: number, payee: number, data: Values) => http.post<{ id: number }>(`${at(ret)}/payees/${payee}/certificates`, data),
  removeCertificate: (what: "certificate" | "declaration", id: number) => http.del<void>(`/tds/certificates/${what}/${id}`),
  changeChallan: (ret: number, id: number, data: object) => http.patch<Saved>(`${at(ret)}/challans/${id}`, data),
  removeChallan: (ret: number, id: number) => http.del<void>(`${at(ret)}/challans/${id}`),
  challanUse: (id: number) => http.get<ChallanUse>(`/tds/challans/${id}/use`),
  removeDeductions: (ret: number, ids: number[]) => http.post<{ deleted: number; changed: number[] }>(`${at(ret)}/deductions/delete`, { ids }),
  split: (ret: number, row: number) => http.post<Saved>(`${at(ret)}/deductions/${row}/split`, {}),
  again: (ret: number) => http.post<{ changed: number[] }>(`${at(ret)}/deductions/again`, {}),
  tryOut: (ret: number, values: Values) => http.post<Tried>(`${at(ret)}/deductions/try`, values),
  salaries: (ret: number) => http.get<SalaryTable>(`${at(ret)}/salary`),
  addSalaries: (ret: number, rows: Values[]) => http.post<Saved>(`${at(ret)}/salary`, { rows }),
  salary: (ret: number, who: number) => http.get<SalaryOf>(`${at(ret)}/salary/${who}`),
  openSalary: (ret: number, who: number) => http.post<SalaryOf>(`${at(ret)}/salary/${who}`, {}),
  changeSalary: (ret: number, who: number, data: object) => http.patch<SalaryOf>(`${at(ret)}/salary/${who}`, data),
  removeSalary: (ret: number, who: number) => http.del<void>(`${at(ret)}/salary/${who}`),
  salaryByParts: (ret: number, who: number) => http.post<{ row: number }>(`${at(ret)}/salary/${who}/parts`, {}),
  takeParties: (ret: number, who: number) => http.post<SalaryOf & { taken: number }>(`${at(ret)}/salary/${who}/parties`, {}),
  ownReturn: (ret: number, who: number) => http.get<TwoRecords>(`${at(ret)}/salary/${who}/own`),
  fillSalary: (ret: number, who: number, body: Fill) => http.post<SalaryOf | { computation: number; done: string[]; left_alone: string[] }>(`${at(ret)}/salary/${who}/own`, body),
  salariesAgain: (ret: number) => http.post<{ worked: number }>(`${at(ret)}/salary/again`, {}),
  reveal: (what: Revealed, id: number) => http.post<{ number: string }>("/tds/reveal", { what, id }),
  rates: (fy?: string) => http.get<RateBook>(`/tds/rates${fy ? `?fy=${fy}` : ""}`),
  addRate: (kind: RateKind, data: object) => http.post<LawRow>(`/tds/rates/${kind}`, data),
  changeRate: (kind: RateKind, id: number, data: object) => http.patch<LawRow>(`/tds/rates/${kind}/${id}`, data),
  giveBack: (kind: RateKind, id: number) => http.del<void>(`/tds/rates/${kind}/${id}`),
  confirm: (kind: RateKind, ids: number[]) => http.post<{ confirmed: number }>(`/tds/rates/${kind}/confirm`, { ids }),
  check: (ret: number, on?: string) => http.get<CheckReport>(`${at(ret)}/check${on ? `?on=${on}` : ""}`),
  correctTax: (ret: number, rows: number[]) => http.post<Saved>(`${at(ret)}/check/tax`, { rows }),
  otherChallans: (ret: number, row: number) => http.get<{ challans: { value: number; label: string }[] }>(`${at(ret)}/deductions/${row}/challans`),
  moveTo: (ret: number, row: number, challan: number) => http.post<Saved>(`${at(ret)}/deductions/${row}/challans`, { challan }),
  findings: (ret: number) => http.get<Findings>(`${at(ret)}/findings`),
  accept: (ret: number, keys: string[], reason: string) => http.post<Findings>(`${at(ret)}/findings`, { keys, reason }),
  takeBack: (ret: number, id: number) => http.del<Findings>(`${at(ret)}/findings/${id}`),
  markPan: (payee: number, state: string, name: string) => http.post<Payee & { kept: number }>(`/tds/payees/${payee}/check`, { state, name }),
  panFile: <T>(ret: number, file: File, save: boolean, only?: number) => http.upload<T>(`${at(ret)}/pans/file`, sent(file, save, only)),
  askService: (ret: number, only?: number) => http.post<{ done: number; left: number; error: string; summary: PanSummary }>(`${at(ret)}/pans/ask`, only ? { only } : {}),
  markChallan: (ret: number, challan: number, body: { state: string } | { take: true | string[] }) => http.post<{ id: number; check_state: string }>(`${at(ret)}/challans/${challan}/check`, body),
  bankFile: (ret: number, file: File, save: boolean, only?: number) => http.upload<BankFile>(`${at(ret)}/challans/file`, sent(file, save, only)),
  paper: (ret: number, kind: string) => http.get<GstPaper>(`${at(ret)}/paper/${kind}`),
  paperFile: (ret: number, kind: string, as: "xlsx" | "docx") => openFile(`${at(ret)}/paper/${kind}?as=${as}`, "", true),
  keepPaper: (ret: number, kind: string) => http.post<TdsFile>(`${at(ret)}/paper/${kind}`, {}),
  file: (id: number) => openFile(`/tds/files/${id}`, "", true),
  rights: () => http.get<RightTable>("/tds/rights"),
  setRight: (role: string, right: string, allowed: boolean) => http.put<RightTable>("/tds/rights", { role, right, allowed }),
};
