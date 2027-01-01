// Shapes returned by the Django API. Money is always a decimal string ("1440000.00"); the browser never adds it up.

export type Money = string | null;
/** The regimes a client may use, and their names, come from the rate table. */
export type Regime = string;
export interface Choice { code: string; label: string }
/** The statuses, and what each of them can use, come from the server too. */
export type AssesseeStatus = string;
export interface StatusInfo {
  code: AssesseeStatus; label: string; name_label: string; date_label: string; pan_letters: string; hint: string;
  /** the first is the usual one */
  residences: Client["residential_status"][];
  /** every head of income of the year; `closed`: why the status cannot use it, "" when it can */
  heads: { code: string; name: string; closed: string }[];
}

export interface Firm { id: number; name: string }
export interface User {
  id: number; username: string; first_name: string; last_name: string;
  role: "preparer" | "reviewer" | "partner" | "outside"; can_approve: boolean; firm: Firm | null;
}

export interface Client {
  id: number; name: string; pan: string; assessee_status: AssesseeStatus; status_label: string; date_of_birth: string;
  regimes: Choice[];
  aadhaar?: string; aadhaar_masked: string;
  residential_status: "resident" | "rnor" | "non_resident";
  address: string; email: string; mobile: string; bank_ifsc: string; bank_account: string;
  age_band: "general" | "senior" | "super_senior";
  warnings?: string[];
}

export interface PickerOption {
  key: string; label: string; has_schedule: boolean;
  /** a row the firm added to the list itself: its name */
  own?: string;
  /** the section it is under, shown beside the name */
  section?: string;
  /** open the "..." form straight after the pick */
  opens?: boolean;
  /** what to know before picking it */
  note?: string;
  /** why this option cannot be used in this version; null when it can */
  unavailable?: string | null;
  /** false: the filing regime does not allow it, so the picker leaves it out (options inside schedules) */
  offered?: boolean;
  regime_visibility?: string; required_document_type?: string | null;
}

export interface TreeItem {
  id: string; key: string; label: string;
  style: "head" | "sub" | "normal" | "computed" | "total" | "working";
  type: "working" | "header" | "input" | "computed" | "schedule" | "repeat_slot" | "picker" | "block" | "add_block";
  depth: number; col: 1 | 2 | 3 | null; mirror_col?: number | null;
  value: Money; entered?: Money; source?: string | null;
  /** a deduction of the Chapter VI-A list: `inner`, what was paid, is typed in column `edit_col`; `value` is what is allowed of it */
  edit_col?: 1 | 2 | 3; inner?: Money;
  /** under the name: what is wrong (red) and what is worth knowing (brown) */
  said?: { errors: string[]; notes: string[] };
  /** a picker that shows its whole list in the order of the list: how many items it has for this client */
  list_size?: number;
  row_id?: number | null; block_row_id?: number | null;
  editable: boolean; schedule_code?: string | null; help?: string | null; tint?: boolean;
  document_required?: string; document_type?: string | null; has_document?: boolean; reviewed?: boolean;
  note?: string | null; error?: string | null; children: TreeItem[]; collapsible?: boolean;
  itr?: string | null; running?: Record<string, Money>; options?: PickerOption[]; inline?: string;
  show_abs?: boolean;
  /** the rule behind the figure in one line; `more` is a longer explanation, on the few rows that carry a "?" */
  rule?: string | null; more?: string | null;
  /** "..." opens a read-only schedule built from the sheet (interest u/s 234C) */
  statement?: boolean;
  /** a computed row a person may type over; once typed over, `computed` is the figure that was replaced */
  can_type_over?: boolean; overridden?: boolean; computed?: Money;
  unavailable?: string | null; start_collapsed?: boolean; from_schedule?: boolean; deletable?: boolean;
  /** a head of income the status of the client cannot use; `unavailable` says why */
  closed?: boolean;
  issue_count?: number; document_count?: number;
}

/** Where on the screens something is entered: a row of the sheet (or a box in the form behind it), a question of ITR Info,
 *  a field of the client, or one at the top of the sheet. */
export interface Place {
  /** a line of the tree that has no row of its own yet */
  item?: string;
  row_id?: number | null; node_key?: string | null; form?: FormPlace;
  info?: string; index?: number; field?: string; client?: string; header?: string;
}

/** A box in the form behind a row. path: the forms opened on the way to it. No field: the first box, or the calculator of the
 *  row. No index: the place where a row is added. */
export interface FormPlace { table: string | null; index: number | null; field: string; path?: { block: string; index: number }[] }

/** A button beside an error. `fix`: the server puts it right. `open`: a form opens, with a new row begun in it (`add`) or the
 *  cursor in a box (`focus`); nothing is stored until it is saved. `months`: which months does each entry cover? */
export interface ErrorAction {
  label: string; confirm?: string;
  fix?: string; args?: Record<string, unknown>;
  open?: { row_id: number | null; node_key: string; block_row_id: number | null }; insert?: string; add?: NewRow; focus?: FormPlace;
  months?: MonthsAsked;
}
export interface NewRow { block: string; kind: string; values: Record<string, unknown> }
export interface MonthsAsked {
  block_row_id: number; employer: string;
  /** months: April = 0. fixed: they are those the monthly table has figures for */
  routes: { row_id: number; label: string; amount: string; months: number[]; fixed: boolean }[];
}

/** Something the portal would refuse. `issue_id` is null when it was found in the e-return itself. */
export interface ReturnError {
  issue_id: number | null; path: string; item: string; description: string;
  /** which entry of a repeating block, e.g. "3" or "2.1" */
  serial: string;
  error: string; value: string; place: Place | null; actions: ErrorAction[];
}

export interface Issue {
  id: number; code: string; severity: "error" | "warning" | "info"; message: string;
  affected: (Place & { label: string })[];
  resolved: boolean; acknowledged: boolean; acknowledged_by: string | null; acknowledgement_note: string;
  document_type: string | null; pending_requests: number[]; details: Record<string, unknown>; actions: ErrorAction[];
}

export interface ComputationHeader {
  id: number; ay: string; status: "draft" | "review" | "approved" | "filed";
  filing_regime: Regime; filing_regime_label: string; employer_regime: Regime | "" | null; expected_filing_date: string | null;
  assessee_status: AssesseeStatus; status_label: string;
  filing_section: string; filing_section_label: string; supersedes_id: number | null; superseded_by_id: number | null;
  ack_no: string; original_ack_no: string; original_filing_date: string | null;
  prepared_by: string | null; approved_by: string | null; approved_at: string | null; filed_on: string | null;
  locked: boolean;
  client: { id: number; name: string; pan: string; date_of_birth: string; residential_status: string;
            age_band: string };
}

/** On the open sheet: what this return may be changed to, and what may follow it once it is filed. */
export interface OpenComputation extends ComputationHeader {
  /** the sheet of the five statuses serves this return */ item_sheet: boolean;
  regimes: Choice[]; sections: Choice[]; next_sections: Choice[];
  /** the form in force, and why it is not ITR-1 */
  itr_form: string; itr_form_reason: string;
  form_choice: { recommended: string; chosen: boolean; reasons: string[]; options: { code: string; title: string; recommended: boolean; makes_ereturn: boolean }[] };
  /** whom the form is for, as printed on it */
  scope_line: string;
  /** what "Pay this" offers */
  pay: { self_assessment: { amount: string } | null; advance: { quarter: string; label: string; due_on: string; amount: string }[]; advance_note: string };
  /** the settings behind the figures, and what the regime would be by default */
  settings: { rows: SettingRow[]; default_regime: { value: string; label: string; scope_label: string; differs: boolean } };
  /** null: this status has no regime that needs a form */
  regime_option: { choices: { regime: string; label: string; form: string; business_only: boolean; final: boolean }[]; option: RegimeOption | null } | null;
}

/** The form a regime rests on, e.g. 10-IC, with the day it was filed. */
export interface RegimeOption {
  regime: string; regime_label: string; state: "in_force" | "withdrawn"; state_label: string; form: string;
  exercised_on: string | null; ack_no: string; from_ay: string; withdrawn_ay: string; final: boolean;
}

export type SettingScope = "installation" | "firm" | "client" | "return";
export interface SettingRow {
  key: string; label: string; value: string; value_label: string; scope: SettingScope; scope_label: string;
  /** not what the firm has; firm_value_label is */
  differs: boolean; firm_value_label: string; help?: string; options?: Choice2[]; /** a list to choose from, or a sum of money */ kind?: "choice" | "amount";
  /** what is set at the scope asked for; null: nothing, `inherited` holds */
  own?: string | null; inherited?: { value: string; value_label: string; scope_label: string } | null;
}
export interface Choice2 { value: string; label: string }
export interface Settings { scope: SettingScope; can_change: boolean; rows: SettingRow[]; sheet?: SheetPayload }

/** One edit of the return. `place` is null when the row is no longer there. */
export interface ChangeLine {
  no: number; path: string[]; particulars: string; old: string; new: string; kind: "amount" | "text"; place: Place | null; by: string; at: string;
}
export interface ChangeList {
  lines: ChangeLine[]; total: number; page: number; pages: number; people: string[];
  last_review: { at: string; by: string; to: string } | null;
}
export interface ChangeFilter { by: string; since: string; until: string; after_review: boolean; page: number }

/** One return on its way through the firm. */
export interface PipelineRow {
  computation_id: number | null; client: { id: number; name: string; pan: string }; ay: string; form: string;
  phase: string; phase_label: string; owner: string | null; owner_id: number | null; entered_on: string | null; days: number | null; note: string;
  filing_section: string;
  /** the phase is moved by people; from "filed" on by what the department says */
  by_hand: boolean;
}
export interface Person { id: number; username: string; role: string; can_approve: boolean }
export interface Pipeline {
  rows: PipelineRow[]; total: number; page: number; pages: number; counts: Record<string, number>; phases: Choice[]; years: string[]; ay: string; forms: string[]; people: Person[];
}
export interface PipelineOne extends PipelineRow {
  history: { phase: string; label: string; owner: string | null; entered_on: string; left_on: string | null; days: number; note: string }[]; people: Person[];
}

/** An answer to "where is it": a row, a box in a form, or an option that has to be picked first (`pick` says from which list). */
export interface Hit {
  label: string; path: string[]; value?: Money; text?: string; kind?: string; section: string; why_not: string; note?: string; pick: string[]; place: Place | null;
}
export interface SearchResult { q: string; total: number; groups: { code: string; title: string; total: number; hits: Hit[] }[] }
export interface WhereResult { q: string; ay: string; status: string; status_label: string; answers: Hit[] }
export interface Reference {
  ay: string; status: string; statuses: Choice[]; regimes: Choice[];
  lists: { key: string; title: string; path: string[]; items: { key: string; label: string; section: string; only: string; why_not: string; has_form: boolean; document: string }[] }[];
  /** heads the status cannot use: their drop-downs are not in `lists` */
  closed: { heads: { head: string; name: string; why: string }[]; note: string };
}

/** Rows left out, one note per reason: the regime (a choice), the status (never applies), or a fact of this client. */
export interface HiddenNote { reason: "regime" | "status" | "facts"; count: number; text: string; rows: string[] }

export interface DocRef { id: number; type: string; type_label: string; name: string; rows: { row_id: number; label: string }[] }

export interface SheetPayload {
  computation: OpenComputation;
  tree: TreeItem[];
  hidden_notes: HiddenNote[];
  totals: Record<string, Money>;
  errors: unknown[];
  issues: Issue[];
  checks: { errors: ReturnError[]; warnings: Issue[]; notes: Issue[] };
  documents: DocRef[];
  /** *_closed: why the regime can no longer be chosen, or "" */
  regime_comparison: { this: Regime; this_tax: string; this_closed: string; other: Regime; other_tax: string; other_closed: string } | null;
  inserted_row_id?: number;
}

/** "over": a figure typed in place of the one the server works out; null = not typed, 0 is a figure */
export type FieldType = "amount" | "number" | "text" | "date" | "bool" | "select" | "over";
export interface SchemaField {
  name: string; label: string; type: FieldType; help?: string; options?: [string, string][]; default?: unknown;
  /** typed in this column of the block, not under the name of the row */
  col?: string;
  /** a field of the calculator behind "...", typed on the row: the value lives in item.detail */
  in_detail?: boolean;
  /** appears once this other field of the row has a figure */
  shown_if?: string;
  /** changes no figure; the department's return asks for it. Shown on a second line */
  for_return?: boolean;
  /** belongs to a figure of the server, and is drawn in the cell of that figure */
  beside?: boolean;
  /** a checkbox that opens the form behind "..."; while it is off, that form does not count */
  opens?: boolean;
}
/** [key of the figure, heading, "text" when it is words] */
export type Column = [string, string, "text"?];
/** A row that ends a block: its figures come from outputs.foot[key], or one is typed (field + col). */
export interface FootRow { key?: string; label?: string; style?: string; field?: SchemaField; col?: string; /** left out while it is nil */ if_any?: boolean }
export interface SchemaSection {
  title: string; note?: string; fields?: SchemaField[];
  /** the name of the checkbox that switches this group on */
  toggle?: string;
  /** shown only while that checkbox (of another section) is on */
  under?: string;
  folded?: boolean;
  /** shown only while it holds rows of an earlier version of the form */
  legacy?: boolean;
  columns?: Column[]; foot?: FootRow[];
  table?: { name: string; columns: SchemaField[] };
  grid?: { name: string; rows: string[]; columns: SchemaField[] };
  picker?: PickerBlock;
}
export interface Schema { title: string; sections: SchemaSection[] }
/** A block of picked rows inside a schedule. `sub` is the form behind a row's "...": it may hold pickers of its own. */
export interface PickerBlock {
  name: string; slot: string; columns: Column[]; options: PickerOption[];
  /** options that may be picked more than once; null = all */
  repeats: string[] | null;
  /** rows that are always there and cannot be removed */
  fixed: string[];
  /** rows that appear when the group is switched on */
  seed: string[];
  kinds: Record<string, { label: string; section: string; fields: SchemaField[]; blank: Record<string, unknown>; sub: Schema | null }>;
}
export interface ItemOutput { note?: string; sub?: Outputs; block?: ScheduleLine[]; given?: Record<string, Money>; [column: string]: unknown }
export interface Outputs {
  foot?: Record<string, Record<string, Money>>;
  total?: Money; lines?: ScheduleLine[]; running?: Record<string, Money>; items?: Record<string, ItemOutput[]>;
  /** the working of a form with a window of its own (Form 16) */
  form?: unknown;
  [k: string]: unknown;
}
/** A read-only schedule: one figure per column. "percent" values are plain numbers. */
export interface Statement {
  title: string; columns: string[]; notes: string[];
  rows: { label: string; style: string; kind: "money" | "percent"; values: Money[] }[];
}
export interface ScheduleLine { label: string; amount: Money; style: string; note: string }
export interface SchedulePayload {
  row_id: number; block_row_id?: number | null; node_key: string; schedule_code: string; block_master: boolean;
  schema: Schema;
  data: Record<string, unknown>;
  outputs: Outputs;
  locked: boolean;
}

/** The documents an import can come from. */
export type ImportKind = "FORM16" | "26AS" | "AIS" | "TIS" | "ROLLOVER";
export interface StagedItem {
  key: string; group: string; label: string; kind: string; value: string; data: Record<string, unknown>; extracted_text: string;
  page: number | null; bbox: [number, number, number, number] | null; confidence: string; method: string;
  accepted: boolean; corrected: boolean; dropped: boolean;
  /** AIS income: also put it into the computation */
  enter: boolean;
}
/** A figure of the document that did not go into the return, why, and what to do about it. */
export interface ImportException { field: string; figure: string; reason: string; todo: string }
export interface StagedImport {
  id: number; kind: ImportKind | ""; kind_label: string; original_name: string; batch: string; status: string; status_label: string; error: string; notice: string;
  ay: string; as_of: string | null;
  client: { id: number; name: string; pan: string } | null; employee_pan: string; tan: string;
  is_traces: boolean; ocr_used: boolean; password_used: string; pages: number;
  computation_id: number | null; block_row_id: number | null; document_id: number | null; created_at: string;
  /** the return of last year this comes from (kind ROLLOVER) */
  source_return_id?: number | null;
  page_images: { page: number; url: string; width: number; height: number; scale: number }[];
  every_item_ticked: boolean; exceptions: ImportException[]; items_total: number; items_checked: number;
  reasons?: Record<string, string>; items?: StagedItem[];
}

export interface AisLine { code: string; description: string; source: string; amount: string; counted: boolean; details: Record<string, unknown>[] }
export interface AisIncome {
  category: string; label: string; ais: string; computation: string; shortfall: Money; compared_with: string; node_key: string; remarks: string[]; lines: AisLine[];
  issue_id: number | null; reason: { text: string; by: string | null } | null;
}
export interface AisComparison {
  comparison: {
    as_of: string | null; import_id: number; imported_at: string; imported_by: string; document_id: number | null;
    income: AisIncome[]; other: { category: string; label: string; ais: string; remarks: string[]; lines: AisLine[] }[];
  } | null;
  mapping: { category: string; codes: string; compared_with: string; section: "income" | "other" }[];
  held_back: number;
}

/** The saved portal login, without its password: that never leaves the server. */
export interface PortalLogin {
  saved: boolean; username: string; saved_at: string | null; saved_by: string; can_store: boolean; connected: boolean;
  uses: { user: string; purpose: string; at: string }[];
}
export interface PortalRequest {
  id: number; source: ImportKind; source_label: string; client: { id: number; name: string; pan: string }; ay: string; submitted_at: string;
  status: string; status_label: string; by_hand: boolean; reference: string; checked_at: string | null; note: string; import_id: number | null; seen: boolean;
}

export interface Entry26AS {
  id: number; tan: string; deductor_name: string; section: string;
  amount_paid: string; tds_deducted: string; tds_deposited: string; source: string;
}

export interface AuditEntry {
  id: number; model: string; record_id: string; field: string; old_value: string; new_value: string;
  action: string; note: string; user: string | null; timestamp: string;
}

/** The ITR Info screen: the questions of the form for the year. */
export type InfoColumn = [key: string, label: string, type: "text" | "select" | "bool" | "date" | "amount", options?: [string, string][]];
export type InfoAnswer = string | boolean | null | undefined | Record<string, unknown>[];
export interface InfoField {
  key: string; label: string; kind: "text" | "date" | "bool" | "select" | "amount" | "rows" | "shown";
  options: unknown[]; required: boolean; help: string;
  /** "key": shown while that question is answered Yes; "!key": while it is not */
  shown_if: string;
  /** the forms a Yes rules out */
  rules_out: string[];
  value: InfoAnswer; from_client: boolean; locked: boolean;
  /** last year's answer, not confirmed for this year yet */
  from_ay?: string | null;
}
export interface ItrInfo {
  computation_id: number; ay: string; form: string; title: string; scope_line: string; locked: boolean;
  carried: { ay: string; keys: string[] } | null;
  groups: { title: string; sections: { title: string; fields: InfoField[] }[] }[];
}

export type ChallanKind = "self_assessment" | "advance" | "regular";
export interface Challan {
  id: number; computation_id: number; kind: ChallanKind; kind_label: string; status: "prepared" | "paid" | "cancelled"; status_label: string;
  name: string; pan: string; address: string; ay: string; major_head: string; major_label: string; minor_head: string; minor_label: string;
  quarter: string; quarter_label: string;
  parts: { key: string; label: string; box: string; amount: string }[]; boxes: { label: string; amount: string }[];
  amount: string; in_words: string; worked_to: string | null; demand: { id: number; reference: string; dated: string } | null;
  crn: string; bsr_code: string; deposited_on: string | null; serial_no: string; paid_amount: string | null; prepared_on: string;
}

/** One line of the queue after filing. Tax is positive, a refund negative. */
export interface PostFilingRow {
  computation_id: number; name: string; pan: string; ay: string; filing_section: string; filed_on: string | null; ack_no: string;
  state: string; state_label: string; state_on: string | null; days: number | null;
  filed: Money; assessed: Money; difference: Money; kind: "" | "same" | "demand" | "refund_reduced" | "refund_increased"; is_difference: boolean;
  intimation: { document_id: number; name: string } | null; intimation_on: string | null;
  closed: boolean; by_itself: boolean; route: string; route_label: string; reason: string; closed_by: string | null; remarks: string;
}
export type QueueFilter = "all" | "open" | "difference" | "demand" | "refund_increased" | "refund_reduced";
export interface PostFilingQueue { rows: PostFilingRow[]; counts: Record<QueueFilter, number>; years: string[] }
export interface Order {
  id: number; kind: string; kind_label: string; dated: string; reference: string; demand_reference: string; amount: string; parts: Record<string, string>;
  respond_by: string | null; note: string; document: { id: number; name: string } | null; left: Money;
}
export interface AfterFiling extends PostFilingRow {
  history: { state: string; label: string; on: string; source: string; note: string }[]; orders: Order[];
  routes: { code: string; label: string; until: string | null; over: boolean; starts_return: boolean }[];
  states: Choice[]; order_kinds: Choice[]; components: { key: string; label: string }[];
}
/** Where a return stands between approval and the end. `after` is null until it is filed. */
export interface FilingState {
  computation_id: number; status: ComputationHeader["status"]; verification_options: { code: string; label: string; needs: string }[]; verification: string; verified_on: string | null;
  acknowledgement: { id: number; name: string } | null; aadhaar_masked: string; software_id_set: boolean;
  /** from the settings of the client or the firm */
  default_verification: { value: string; scope_label: string } | null;
  /** what the new computation sheet says about the same return; null = never opened there */
  item_sheet: { ti: string; tax: string; earlier_ti: string; earlier_tax: string; differs: boolean; errors: number; pending: string[] } | null;
  ereturns: { id: number; form: string; file_name: string; made_on: string; verification: string }[];
  after: AfterFiling | null;
}
export interface FilingAlert {
  id: number; computation_id: number; client: string; ay: string; text: string; act_by: string | null; overdue: boolean; raised_on: string; emailed_at: string | null; email_note: string;
}
