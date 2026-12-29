// The GST side of the API. Names, limits and rates all come from the server: none is written here.
import { http, openFile } from "./api";
import type { Choice2, SettingRow, Settings } from "./types";

export type Value = string | number | boolean | null;
export type Values = Record<string, Value>;
export interface Lock { code: string; reason: string; /** the portal's answer is entered by a person, not asked for */ by_hand?: boolean }
export interface Shown { key: string; label: string; value: string; value_label: string; scope_label: string; differs: boolean }

export interface RegistrationLine {
  id: number; gstin: string; trade_name: string; client: number; client_name: string; state: string; status: string; kind: string; scheme: string;
}
export interface RegistrationList { registrations: RegistrationLine[]; types: Choice2[]; categories: Choice2[]; schemes: Choice2[] }
export interface Span { valid_from: string; valid_to: string | null; source: string; tax_payer_type?: string; composition_category?: string; scheme?: string }
export interface Registration {
  id: number; client: number; gstin: string; trade_name: string; status: string; valid_from: string; valid_to: string | null; types: Span[]; schemes: Span[]; quarterly?: { allowed: boolean | null; why: string }; einvoice_from?: string | null;
}

export interface Column { name: string; label: string; kind?: string; hint?: string; of_line?: boolean; /** nothing is assumed: a new row waits for the answer */ ask?: boolean; read_only?: boolean; /** not in the usual list of columns: shown when it is asked for or when something is in it */ extra?: boolean; /** a line above the name */ over?: string; options?: Choice2[]; /** kind "listed": which list */ list?: string; wide?: boolean; /** a "…" beside the figure opens what is behind it */ opens?: string }
export interface Remark { level: "error" | "warning" | "note"; field?: string; text: string }
export interface GridRow {
  /** what the row is called where it has no number yet: a state of table 3.2 */ name?: string; /** made from the invoices: not a row of this table, and changed there */ given?: boolean; /** the portal would refuse it */ invalid?: boolean;
  irn?: string; irn_was?: string; row_id: number | null; line_no: number; of: number; values: Values; editable: string[]; shade: string; state: string; state_label: string; error: string; can_delete: boolean; can_keep: boolean; minus: boolean;
  /** pointed out under the row */ remarks?: Remark[]; /** what the row stands for, for the page around the table */ facts?: Values;
  /** the portal has it; Action: what the next upload tells the portal to do with it */ on_portal?: boolean; action?: string; amendment?: boolean; /** where a filed row was amended */ amended_in?: string; correction?: string;
}
/** What deleting did: gone here, or only marked because the portal has it; and the record that was kept of what is gone. */
export interface Deleted { deleted: number; marked: number; kept: number | null }
export interface Block { /** the HSN-wise summary: this block against the tables of the return */ compare?: Against; key: string; table?: string; title: string; ref: string; columns: Column[]; rows: GridRow[]; total: Values | null; can_add: boolean; notes: string[]; invoices: boolean; start: Values; excel: boolean; /** its amendment columns are shown: the table that is amended */ amends?: string | false; can_amend?: boolean }
export interface ListEntry { value: string | number; label: string; /** shown beside the label in a list */ note?: string; state?: string; city?: string; hsn?: string; unit?: string; rate?: string; is_service?: boolean; since?: string; until?: string; few_since?: string }
/** The rates a document of this day can have; without a day, those at the end of the period. */
export const ratesOn = (rates: ListEntry[] = [], day?: string): ListEntry[] =>
  rates.filter((r) => (day ? (!r.since || r.since <= day) && (!r.until || r.until >= day) : !r.until)).map((r) => (r.few_since && (!day || r.few_since <= day) ? { ...r, label: `${r.label} (few items)` } : r));
export interface HsnSummary {
  without: number; difference: string; digits: number; digits_known: boolean; digits_why: string; short: string[]; portal_text: string;
}
/** A block of the HSN-wise summary against its tables. rest: for each rate what is missing (minus: too much), and the goods of the list that have it. */
export interface Against { side: string; tables: string; summary: string; difference: string; rest: { gst_rate: string; value: string; igst: string; cgst: string; sgst: string; cess: string; items: number[] }[] }
export interface Suggested { nature: string; label: string; from_no: string; to_no: string; total: number; found: number; missing: number; text: string }
/** Documents issued: series the numbers of the return suggest, and what does not fit in what is entered. */
export interface SeriesOf { suggested: Suggested[]; remarks: { level: "warning" | "note"; text: string }[] }
export interface InvoiceOf { no: string; date: string; name: string; gstin: string; state: string; value: string; in: string }
/** What Undo and Redo of a table would do, in words. Blank: nothing. */
export interface Steps { undo: string; redo: string }
export interface Schedule {
  steps?: Steps; to_fetch?: boolean; /** why nothing is typed here, whatever the state of the return */ read_only?: string; key: string; label: string; ref: string; return: number; client: number; form: string; period: string; /** the last day of the period */ last?: string; month: string; lock: Lock | null; blocks: Block[]; lists: Record<string, ListEntry[]>; notes: string[]; hidden: Shown[]; summary?: HsnSummary; series?: SeriesOf;
  done?: ({ row_id?: number; line_no?: number; warnings?: string[] } & Partial<Deleted>) | null;
}
/** A pasted row that was not taken: its texts, the column that is wrong, and why. */
export interface Refused { values: Record<string, string>; field: string; text: string }
export interface Known { found: boolean; values?: Values; rates?: string[] }

export interface Cell {
  key?: string; value: string | null; editable: boolean; /** worked out, and changed only on purpose, with a reason: what is changed together */ group?: string; suggested?: string | null; from?: string; typed_over?: boolean; worked_out?: boolean; shade?: string; portal?: boolean; portal_value?: string; converted?: boolean; /** why it is not the portal's */ why?: string; can_convert?: boolean; fixed?: string; /** the portal has another figure than the returns kept here: ours */ ours?: string;
}
export interface FormRow { key: string; label: string; kind?: string; note?: string; /** its figures can be changed with a reason: the group of them */ change?: string; /** where the figures are made */ go?: string; ref?: string; rate?: string; /** its figure stands in the inner column */ inner?: boolean; /** how far it stands to the right */ level?: number; /** worked out by the portal in the end */ pink?: boolean; /** something is not right: the note stays in sight */ off?: boolean; cells: Record<string, Cell>;
  /** kind "text": the reasons for a difference; kind "named": what this row is, said by the preparer */ text?: string; editable?: boolean; needed?: boolean; optional?: boolean }
export interface FormBlock { title: string; ref: string; /** "9 Ref.", "9C Ref.": the annual forms have their own lettering */ ref_label?: string; /** over the names of the rows */ first?: string; /** over the rates of the rows */ rate_label?: string; /** the notes of the rows stand behind a question mark */ quiet?: boolean; columns: Column[]; rows: FormRow[]; notes: string[] }
export interface AutoFill { label: string; on: boolean; available: boolean; why: string }
export interface FixedForm {
  key: string; label: string; ref: string; return: number; form: string; period: string; lock: Lock | null; blocks: FormBlock[]; due_date: string | null; pay_on: string | null; nil: boolean; hidden: Shown[]; steps?: Steps; /** null: the sales come from GSTR-1 by themselves, `filled` says how */ autofill?: AutoFill | null; filled?: string;
  /** GSTR-9C, table 5: row by row or in one */ way?: { value: string; said: string; options: Choice2[] };
  /** CMP-08: File Nil statement for the quarter? */ ask_nil?: { label: string; value: string; options: Choice2[] };
}
export interface Method { code: string; label: string; said: string; heads: Record<string, string>; total: string; known: boolean; safe: boolean; interest: string }
export interface Payment {
  period: string; due_date: string | null; methods: Method[]; method: string; paid_on: string | null; challan_no: string; amount: string | null; interest: string; late: number; sections: FormBlock[]; hidden: Shown[];
}

export interface ScheduleLine {
  key: string; label: string; ref: string; kind: "grid" | "form" | "view" | "purchases"; optional?: boolean; /** how far its rows are on their way to the portal */ stage?: { code: string; label: string } | null; has_data?: boolean; count: number; shown: boolean; note?: string; value: string | null; igst: string | null; cgst: string | null; sgst: string | null; cess: string | null;
}
export interface Action { code: "upload" | "file" | "unfile" | "move" | "step"; label: string; enabled: boolean; why: string; /** code "step": which one */ step?: string; hint?: string; needs_reviewer?: boolean; request?: number | null; kept?: number | null }

// ---------------------------------------------------------------- the way of a return to the portal

export interface NextStep { code: string; label: string; hint: string; enabled: boolean; why: string; needs_reviewer?: boolean; request?: number | null; kept?: number | null }
export interface KeptHead { id: number; kind: string; kind_label: string; title: string; at: string; by: string; return: number | null; request: number | null; rows: number; file: string; seen: boolean }
/** Something kept with a return because it cannot be made again: errors found, a file made, a report, what was deleted. */
export interface Kept extends KeptHead { of: string; gstin: string; message: string; notes: string[]; columns: string[]; lines: (string | number | null)[][]; more: number; facts: [string, string | number][] }
export interface FilingBrief {
  state: string; state_label: string; next: NextStep; steps: { no: number; code: string; label: string; done: boolean; current: boolean }[]; waiting: boolean; request: number | null; due: boolean; poll_after: string | null; since: string | null; by_hand: boolean | null; unseen: KeptHead[];
}
export interface UploadLine {
  id: number; at: string; reference: string; status: string; status_label: string; by_hand: boolean; outstanding: boolean; rows: number; tables?: string[]; given_up: string; completed_at: string | null; poll_after: string | null; due: boolean; error_report: number | null; file: number | null; report_state: string;
  attempts: { at: string; user: string; step: string; status: string; status_label: string; note: string }[];
}
export interface ChallanMatrix { heads: { name: string; label: string }[]; rows: ({ code: string; label: string; total: string } & Record<string, string>)[]; total: Record<string, string> }
export interface GstChallan {
  id: number; kind: string; kind_label: string; cause: string; cause_label: string; period: string; on: string; return: number | null; for: string; matrix: ChallanMatrix; total: string; note: string; made_at: string; made_by: string; is_paid: boolean; paid_on: string | null;
  cpin: string; bsr_code: string; serial_no: string; paid_amount: string | null; reference: string; can_delete: boolean;
}
export interface ChallanDraft { kind: string; for: string; period: string; matrix: ChallanMatrix; total: string; note: string }
export interface Challans { challans: GstChallan[]; causes: Choice2[]; spans: Choice2[]; forms: Record<string, string>; parts: Choice2[]; heads: { name: string; label: string }[] }
export interface Filing extends FilingBrief {
  return: number; form: string; name: string; gstin: string; registration: number; on: string; lock: Lock | null; way: { by_hand: boolean; why: string }; due_date: string | null; amendments: number; /** the page of the portal to open when the file is made, or nothing */ opens: string;
  goes: { new: number; changed: number; delete: number; on_portal: number; replaces: boolean; said: string; amendments: number; nothing: boolean; /** tables that go as a whole, because something in them changed */ tables?: string[] };
  rule: { at: "FILE" | "SET_OFF" | "ALWAYS"; words: string[]; replaces: boolean; law: string } | null; history: UploadLine[]; kept: KeptHead[];
  ready: { at: string | null; by: string; note: string }; can_ready: boolean; set_off: { at: string | null; reference: string }; filed: { on: string | null; arn: string; copy: KeptHead | null; completed_at: string | null }; auto_copy: { value: string; scope: string };
  payment?: { short: Record<string, string>; total: string; challans: GstChallan[] };
  /** an annual return that is filed: what follows on it */ next_forms?: ChainStep[]; fy?: string;
  /** GSTR-3B, not filed yet: the differences the department sends notices for */ compared?: Warned[];
  reset?: { can: boolean; warning: string; captured: KeptHead | null; einvoice: boolean; rows: number; on_portal: number };
}
export interface Finding { schedule: string; row: string; text: string; do: string; code: string }
export interface StepDone { ok?: boolean; message?: string; errors?: Finding[]; warnings?: (Finding | string)[]; kept?: number | null; nothing?: boolean; note?: string; file?: KeptHead; state?: string; captured?: number; rows?: number; kept_rows?: boolean }
export interface Stepped { done: StepDone; filing: Filing; waiting?: SignIn }
export interface Original { id?: number; original: Values; name: string; party?: string; in: string; date: string; value: string; rates: string[]; can: boolean; why: string }
export interface Originals { table: string; rows: Original[]; more: boolean; /** where else it may belong, if it was filed in the wrong table */ to: { value: string; label: string; needs_gstin: boolean }[] }
export interface FormLine {
  form: string; name: string; label: string; kind: string; return: number | null; period: string; on: string; due_date: string | null; optional: boolean; note: string; filed_on: string | null; arn: string; lock: Lock | null;
  schedules: ScheduleLine[]; notes: string[]; actions: Action[]; total: Record<string, string> | null; reconcile?: ReconSummary; ims?: ImsCounts | null; compared?: Warned[]; choice?: { key: string; label: string; ref: string; on: boolean; has_data: boolean; group?: string; count?: number }[]; autofill?: AutoFill | null; selected?: boolean; removable?: boolean;
  /** GSTR-1, IFF, GSTR-3B: where the return stands on its way to the portal */ filing?: FilingBrief | null;
  /** GSTR-1A, not started yet: whether it can be, and why not */ start?: { can: boolean; why: string };
  /** GSTR-9, GSTR-9C */ optional_items?: { label: string; on: boolean; schedules: string[]; rows: string[] }; with_9c?: boolean | null; next_forms?: ChainStep[];
  imports: Offer[]; not_connected: string; excel: boolean; documents?: { source: string; on: string; count: number }; /** GSTR-2B: the purchases of the books, from a file or typed */ books?: Offer[]; /** GSTR-1A before GSTR-1 is filed */ early?: string; hidden?: boolean;
}
// ---------------------------------------------------------------- the annual returns

/** GSTR-9, GSTR-9C and DRC-03 follow on each other. What holds a step up comes with it. */
export interface ChainStep { code: "GSTR9" | "GSTR9C" | "DRC03"; name: string; state: "DONE" | "OPEN" | "BLOCKED" | "NOT_NEEDED" | "UNKNOWN"; why: string; waits?: string; return: number | null; due_date: string | null; action: string; amount: string | null; on?: string; challan?: number | null; breakup?: Record<string, Record<string, string>> }
export interface AnnualLine { registration: number; gstin: string; trade_name: string; client: number; client_name: string; steps: ChainStep[]; at: string; held_up: string }
export interface AnnualPipeline { fy: string; years: string[]; on: string; due_date: string | null; rows: AnnualLine[]; counts: Record<string, Record<string, number>> }
type Amounts = Record<"value" | "igst" | "cgst" | "sgst" | "cess", string>;
export interface Earlier extends Amounts { source: string; name: string; party: string; date: string; return: string; why: string }
/** A document of the year that was declared in the returns of the next one. */
export interface FoundLater extends Earlier { kind: string; filed_on: string | null; line: string; table: string; ref: string; standing: string; paid: boolean; counts?: boolean; confirmed?: boolean; changed?: boolean; can?: boolean }
export interface NextYear {
  label: string; period: string; window: string; filed_until?: string | null; frozen: boolean; over?: boolean; rows: FoundLater[]; totals: ({ table: string; ref: string } & Amounts)[]; earlier: Earlier[]; unknown?: Earlier[]; unconfirmed: number; lock: Lock | null;
  returns: { id: number; name: string; filed_on: string | null }[];
}
export interface Adjustment extends Partial<Amounts> { id: number; line: string; ref: string; doc_date: string; doc_no: string; reason: string }
export interface Adjustments { group: string; choices: Choice2[]; columns: Column[]; from: string; to: string; lock: Lock | null; note: string; rows: Adjustment[] }
export interface WholeForm { form: string; period: string; label: string; lock: Lock | null; tables: { title: string; columns: Column[]; rows: { ref: string; label: string; cells: Record<string, string> }[] }[]; reasons: { ref: string; label: string; text: string }[] }
export interface Party {
  role: string; title: string; fields: { name: string; label: string; value: string }[]; certificate_needed: boolean; problems: string[];
  certificate: { name: string; issuer: string; serial: string; from: string; to: string; has_pan: boolean; matches: boolean | null } | null;
}
export interface Certification { form: string; certification: string; law: string; lock: Lock | null; parties: Party[]; documents: { code: string; label: string; files: number; mb: number; held: { id: number; name: string; size: number }[] }[] }

export interface GstIssue { level: "error" | "warning" | "note"; text: string; form: string; return: number | null; schedule?: string; drift?: boolean; /** the notice such a difference brings */ compare?: string }
export interface NavLine { on: string; type: string; label: string; kind: string; quarterly: boolean; return_here: boolean; selected: boolean }
/** What a click on a line, a stage or a menu entry does. The server says it, the screen carries it out. */
export interface Way { title: string; text: string[]; url: string; also: { label: string; go: Go } | null }
export interface Tick { key: string; label: string; on: boolean; /** there are rows in it: it cannot be unticked */ held: boolean; says?: string }
export interface MainRow {
  id: string; kind: "blank" | "note" | "line" | "section" | "choose" | "tick" | "ask" | "amount"; code: string; label: string; level: number; red: boolean; bold: boolean; help: string; go: Go | null; value: string | null; entered: boolean;
  columns: ({ ref: string; count: number | null } & Record<"value" | "igst" | "cgst" | "sgst" | "cess", string | null>) | null; stage: { label: string; title: string; late: boolean; go: Go } | null; tick: { on: boolean; ask: string } | null;
  ask: { code: string; options: Choice2[]; value: string } | null; /** why it cannot be used */ off: string; title: string; choice?: { all: string; none: string; items: Tick[]; form: string; on: string }; form?: string; on?: string; key?: string; download?: boolean; excel?: boolean; now?: boolean;
}
export interface Picker { title: string; periods: { on: string; type: string; label: string; selected: boolean }[]; year: { on: string; type: string; selected: boolean; label: string; title: string } | null; of_year: boolean }
export interface MenuEntry { line?: true; key: string; label: string; /** the words a label with a dash in front carries on with */ lead: string; go: Go | null; hint: string; enabled: boolean; why: string; badge: string; sub: MenuEntry[] | null; checked: boolean | null }
export interface Menus { period: string; on: string; type: string; gstin: string; bar: MenuEntry[]; excel: Record<string, MenuEntry[]>; download: Record<string, MenuEntry[]>; books: MenuEntry[] }
export interface ListOf { code: string; name: string; entries: { id: number; order: number; label: string; stored: string; from: string; to: string | null; source: string }[] }
export interface WindowSettings { title: string; client: string; columns: { key: string; label: string }[]; sections: { title: string; rows: { code: string; key: string; label: string; about: string; options: Choice2[]; holds: string; off: boolean; cells: Record<string, { value: string | null; can: boolean; why: string } | undefined> }[] }[] }
export interface GstScreen {
  /** the lines of the screen, the dropdown of the month, the menus, and what this person has open */ rows: MainRow[]; picker: Picker | null; menus: Menus | null; view: Record<"view_tax_columns" | "view_goods" | "view_warnings", boolean>;
  registration: { id: number; gstin: string; trade_name: string; client: number; client_name: string; state: string; status: string; einvoice_from: string | null; others: { id: number; gstin: string }[] };
  fy: string; years: string[]; nav: NavLine[]; surface: "REGULAR" | "COMPOSITION" | "ANNUAL" | "NONE"; kind: string; scheme: string; period?: string; on?: string; type?: string; message: string; forms: FormLine[]; issues: GstIssue[]; settings: Shown[];
  columns: Column[]; can_undo_filed: boolean; return_on?: string; waiting_imports: ImportHead[]; inward: Inward[];
  payment?: { label: string; due_date: string | null; paid_on: string | null; amount: string | null; method: string; challan_no: string; on: string };
  opt_out?: { label: string; on: boolean; from: string | null; earliest: string; latest: string; period: string }; footnotes?: string[]; /** what was written beside the return */ remarks: { footnotes: number; pending: number; open: number } | null; quarterly_note: string;
  tasks: { open: number; late: number }; /** the annual screen: the books against GSTR-2A and 2B, and why GSTR-9 is not open yet */ yearly?: YearlyLines[]; season?: string;
}
export interface YearlyLines { key: string; label: string; fetched: boolean; missing: string[]; rows: { part: string; label: string; count: number; books: number; note: string; value: string | null; igst: string | null; cgst: string | null; sgst: string | null; cess: string | null }[] }

// ---------------------------------------------------------------- the menu Forms and what is behind it

export interface Go {
  to: string; form?: string; on?: string; type?: string; kind?: string; path?: string; line?: string; key?: string; part?: string; option?: string; origin?: "FILE" | "PORTAL"; overwrite?: boolean; as?: "docx" | "xlsx"; data?: boolean; url?: string; show?: string; source?: string; window?: Way;
}
interface OfReg { id: number; gstin: string; trade_name: string; client: number; client_name: string }
export type CellKind = "text" | "amount" | "number" | "count" | "date";
export interface PaperTable { title: string; note: string; columns: { label: string; kind: CellKind }[]; more: number; rows: { cells: (string | number | null)[]; kind: "" | "total" | "heading" }[] }
export interface GstPaper { registration: OfReg; on: string; type: string; kind: string; title: string; sub: string[]; notes: string[]; flag: string; mark: string; made_at: string; tables: PaperTable[] }
export interface Guide { period: string; general: string[]; forms: { form: string; name: string; period: string; due_date: string | null; optional: boolean; about: string[]; words: string[]; no_return_at: string; replaces: boolean; tables: { label: string; ref: string; notes: string[] }[] }[] }
export interface YearLine { form: string; name: string; period: string; on: string; type: string; return: number | null; filed_on: string | null; arn: string; here: boolean; read_at: string | null; import: number | null; import_status: string; over: boolean; can: boolean; why: string }
export interface YearData { registration: OfReg; fy: string; rows: YearLine[]; missing: number; unfiled: number; not_connected: string; groups: { key: string; label: string; forms: string[] }[] }
export type TaskState = "OPEN" | "FILED" | "NOT_NEEDED";
export interface GstTask {
  id: number; kind: string; name: string; where: string; registration: number; gstin: string; client: number; client_name: string; start: string; end: string; label: string; event: string; event_on: string | null; due_date: string | null;
  status: TaskState; status_label: string; late: boolean; days: number | null; filed_on: string | null; arn: string; reference: string; note: string; files: { id: number; name: string; size: number; at: string }[];
}
export interface TaskKind { kind: string; name: string; about: string; where: string; law: string; /** what the day is called the due date is counted from */ event: string; notice: boolean; on_a_day: boolean; note: string; fy: string; periods: { start: string; end: string; label: string; due_date: string | null }[] }
export interface TaskHint { kind: string; name: string; start: string; end: string; label: string; event_on: string | null; text: string }
export interface TaskBook { tasks: GstTask[]; kinds: TaskKind[]; hints: TaskHint[]; on: string; period: string; flag: string }
export interface FirmTasks { rows: GstTask[]; counts: Record<TaskState, number>; late: number; more: number; kinds: { kind: string; name: string }[]; flag: string }

export interface GstHome {
  registration: { id: number; gstin: string; trade_name: string; status: string; others: { id: number; gstin: string }[] }; client: { id: number; name: string; mobile: string }; fy: string; years: string[]; on: string; kind: string; types: Choice2[]; type: string; category: string; categories: Choice2[]; /** every year of GST; off: the GSTIN was not registered in it */ all_years: { value: string; label: string; off: boolean }[];
  /** null: not for this taxpayer. `from`: the quarters from which it can be changed */ quarterly: { label: string; on: boolean; /** from which quarter to the end of the year; from: null where it cannot begin any more */ spans: { value: string; label: string; from: string | null }[]; span: string; values: { yes: string; no: string }; since: string | null; from: Choice2[]; allowed: boolean | null; why: string; current: string | null } | null;
  forms: { form: string; name: string; note: string; filed: number; due: number }[]; lists: { kind: MasterKind; label: string; count: number }[];
}
export interface Remark { id: number; kind: "FOOTNOTE" | "PENDING"; number: number; text: string; at: string; by: string; cleared_at: string | null; cleared_by: string }
export interface Remarks { period: string; on: string; type: string; footnotes: Remark[]; pending: Remark[]; detail?: string }
export interface HsnCheck { rows: { origin: string; code: string; said: string; supplied_to: string; gst_rate: string; taxable_value: string; wrong: string[] }[]; also: string[]; wrong: number; ok: boolean; said: string }
/** The same for every table of a return: rows that are added as well, and what was not taken. */
export interface WholeExcel extends FormExcel { rows: { table: string; grid: string; label: string; columns: string[]; lines: string[][] }[]; refused?: { label: string; text: string }[] }
export interface FormExcel { changes: { key: string; row: string; column: string; old: string | null; new: string }[]; left: number; done: boolean }

// ---------------------------------------------------------------- imports

/** One way to get data into a form: from a file somebody has, or from what the portal holds. */
export interface Offer { kind: string; form: string; origin: "FILE" | "PORTAL"; group: string; label: string; hint: string; accept: string; several: boolean; /** no file: sheets to type in */ typed: boolean; on: string; parts: { label: string; on: string }[] }
export interface Inward { source: string; label: string; on: string; period: string; count: number; imports: Offer[] }
export interface Exception { field: string; figure: string; reason: string; todo: string; why?: string; rows?: number[] }
export interface Outcome {
  tables?: { dest: string; label: string; new: number; same: number; replaced: number; kept: number }[]; overwrite?: boolean; clear?: boolean; left?: number; replaced_rows?: Replaced[]; removed_rows?: { table: string; name: string }[]; /** what became of the reconciliation it belongs to */ reconciled?: string[];
}
export interface ImportHead {
  id: number; kind: string; kind_label: string; form: string; form_label: string; registration: number; gstin: string; client: number; client_name: string; period: string; on: string; type: string; origin: "FILE" | "PORTAL"; origin_label: string; typed: boolean; name: string;
  status: "waiting" | "columns" | "parsed" | "refused" | "failed" | "posted" | "discarded"; status_label: string; error: string; created_at: string; by: string; left: number; outcome: Outcome; return: number | null; waiting?: SignIn | null;
}
export interface SignIn { id: number; gstin: string; portal: string; state: string; asked_for: string; picture: string; expires_at: string | null; answer: string }
export interface MapEntry { column: string; to: string; rate: string; how: "" | "suggested" | "structure" | "saved" | "chosen"; sample: string; needs_rate: boolean }
export interface MapStep {
  sheets: string[]; sheet: string; row: number; found: boolean; by_hand: boolean; preview: { number: number; cells: string[] }[]; no_gstin: boolean; setting: string; entries: MapEntry[]; to: Choice2[]; rates: string[]; undecided: string[]; missing: string[];
  saved: { version: number; change: string; at: string; by: string } | null;
}
export interface GridColumn { name: string; label: string; kind: string; options: ListOption[]; read_only: boolean; asked: boolean; hint: string; /** printed over the heading */ above?: string }
/** An entry of a dropdown. fills: what choosing it puts into other cells of the row too. */
export interface ListOption extends Choice2 { note?: string; fills?: Record<string, string> }
export interface ChangeOf { label: string; old: string; new: string }
export interface StagedLine {
  key: string; kind: "line" | "sum"; cells: Record<string, string>; formulas: Record<string, string> | null; raw: number[]; used: number[]; doc: string; problem: string; todo: string; reason: string; final: boolean; asked: string[]; dropped: boolean; late: boolean; can_late: boolean;
  typed: string[]; place: string; state: "" | "NEW" | "SAME" | "DIFFERS"; changes: ChangeOf[]; notes: string[]; goes_to: string;
  /** Two lists side by side: whose row it is, whether it is answered here, and the columns that are not the same on the other side */
  side?: string; /** the only cells of this row that can be typed in */ can?: string[]; tone?: "portal" | "books"; open?: boolean; broke?: string[]; pair_end?: boolean;
}
export interface StagedBlock {
  key: string; title: string; editable: boolean; formulas: boolean; columns: GridColumn[]; rows: StagedLine[]; total: Record<string, string>;
  /** a sheet to type in: a line is named by its number, and there is always room below */ sheet?: { prefix: string; most: number } | null; sides?: boolean; /** what the first column is called there */ side_label?: string; /** the first column is only a handle */ bare?: boolean; /** how many of the first columns do not scroll away */ fixed?: number;
  /** there is an empty row at the end. next: its number; can: the cells of a new row */ spare?: { next: number; can: string[] };
}
export interface Replaced { dest: string; table: string; name: string; changes: ChangeOf[]; sent: boolean }
export interface Going { new: number; same: number; differs: number; fix: number; out: number; replaces: Replaced[]; removes: { dest: string; table: string; name: string; sent: boolean }[]; confirm: string }
export interface GstImport extends ImportHead {
  notice: string; exceptions: Exception[]; reasons: Record<string, string>; parts: { id: number; label: string; name: string; here: boolean; error: string; asked: number | null }[]; step: "columns" | "rows" | "report" | "stopped"; columns?: MapStep;
  tabs?: { key: string; label: string; count: number }[]; tab?: string; blocks?: StagedBlock[]; asked?: { name: string; label: string; count: number }[]; going?: Going; will_report?: Exception[]; defaults?: { overwrite: boolean; clear: boolean }; by_table?: { dest: string; label: string; new: number; same: number; differs: number }[];
  sections: { name: string; label: string; headings: string[] }[]; filled?: number;
}
export type CellChange = { key: string; column: string; value: string } | { key: string; dropped: boolean } | { key: string; late: boolean };
export type MapChange = { column: string; to?: string; rate?: string; agree?: boolean };
export interface RawRecords { section: string; headings: string[]; rows: { number: number; part: string; cells: string[] }[] }
export interface LogLine { at: string; user: string; line: string; what: string; column: string; old: string; new: string; note: string }
export interface Changed {
  return: number; form: string; form_label: string; period: string; read_at: string | null; read_note: string; lost_irn: { table: string; id: number; name: string; irn_was: string }[]; refused: { table: string; id: number; name: string; error: string }[];
  rows: { table: string; schedule: string; label: string; id: number; name: string; party: string; state: string; state_label: string; sent_at: string | null; error: string; changes: ChangeOf[]; note: string; irn: string; action: string }[];
}
export interface InwardList {
  source: string; label: string; period: string; note: string; total: Record<string, string>;
  rows: { id: number; kind: string; supplier: string; gstin: string; no: string; date: string; value: string; state: string; reverse_charge: boolean; amended: boolean; original_no: string; credit: string; why: string; filed_on: string | null; lines: Record<string, string | null>[] }[];
}

// ---------------------------------------------------------------- GSTR-2B against the books

export interface Warned { level: "error" | "warning"; notice: string; text: string }
export interface Fetched { at: string; by?: string; made_on?: string; count?: number }
/** For the line of GSTR-2B on the return screen. */
export interface ReconSummary {
  fetched: Fetched | null; fetched_said: string; action: "FETCH" | "RECONCILE"; label: string; waiting: number; begun: boolean; books: number; counts: { key: string; label: string; count: number }[]; completed_at: string | null; open: number; total: Record<string, string> | null;
}
export interface ReconRow {
  key: string; id: number; origin: "TWOB" | "BOOKS"; /** INV, CN, DN, BOE, ISD */ kind: string; cells: Record<string, string>; typed: string[]; open: boolean; status: string; status_label: string; reason: "" | "TAX" | "INVOICE_DETAILS"; differs: string[]; partner: number | null; document: number | null; notes: string[]; remedy: string;
  can_part: boolean; apart: boolean; upstream_action: string; upstream_action_on: string | null; /** the cells that can be typed in, in the window of a table */ can?: string[];
}
/** A row that was typed: what became of it. */
export interface TypedRow { ok: boolean; problem: string; field: string; missing: string[]; cells: Record<string, string> }
/** A row of the yearly check: read only, with the month it can be answered in. */
export type YearRow = Pick<ReconRow, "key" | "id" | "origin" | "cells" | "typed" | "open" | "status" | "status_label" | "reason" | "differs" | "partner" | "notes" | "can"> & { month: { on: string; label: string } | null };
export interface YearWindow {
  key: string; name: string; short: string; fy: string; on: string; part: string; title: string; view: string; says: string; steps: ReconStep[]; views: ReconStep[]; others: ReconStep[]; tolerance: Tolerance; fixed: number; columns: GridColumn[]; rows: YearRow[]; more: number;
  total: Record<string, string>; missing: string[]; none: boolean; said: string; summary: Omit<NonNullable<Recon["summary"]>, "total"> | null;
}
export interface ReconStep { key: string; number?: number; label: string; says: string; count: number; open: number }
export interface SummaryLine { key: string; label: string; values: Record<string, string>; kind: string }
export interface Tolerance { value: string; value_label: string; scope: string; scope_label: string; differs: boolean; chain: { scope: string; label: string; value: string }[] }
export interface Recon {
  registration: Party; period: string; on: string; type: string; fetched: Fetched | null; fetched_said: string; action: "FETCH" | "RECONCILE"; action_label: string; fetch: { offers: Offer[]; not_connected: string }; books: { period: string; on: string; count: number; imports: Offer[] }[];
  tolerance: Tolerance; lock: Lock | null; ims: ImsCounts | null; begun: boolean; stale: boolean; told: string[]; return: { id: number | null; name: string; period: string }; waiting: number; compared: { books: string; twob: string; rule: string }[]; blind_spot: string; year_on: string;
  /** the list in Others, and the notes received, which have no steps */ others: ReconStep[]; notes: ReconStep | null; fixed: number; /** the period pending rows come from; blank: none before */ before: string;
  steps: ReconStep[]; views: ReconStep[]; view: string; says?: string; rows: ReconRow[]; columns: GridColumn[]; total: Record<string, string>; worked_at: string | null; completed_at: string | null; completed_by: string; brought?: { count: number; pending: number; text: string }; open?: number; filled?: number;
  /** the table it is the window of, and the note that stands below it */ table: string; note: string; /** an empty row at the end */ spare?: boolean; needed?: string[]; suppliers?: ListOption[]; typed?: Record<string, TypedRow>; made?: (number | string)[];
  summary: { columns: Column[]; defaults: string[]; footnote: string; unanswered: number; rows: SummaryLine[]; parts: SummaryLine[]; total: SummaryLine; note: string } | null;
}
/** The Invoice Management System: the answers to the documents of the suppliers, and those of the customers. */
export type ImsAnswer = "ACCEPT" | "REJECT" | "PENDING" | "NONE";
export type ImsReduce = Record<number, Record<string, string>>;
export interface ImsNote { row: number; name: string; doc_no: string; party_name: string; tax: Record<string, string>; reduce: Record<string, string> | null; remarks: string }
export interface ImsCounts { count: number; open: number; accept: number; reject: number; pending: number; unsent: number; waiting: number; out_of_date: string; draft_on: string }
export interface ImsRow {
  key: string; id: number | string; side: string; kind: string; action: string; unsent: boolean; open: boolean; party: string; notes: string[]; suggested: { action: "ACCEPT" | "REVIEW"; why: string } | null; lowers: boolean; blocked: Partial<Record<ImsAnswer, string>>; cells: Record<string, string>;
}
export interface Ims {
  registration: Party; period: string; on: string; type: string; side: "IN" | "OUT"; used: boolean; why: string; lock: Lock | null; told: string[]; rows: ImsRow[]; columns: GridColumn[]; fixed: number; says: string[]; counts: ImsCounts | null; fetch: { offers: Offer[]; not_connected: string } | null;
  waiting: number; draft_on: string | null; answer_until: string | null; out_of_date: string; reset: number; by_hand: number;
}
export interface Party { id: number; gstin: string; trade_name: string; client: number; client_name: string }
export interface PurchaseOf { doc_kind: string; counterparty_gstin: string; counterparty_name: string; doc_no: string; doc_date: string; place_of_supply: string; reverse_charge: boolean; invoice_value: string }
export interface Purchase {
  row: number; period: string; purchase: PurchaseOf & { lines: Record<string, string>[] }; twob: (PurchaseOf & Record<string, string | boolean>) | null; differs: string[]; kinds: Choice2[]; reverse: { value: string; label: string }[]; states: Choice2[]; rates: string[];
}
export interface ComparedRow { key: string; label: string; first: Record<string, string>; second: Record<string, string>; difference: Record<string, string>; note: string; total: boolean }
export interface Comparison {
  registration: Party; period: string; on: string; return: number | null; filed_on: string | null; ignored: string;
  tables: { notice: string; about: string; title: string; first: string; second: string; columns: Column[]; rows: ComparedRow[]; differs: string[]; level: "ok" | "warning" | "error"; text: string; notes: string[] }[];
}
export interface OnlyIn2a {
  registration: Party; year: string; on: string; seen: number; missing: string[]; columns: Column[]; total: Record<string, string>;
  rows: ({ id: number; kind: string; supplier: string; gstin: string; no: string; date: string; filed_on: string | null; amended: boolean; reverse_charge: boolean; sign: number; books: string } & Record<string, string | number | boolean | null>)[];
}

export type MasterKind = "items" | "customers" | "suppliers";
export interface Entry { id: number; warnings?: string[]; [field: string]: unknown }
export interface Master { client: number; client_name: string; kind: MasterKind; entries: Entry[]; lists: Record<string, ListEntry[]> }

const recon = (reg: number, on: string, tail = "", view = "", table = "") => `/gst/registrations/${reg}/reconciliation${tail}?${new URLSearchParams({ on, ...(view ? { view } : {}), ...(table ? { table } : {}) })}`;
const ims = (reg: number, on: string, tail = "", more: Record<string, string> = {}) => `/gst/registrations/${reg}/ims${tail}?${new URLSearchParams({ on, ...more })}`;
const remarksOf = (reg: number, on: string, type: string) => `/gst/registrations/${reg}/remarks?${new URLSearchParams({ on, ...(type ? { type } : {}) })}`;
const month = (m?: string) => (m ? `?month=${m}` : "");
const settingsOf = (scope: string, of: { client?: number; ret?: number }) => `/gst/settings?scope=${scope}${of.client ? `&client=${of.client}` : ""}${of.ret ? `&return=${of.ret}` : ""}`;

/** What is blank is left out of an address. */
/** The reason without the names of the server's settings: those are for whoever runs the server. */
export const plainWhy = (t: string) => t.replace(/ \(CAMITRA[^)]*\)/, "");
const asked = (x: Record<string, string>) => new URLSearchParams(Object.entries(x).filter(([, v]) => v));

export const gst = {
  registrations: () => http.get<RegistrationList>("/gst/registrations"),
  registration: (id: number) => http.get<Registration>(`/gst/registrations/${id}`),
  ofClient: (client: number) => http.get<Registration[]>(`/clients/${client}/gst`),
  register: (client: number, data: Values) => http.post<Registration>(`/clients/${client}/gst`, data),
  setHeld: (id: number, data: Values) => http.post<Registration>(`/gst/registrations/${id}`, data),

  screen: (id: number, on?: string, type?: string) => http.get<GstScreen>(`/gst/registrations/${id}/screen?${new URLSearchParams({ ...(on ? { on } : {}), ...(type ? { type } : {}) })}`),
  home: (id: number, fy = "") => http.get<GstHome>(`/gst/registrations/${id}/home${fy ? `?fy=${fy}` : ""}`),
  remarks: (id: number, on: string, type: string) => http.get<Remarks>(remarksOf(id, on, type)),
  addRemark: (id: number, on: string, type: string, kind: string, text: string) => http.post<Remarks>(remarksOf(id, on, type), { kind, text }),
  changeRemark: (remark: number, data: { text: string } | { cleared: boolean }) => http.patch<Remarks>(`/gst/remarks/${remark}`, data),
  remarksExcel: (id: number, on: string, type: string) => openFile(`${remarksOf(id, on, type)}&as=xlsx`, "", true),
  dropRemark: (remark: number) => http.del<Remarks>(`/gst/remarks/${remark}`),
  open: (id: number, form: string, day: string) => http.post<{ id: number }>(`/gst/registrations/${id}/returns`, { form, day }),
  options: (ret: number, data: { schedules?: string[] | null; /** only this half of the list was chosen */ part?: "amend" | "items"; autofill?: boolean; nil?: boolean; pay_on?: string | null; optional_items?: boolean; with_9c?: boolean | null; /** the section is out of sight, its data stays */ hidden?: boolean; /** answers to the questions of the form */ answers?: Record<string, string> }) => http.post<{ notes: string[] }>(`/gst/returns/${ret}/options`, data),
  close: (ret: number) => http.del<void>(`/gst/returns/${ret}/options`),
  filed: (ret: number, filed_on: string, arn: string) => http.post<void>(`/gst/returns/${ret}/filed`, { filed_on, arn }),
  notFiled: (ret: number, reason: string) => http.del<void>(`/gst/returns/${ret}/filed?${new URLSearchParams({ reason })}`),
  move: (ret: number, m?: string) => http.post<{ moved: number; to: string; stayed: string[] }>(`/gst/returns/${ret}/move`, { month: m }),
  optOut: (id: number, from: string) => http.post<void>(`/gst/registrations/${id}/opt-out`, { from }),
  backIn: (id: number, since: string) => http.del<void>(`/gst/registrations/${id}/opt-out?since=${since}`),

  schedule: (ret: number, key: string, m?: string) => http.get<Schedule>(`/gst/returns/${ret}/schedules/${key}${month(m)}`),
  add: (ret: number, key: string, grid: string, values: Values, m?: string, anyway = false) => http.post<Schedule>(`/gst/returns/${ret}/schedules/${key}${month(m)}`, { grid, values, ...(anyway ? { anyway } : {}) }),
  change: (ret: number, key: string, grid: string, row: GridRow, values: Values, m?: string) => http.patch<Schedule>(`/gst/returns/${ret}/schedules/${key}/${row.row_id}/${row.line_no}${month(m)}`, { grid, values }),
  remove: (ret: number, key: string, grid: string, row: GridRow, m?: string) => http.del<Schedule>(`/gst/returns/${ret}/schedules/${key}/${row.row_id}/${row.line_no}?grid=${grid}${m ? `&month=${m}` : ""}`),
  keep: (ret: number, key: string, grid: string, row: GridRow, m?: string) => http.post<Schedule>(`/gst/returns/${ret}/schedules/${key}/${row.row_id}/${row.line_no}${month(m)}`, { grid }),
  known: (ret: number, key: string, grid: string, doc_no: string) => http.get<Known>(`/gst/returns/${ret}/schedules/${key}/known?${new URLSearchParams({ grid, doc_no })}`),
  removeMany: (ret: number, key: string, grid: string, rows: number[], m?: string) => http.post<Schedule>(`/gst/returns/${ret}/schedules/${key}/delete${month(m)}`, { grid, rows }),
  /** Takes the last step in a table back, or does it again. For a form with fixed rows the same, by its own name. */
  undo: (ret: number, key: string, redo: boolean) => http.post<{ said: string }>(`/gst/returns/${ret}/schedules/${key}/undo`, { redo }),
  /** What is missing in a block of the HSN-wise summary at a rate, entered as one of the goods or services. */
  hsnRest: (ret: number, data: { side: string; gst_rate: string; item_id: string; quantity: string }) => http.post<Schedule>(`/gst/returns/${ret}/hsn-rest`, data),
  /** The invoices a credit or debit note can be about. */
  invoicesOf: (ret: number, table: string, gstin: string, note_on: string, q: string) => http.get<{ rows: InvoiceOf[]; more: boolean }>(`/gst/returns/${ret}/invoices?${new URLSearchParams({ table, gstin, note_on, q })}`),
  hsnCheck: (ret: number) => http.get<HsnCheck>(`/gst/returns/${ret}/hsn-check`),
  originals: (ret: number, table: string, q: string, schedule = "") => http.get<Originals>(`/gst/returns/${ret}/originals?${new URLSearchParams({ table, q, schedule })}`),
  amend: (ret: number, table: string, original: Values) => http.post<{ table: string; id: number; name: string; rates: number; warnings: string[] }>(`/gst/returns/${ret}/amend`, { table, original }),
  correct: (ret: number, data: Record<string, unknown>) => http.post<{ out: { name: string }; in: { name: string }; warnings: string[] }>(`/gst/returns/${ret}/amend`, data),

  filing: (ret: number) => http.get<Filing>(`/gst/returns/${ret}/filing`),
  /** One step of the return. With a file (an error report, the filed PDF, what the portal holds) it goes as a form. */
  step: (ret: number, step: string, data: Record<string, string | boolean | undefined> = {}, file?: File | null) => {
    if (!file) return http.post<Stepped>(`/gst/returns/${ret}/filing/${step}`, data);
    const f = new FormData();
    Object.entries(data).forEach(([k, v]) => { if (v !== undefined) f.append(k, String(v)); });
    f.append("file", file);
    return http.upload<Stepped>(`/gst/returns/${ret}/filing/${step}`, f);
  },
  stopWaiting: (request: number, note: string) => http.post<unknown>(`/gst/requests/${request}`, { note }),
  kept: (id: number) => http.get<Kept>(`/gst/kept/${id}`),
  keptSeen: (id: number) => http.post<Kept>(`/gst/kept/${id}`),
  keptExcel: (id: number) => openFile(`/gst/kept/${id}/excel`, "", true),
  keptFile: (id: number) => openFile(`/gst/kept/${id}/file`, "", true),
  challans: (reg: number, ret?: number) => http.get<Challans>(`/gst/registrations/${reg}/challans${ret ? `?ret=${ret}` : ""}`),
  challanDraft: (reg: number, of: { ret?: number; on?: string }) => http.post<ChallanDraft>(`/gst/registrations/${reg}/challans`, { draft: true, ...of }),
  makeChallan: (reg: number, data: Record<string, unknown>) => http.post<GstChallan>(`/gst/registrations/${reg}/challans`, data),
  payChallan: (id: number, data: Values) => http.post<GstChallan>(`/gst/challans/${id}`, data),
  dropChallan: (id: number) => http.del<void>(`/gst/challans/${id}`),

  imports: (reg: number) => http.get<ImportHead[]>(`/gst/registrations/${reg}/imports`),
  takeIn: (reg: number, o: Offer, files: { file: File; on?: string }[], more: { table?: string; anyway?: boolean } = {}) => {
    const f = new FormData();
    Object.entries({ form: o.form, on: o.on, kind: o.kind, origin: o.origin, table: more.table ?? "", anyway: more.anyway ? "yes" : "" }).forEach(([k, v]) => f.append(k, v));
    files.forEach((x) => { f.append("files", x.file); if (x.on) f.append("parts", x.on); });
    return http.upload<ImportHead>(`/gst/registrations/${reg}/imports`, f);
  },
  ask: (reg: number, o: Offer) => http.post<ImportHead>(`/gst/registrations/${reg}/ask`, { form: o.form, on: o.on, kind: o.kind }),
  /** The user name a GST Suvidha Provider signs in with. No password is sent: the taxpayer gets a one-time password. */
  portalLogin: (reg: number) => http.get<PortalLoginState>(`/gst/registrations/${reg}/credentials/GSP`),
  savePortalLogin: (reg: number, username: string) => http.put<PortalLoginState>(`/gst/registrations/${reg}/credentials/GSP`, { username }),
  removePortalLogin: (reg: number) => http.del<PortalLoginState>(`/gst/registrations/${reg}/credentials/GSP`),
  signIn: (s: SignIn, code: string) => http.post<{ waiting?: SignIn }>(s.answer.replace(/^\/api/, ""), { code }),
  check: (request: number) => http.post<unknown>(`/gst/requests/${request}/check`),
  imported: (id: number, tab = "") => http.get<GstImport>(`/gst/imports/${id}${tab ? `?tab=${encodeURIComponent(tab)}` : ""}`),
  editImport: (id: number, changes: CellChange[], tab: string, keep: string[]) => http.patch<GstImport>(`/gst/imports/${id}`, { changes, tab, keep }),
  discardImport: (id: number) => http.del<void>(`/gst/imports/${id}`),
  assign: (id: number, data: { changes?: MapChange[]; sheet?: string; row?: number; go?: boolean; back?: boolean }) => http.post<GstImport>(`/gst/imports/${id}/columns`, data),
  usual: (id: number, tab: string, keep: string[], columns?: string[]) => http.post<GstImport>(`/gst/imports/${id}/usual`, { tab, keep, columns }),
  addPart: (id: number, part: number, file: File) => { const f = new FormData(); f.append("part", String(part)); f.append("file", file); return http.upload<GstImport>(`/gst/imports/${id}/files`, f); },
  commitImport: (id: number, data: { overwrite?: boolean; clear?: boolean; confirm?: string; anyway?: boolean }) => http.post<GstImport>(`/gst/imports/${id}/commit`, data),
  records: (id: number, section: string) => http.get<RawRecords>(`/gst/imports/${id}/records?section=${encodeURIComponent(section)}`),
  importLog: (id: number) => http.get<LogLine[]>(`/gst/imports/${id}/log`),
  inward: (reg: number, source: string, on: string) => http.get<InwardList>(`/gst/registrations/${reg}/documents?${new URLSearchParams({ source, on })}`),
  /** data: only the rows. filled and empty: the format, with its dropdowns, with or without the rows. */
  excel: (reg: number, form: string, on: string, table: string, how: "data" | "filled" | "empty") => openFile(`/gst/registrations/${reg}/excel?${new URLSearchParams({ form, on, table, data: how === "empty" ? "0" : "1", ...(how === "data" ? { plain: "1" } : {}) })}`, "", true),
  /** Rows from Excel, as their texts. What was not taken comes back with the reason. */
  paste: (ret: number, key: string, data: { grid: string; columns: string[]; lines: string[][]; overwrite: boolean; anyway: boolean }, m?: string) => http.post<{ now: Schedule; taken: number; refused: Refused[]; kept?: number | null }>(`/gst/returns/${ret}/schedules/${key}/paste${month(m)}`, data),
  /** What a row would come to. Nothing is saved. */
  tryRow: (ret: number, key: string, grid: string, values: Values, m?: string) => http.post<{ values: Record<string, string> }>(`/gst/returns/${ret}/schedules/${key}/try${month(m)}`, { grid, values }),
  changed: (ret: number) => http.get<Changed>(`/gst/returns/${ret}/changed`),
  recon: (reg: number, on: string, view: string, table: string) => http.get<Recon>(recon(reg, on, "", view, table)),
  match: (reg: number, on: string, view: string, table: string) => http.post<Recon>(recon(reg, on, "", view, table)),
  answer: (reg: number, on: string, view: string, table: string, changes: { row: number; column: string; value: string }[], keep: number[]) => http.patch<Recon>(recon(reg, on, "", "", table), { changes, view, keep }),
  answerBlank: (reg: number, on: string, view: string, table: string, value: string) => http.patch<Recon>(recon(reg, on, "", "", table), { blank: value, view }),
  bringPending: (reg: number, on: string, view: string, table: string) => http.post<Recon>(recon(reg, on, "/pending", view, table)),
  /** purchases typed into the table, typed over or taken out. try: only what would be filled in and what is missing */
  typePurchases: (reg: number, on: string, view: string, table: string, rows: ({ key: string; cells: Record<string, string> } | { key: string; drop: true })[], keep: number[], replace = false) => http.post<Recon>(recon(reg, on, "/typed", "", table), { rows, view, keep, replace }),
  tryPurchase: (reg: number, on: string, table: string, key: string, cells: Record<string, string>) => http.post<{ typed: Record<string, TypedRow> }>(recon(reg, on, "/typed", "", table), { rows: [{ key, cells }], try: true }),
  complete: (reg: number, on: string, view: string, table: string, done: boolean) => (done ? http.post<Recon>(recon(reg, on, "/complete", view, table)) : http.del<Recon>(recon(reg, on, "/complete", view, table))),
  tellApart: (reg: number, on: string, view: string, table: string, row: number, apart: boolean) => (apart ? http.post<Recon>(recon(reg, on, `/rows/${row}/apart`, view, table)) : http.del<Recon>(recon(reg, on, `/rows/${row}/apart`, view, table))),
  tolerance: (reg: number, on: string, view: string, table: string, scope: string, value: string | null) => http.put<Recon>(recon(reg, on, "/tolerance", view, table), { scope, value }),
  ims: (reg: number, on: string, side: string) => http.get<Ims>(ims(reg, on, "", { side })),
  imsAnswer: (reg: number, on: string, changes: { row: number; column: string; value: string }[], reduce?: ImsReduce) => http.patch<Ims>(ims(reg, on), { changes, reduce }),
  imsMany: (reg: number, on: string, rows: number[], action: ImsAnswer, remarks: string | undefined, reduce?: ImsReduce) => http.post<Ims>(ims(reg, on, "/many"), { rows, action, remarks, reduce }),
  imsPending: (reg: number, on: string) => http.post<Ims>(ims(reg, on, "/pending")),
  imsSent: (reg: number, on: string, day: string) => http.post<Ims>(ims(reg, on, "/sent"), { day }),
  imsIssued: (reg: number, on: string, changes: { row: string; column: string; value: string }[]) => http.patch<Ims>(ims(reg, on, "/issued"), { changes }),
  imsFile: (reg: number, on: string, what: "SAVE" | "RESET") => openFile(ims(reg, on, "/file", { what }), "", true),
  imsExcel: (reg: number, on: string, side: string) => openFile(ims(reg, on, "/excel", { side }), "", true),
  imsLog: (reg: number, on: string, side: string) => http.get<LogLine[]>(ims(reg, on, "/log", { side })),
  reconLog: (reg: number, on: string) => http.get<LogLine[]>(recon(reg, on, "/log")),
  purchase: (reg: number, on: string, row: number) => http.get<Purchase>(recon(reg, on, `/rows/${row}/purchase`)),
  correctPurchase: (reg: number, on: string, view: string, table: string, row: number, data: Record<string, unknown>) => http.patch<Recon>(recon(reg, on, `/rows/${row}/purchase`, view, table), data),
  reconExcel: (reg: number, on: string, view: string, table: string) => openFile(recon(reg, on, "/excel", view, table), "", true),
  dropPurchase: (reg: number, on: string, view: string, table: string, row: number) => http.del<Recon>(recon(reg, on, `/rows/${row}/purchase`, view, table)),
  comparison: (reg: number, on: string) => http.get<Comparison>(`/gst/registrations/${reg}/comparison?on=${on}`),
  onlyIn2a: (reg: number, on: string) => http.get<OnlyIn2a>(`/gst/registrations/${reg}/only-in-2a?on=${on}`),

  annualPipeline: (fy: string) => http.get<AnnualPipeline>(`/gst/annual-pipeline${fy ? `?fy=${fy}` : ""}`),
  nextYear: (ret: number) => http.get<NextYear>(`/gst/returns/${ret}/next-year`),
  decide: (ret: number, sources: string[], counts: boolean | null) => http.post<NextYear>(`/gst/returns/${ret}/next-year`, { sources, counts }),
  adjustments: (ret: number, group: string) => http.get<Adjustments>(`/gst/returns/${ret}/adjustments/${group}`),
  addAdjustment: (ret: number, group: string, data: Values) => http.post<Adjustments>(`/gst/returns/${ret}/adjustments/${group}`, data),
  dropAdjustment: (ret: number, group: string, id: number) => http.del<Adjustments>(`/gst/returns/${ret}/adjustments/${group}/${id}`),
  putText: (ret: number, key: string, text: string) => http.put<void>(`/gst/returns/${ret}/text`, { key, text }),
  turnoverWay: (ret: number, value: string) => http.put<void>(`/gst/returns/${ret}/turnover-way`, { value }),
  whole: (ret: number) => http.get<WholeForm>(`/gst/returns/${ret}/whole`),
  hsnFromReturns: (ret: number) => http.post<{ rows: number }>(`/gst/returns/${ret}/hsn-from-returns`),
  certification: (ret: number) => http.get<Certification>(`/gst/returns/${ret}/certification`),
  putParty: (ret: number, role: string, values: Record<string, string>) => http.put<Certification>(`/gst/returns/${ret}/certification`, { role, values }),
  attachCertificate: (ret: number, role: string, file: File) => { const f = new FormData(); f.append("role", role); f.append("file", file); return http.upload<Certification>(`/gst/returns/${ret}/certificate`, f); },
  dropCertificate: (ret: number, role: string) => http.del<Certification>(`/gst/returns/${ret}/certificate?role=${role}`),
  addSupporting: (ret: number, code: string, file: File) => { const f = new FormData(); f.append("code", code); f.append("file", file); return http.upload<Certification>(`/gst/returns/${ret}/supporting`, f); },
  openSupporting: (ret: number, id: number) => openFile(`/gst/returns/${ret}/supporting/${id}`, "", true),
  dropSupporting: (ret: number, id: number) => http.del<Certification>(`/gst/returns/${ret}/supporting/${id}`),
  yearWindow: (reg: number, key: string, on: string, part: string, view: string) => http.get<YearWindow>(`/gst/registrations/${reg}/yearly/${key}?${asked({ on, part, view, window: "1" })}`),
  yearTolerance: (reg: number, key: string, on: string, part: string, view: string, scope: string, value: string | null) => http.put<YearWindow>(`/gst/registrations/${reg}/yearly/${key}?${asked({ on, part, view, window: "1" })}`, { scope, value }),
  yearExcel: (reg: number, key: string, on: string, part: string, view: string) => openFile(`/gst/registrations/${reg}/yearly/${key}?${asked({ on, part, view, as: "xlsx" })}`, "", true),

  /** What this person has open on the screen: it is remembered. */
  look: (key: string, on: boolean) => http.post<{ view: Record<string, boolean> }>("/gst/view", { key, on }),
  lists: () => http.get<{ on: string; can_change: boolean; lists: ListOf[] }>("/gst/lists"),
  windowSettings: (client?: number) => http.get<WindowSettings>(`/gst/settings/window${client ? `?client=${client}` : ""}`),
  putWindowSettings: (client: number | undefined, changes: { key: string; column: string; value: string | null }[]) => http.put<WindowSettings>(`/gst/settings/window${client ? `?client=${client}` : ""}`, { changes }),
  /** Every table of a return with fixed rows, each on its own sheet. */
  workbook: (ret: number, data: boolean) => openFile(`/gst/returns/${ret}/workbook?data=${data ? "1" : "0"}`, "", true),
  fromWorkbook: (ret: number, file: File, go: boolean) => { const f = new FormData(); f.append("file", file); if (go) f.append("go", "yes"); return http.upload<WholeExcel>(`/gst/returns/${ret}/workbook`, f); },
  guide: (reg: number, on: string, type: string) => http.get<Guide>(`/gst/registrations/${reg}/guide?${asked({ on, type })}`),
  paper: (reg: number, kind: string, on: string, type: string) => http.get<GstPaper>(`/gst/registrations/${reg}/papers/${kind}?${asked({ on, type })}`),
  paperFile: (reg: number, kind: string, on: string, type: string, as: "xlsx" | "docx") => openFile(`/gst/registrations/${reg}/papers/${kind}?${asked({ on, type, as })}`, "", true),
  yearData: (reg: number, on: string) => http.get<YearData>(`/gst/registrations/${reg}/year-data?${asked({ on })}`),
  askYear: (reg: number, form: string, on: string) => http.post<{ import?: number; waiting?: SignIn; done?: unknown }>(`/gst/registrations/${reg}/year-data`, { form, on }),
  /** What the portal has saved for a return that is not filed yet: it is shown beside the figures here. */
  askSaved: (ret: number) => http.post<{ waiting?: SignIn; done?: unknown }>(`/gst/returns/${ret}/fetch`, { dataset: "MAIN" }),
  tasks: (reg: number, on: string, type: string) => http.get<TaskBook>(`/gst/registrations/${reg}/tasks?${asked({ on, type })}`),
  firmTasks: (status: string, kind: string) => http.get<FirmTasks>(`/gst/tasks?${asked({ status, kind })}`),
  addTask: (reg: number, data: Values) => http.post<GstTask>(`/gst/registrations/${reg}/tasks`, data),
  changeTask: (id: number, data: Values) => http.patch<GstTask>(`/gst/tasks/${id}`, data),
  dropTask: (id: number) => http.del<void>(`/gst/tasks/${id}`),
  attachToTask: (id: number, file: File) => { const f = new FormData(); f.append("file", file); return http.upload<GstTask>(`/gst/tasks/${id}/files`, f); },
  openTaskFile: (id: number, file: number) => openFile(`/gst/tasks/${id}/files/${file}`, "", true),
  dropTaskFile: (id: number, file: number) => http.del<void>(`/gst/tasks/${id}/files/${file}`),

  setEinvoicing: (reg: number, from: string) => http.post<{ einvoice_from: string | null }>(`/gst/registrations/${reg}/einvoice`, { from }),

  form: (ret: number, key: string) => http.get<FixedForm>(`/gst/returns/${ret}/forms/${key}`),
  formExcel: (ret: number, key: string, data: boolean) => openFile(`/gst/returns/${ret}/forms/${key}/excel?data=${data ? "1" : "0"}`, "", true),
  /** Without `go` it only tells what the workbook would change. */
  formFromExcel: (ret: number, key: string, file: File, go: boolean) => { const f = new FormData(); f.append("file", file); if (go) f.append("go", "yes"); return http.upload<FormExcel>(`/gst/returns/${ret}/forms/${key}/excel`, f); },
  figure: (ret: number, key: string, figure: string, value: string | null) => http.post<FixedForm>(`/gst/returns/${ret}/forms/${key}`, { key: figure, value }),
  /** Another figure where one is worked out. All null: back to what is worked out. */
  changeFigures: (ret: number, key: string, change: Record<string, string | null>, reason: string) => http.post<FixedForm>(`/gst/returns/${ret}/forms/${key}`, { change, reason }),
  portalAgain: (ret: number, key: string) => http.post<unknown>(`/gst/returns/${ret}/cells`, { key, do: "give_back" }),
  /** another figure than the portal's, with the reason */ portalFigure: (ret: number, key: string, portal: string, value: string, reason: string) => http.post<FixedForm>(`/gst/returns/${ret}/forms/${key}`, { portal, value, reason }),
  payment: (id: number, on: string) => http.get<Payment>(`/gst/registrations/${id}/pmt06?on=${on}`),
  pay: (id: number, on: string, data: Values) => http.post<Payment>(`/gst/registrations/${id}/pmt06?on=${on}`, data),

  hsn: (q: string, service?: boolean) => http.get<{ rows: ListEntry[]; more: boolean }>(`/gst/hsn?q=${encodeURIComponent(q)}${service === undefined ? "" : `&kind=${service ? "services" : "goods"}`}`),
  master: (client: number, kind: MasterKind) => http.get<Master>(`/clients/${client}/gst/masters/${kind}`),
  addEntry: (client: number, kind: MasterKind, data: Values) => http.post<Entry>(`/clients/${client}/gst/masters/${kind}`, data),
  changeEntry: (client: number, kind: MasterKind, id: number, data: Values) => http.patch<Entry>(`/clients/${client}/gst/masters/${kind}/${id}`, data),
  removeEntry: (client: number, kind: MasterKind, id: number) => http.del<void>(`/clients/${client}/gst/masters/${kind}/${id}`),

  settings: (scope: string, of: { client?: number; ret?: number }) => http.get<Settings>(settingsOf(scope, of)),
  putSetting: (scope: string, of: { client?: number; ret?: number }, r: SettingRow, value: string | null) => http.put<Settings>(settingsOf(scope, of), { key: r.key, value }),
};

export interface PortalLoginState {
  saved: boolean; username: string; saved_at: string | null; saved_by: string;
  uses: { user: string; period: string; purpose: string; outcome: string; at: string }[];
}
