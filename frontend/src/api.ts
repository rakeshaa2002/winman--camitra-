// Typed API client. Token in localStorage; every call goes to /api (proxied to Django in dev).
import type {
  PickerOption,
  AisComparison, AuditEntry, Challan, ChallanKind, ChangeFilter, ChangeList, Client, ComputationHeader, Entry26AS, FilingAlert, FilingState, InfoAnswer, ItrInfo, Outputs, Pipeline, PipelineOne,
  PortalLogin, PortalRequest, PostFilingQueue, Reference, SchedulePayload, SearchResult, Settings, SettingScope, SheetPayload, StagedImport, Statement, StatusInfo, User, WhereResult,
} from "./types";

const TOKEN_KEY = "camitra.token";

/** what a field is called on the screen, where its name does not say it by itself */
const FIELD_NAMES: Record<string, string> = {
  assessee_status: "Status", pan: "PAN", date_of_birth: "Date", bank_ifsc: "Bank IFSC", bank_account: "Bank account number", ay: "A.Y.", tan: "TAN", gstin: "GSTIN",
};
const fieldName = (k: string) => FIELD_NAMES[k] ?? k.charAt(0).toUpperCase() + k.slice(1).replace(/_/g, " ");

export class ApiError extends Error {
  status: number;
  code: string;
  body: Record<string, unknown>;
  constructor(status: number, body: Record<string, unknown>) {
    super(ApiError.message(body) || `Request failed (${status})`);
    this.status = status;
    this.code = String(body.code ?? "");
    this.body = body;
  }
  static message(body: Record<string, unknown>): string {
    if (typeof body.detail === "string") return body.detail;
    const parts: string[] = [];
    for (const [k, v] of Object.entries(body)) {
      const text = Array.isArray(v) ? v.join(" ") : typeof v === "string" ? v : "";
      if (text) parts.push(k === "detail" || k === "non_field_errors" ? text : `${fieldName(k)}: ${text}`);
    }
    return parts.join(" · ");
  }
}

export const auth = {
  get token() { return localStorage.getItem(TOKEN_KEY); },
  set(token: string | null) { token ? localStorage.setItem(TOKEN_KEY, token) : localStorage.removeItem(TOKEN_KEY); },
};

/** An empty list would look as if everything were gone; so a server that is off, or still waking up, is called that. */
const NO_ANSWER = "The server does not answer, so nothing can be shown. Your data is not lost. Reload the page in a minute. On your own PC, check that PostgreSQL and the CA Mitra server are running.";

async function request<T>(method: string, path: string, body?: unknown, form?: FormData): Promise<T> {
  const headers: Record<string, string> = {};
  if (auth.token) headers.Authorization = `Token ${auth.token}`;
  if (body !== undefined && !form) headers["Content-Type"] = "application/json";
  const res = await fetch(`/api${path}`, {
    method, headers, body: form ?? (body !== undefined ? JSON.stringify(body) : undefined),
  });
  if (res.status === 401) {
    auth.set(null);
    if (!location.pathname.startsWith("/login")) location.assign("/login");
  }
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  let data: unknown = {};
  try { data = JSON.parse(text); } catch { /* a page or nothing, from whatever stands before the server */ }
  if (!res.ok) {
    const off = [502, 503, 504].includes(res.status) || (res.status === 500 && !text);
    throw new ApiError(res.status, off && !(data as { detail?: string }).detail ? { detail: NO_ANSWER } : data as Record<string, unknown>);
  }
  return data as T;
}

const get = <T>(p: string) => request<T>("GET", p);
const post = <T>(p: string, b?: unknown) => request<T>("POST", p, b ?? {});
const patch = <T>(p: string, b: unknown) => request<T>("PATCH", p, b);
const put = <T>(p: string, b: unknown) => request<T>("PUT", p, b);
const del = <T>(p: string) => request<T>("DELETE", p);

/** For the parts of the app with an API file of their own (gstApi.ts). */
export const http = { get, post, patch, put, del, upload: <T>(p: string, form: FormData) => request<T>("POST", p, undefined, form) };

const query = (data: Record<string, string | number | undefined>) => {
  const p = new URLSearchParams();
  Object.entries(data).forEach(([k, v]) => v !== undefined && v !== "" && p.set(k, String(v)));
  return p;
};
const changeQuery = (f: ChangeFilter) => query({ by: f.by, since: f.since, until: f.until, after_review: f.after_review ? "1" : "", page: f.page > 1 ? f.page : "" });

/** Authenticated file download (the API needs the token header, so a plain link will not do). */
export const openFile = (path: string, filename?: string, nameOfServer = false) => download(path, {}, filename, nameOfServer);
/** Files sent, and the file made of them saved. */
export const openForm = (path: string, form: FormData) => download(path, { method: "POST", body: form }, undefined, true);

async function download(path: string, ask: RequestInit, filename?: string, nameOfServer = false) {
  const res = await fetch(`/api${path}`, { ...ask, headers: auth.token ? { Authorization: `Token ${auth.token}` } : {} });
  if (!res.ok) throw new ApiError(res.status, await res.json().catch(() => ({})));
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  const said = nameOfServer ? /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") ?? "")?.[1] ?? "export" : filename;
  if (said) a.download = said; else a.target = "_blank";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

/** Text made by the server, saved as a file. */
export function saveText(name: string, text: string, type = "application/json") {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

/** Image bytes with the token, as an object URL for <img src>. */
export async function imageUrl(path: string): Promise<string> {
  const res = await fetch(path.startsWith("/api") ? path : `/api${path}`, {
    headers: auth.token ? { Authorization: `Token ${auth.token}` } : {},
  });
  if (!res.ok) throw new ApiError(res.status, {});
  return URL.createObjectURL(await res.blob());
}

export interface Change { row_id?: number; node_key?: string; block_row_id?: number | null; value: string | null; source?: string }

export const api = {
  login: (username: string, password: string) => post<{ token: string; user: User }>("/auth/login", { username, password }),
  logout: () => post<void>("/auth/logout"),
  me: () => get<User>("/me"),

  statuses: () => get<StatusInfo[]>("/statuses"),
  clients: (q = "") => get<Client[]>(`/clients${q ? `?q=${encodeURIComponent(q)}` : ""}`),
  client: (id: number) => get<Client>(`/clients/${id}`),
  createClient: (data: Partial<Client>) => post<Client>("/clients", data),
  updateClient: (id: number, data: Partial<Client>) => patch<Client>(`/clients/${id}`, data),
  clientAudit: (id: number) => get<AuditEntry[]>(`/clients/${id}/audit`),

  computations: (client?: number) => get<ComputationHeader[]>(`/computations${client ? `?client=${client}` : ""}`),
  /** Without a regime the client's or the firm's setting decides, else the law's default. */
  createComputation: (client: number, ay: string, filing_regime?: string) =>
    post<SheetPayload>("/computations", { client, ay, ...(filing_regime ? { filing_regime } : {}) }),
  sheet: (id: number) => get<SheetPayload>(`/computations/${id}`),
  patchComputation: (id: number, data: {
    filing_regime?: string; expected_filing_date?: string | null; filing_section?: string;
    original_ack_no?: string; original_filing_date?: string | null; ack_no?: string; itr_form?: string;
  }) =>
    patch<SheetPayload>(`/computations/${id}`, data),
  setValues: (id: number, changes: Change[]) => post<SheetPayload>(`/computations/${id}/values`, { changes }),
  insertRow: (id: number, node_key: string, block_row_id?: number | null, description = "") =>
    post<SheetPayload>(`/computations/${id}/rows`, { node_key, block_row_id, description }),
  addBlock: (id: number, node_key: string) => post<SheetPayload>(`/computations/${id}/blocks`, { node_key }),
  deleteRow: (id: number, rowId: number) => del<SheetPayload>(`/computations/${id}/rows/${rowId}`),
  /** what a button beside an error does */
  fix: (id: number, fix: string, args: Record<string, unknown>) => post<SheetPayload>(`/computations/${id}/fix`, { fix, args }),
  reviewRow: (id: number, rowId: number, reviewed: boolean) =>
    post<SheetPayload>(`/computations/${id}/rows/${rowId}/review`, { reviewed }),
  statement: (id: number, nodeKey: string) => get<Statement>(`/computations/${id}/statement/${nodeKey}`),
  schedule: (id: number, q: { row_id?: number; node_key?: string; block_row_id?: number | null }) => {
    const p = new URLSearchParams();
    Object.entries(q).forEach(([k, v]) => v != null && p.set(k, String(v)));
    return get<SchedulePayload>(`/computations/${id}/schedule?${p}`);
  },
  /** checked: a form that shows its own errors; the server refuses it while one stands. */
  saveSchedule: (id: number, rowId: number, data: Record<string, unknown>, checked = false) =>
    put<{ schedule: SchedulePayload; sheet: SheetPayload }>(`/computations/${id}/schedule/${rowId}`, checked ? { data, checked } : { data }),
  /** The working for data that is not saved yet; nothing is stored. */
  previewSchedule: (id: number, rowId: number, data: Record<string, unknown>) =>
    post<{ outputs: Outputs }>(`/computations/${id}/schedule/${rowId}/preview`, { data }),
  /** A row name of the firm's own, for the lists of the salary form. */
  addSalaryName: (id: number, name: string, group: string) => post<{ slot: string; option: PickerOption }>(`/computations/${id}/salary-names`, { name, group }),
  /** Review, approval, back to draft. Approving with open warnings is refused (code "open_warnings") until open_warnings_seen says they were read. */
  changeStatus: (id: number, status: string, open_warnings_seen = false) => post<SheetPayload>(`/computations/${id}/status`, { status, open_warnings_seen }),
  /** A revised, updated, rectified or discarded return of a filed one, or the fresh return after a discarded one. */
  nextReturn: (id: number, filing_section: string) => post<SheetPayload>(`/computations/${id}/next-return`, { filing_section }),
  audit: (id: number, rowId?: number) => get<AuditEntry[]>(`/computations/${id}/audit${rowId ? `?row_id=${rowId}` : ""}`),
  acknowledge: (id: number, resultId: number, note: string) =>
    post<SheetPayload>(`/computations/${id}/issues/${resultId}/acknowledge`, { note }),
  requestDocument: (id: number, data: { validation_result_id?: number; document_type?: string; row_id?: number; message?: string }) =>
    post<unknown[]>(`/computations/${id}/document-requests`, data),
  documentTypes: () => get<{ value: string; label: string }[]>("/documents/types"),
  uploadDocument: (form: FormData) => request<{ id: number }>("POST", "/documents", undefined, form),
  attach: (id: number, rowId: number, document_id: number) =>
    post<SheetPayload>(`/computations/${id}/rows/${rowId}/attach`, { document_id }),

  imports: (q: { client?: number; kind?: string; ay?: string; status?: string } = {}) => {
    const p = new URLSearchParams();
    Object.entries(q).forEach(([k, v]) => v && p.set(k, String(v)));
    return get<StagedImport[]>(`/imports${p.size ? `?${p}` : ""}`);
  },
  import: (id: number) => get<StagedImport>(`/imports/${id}`),
  /** files (or pasted `text`), and optionally kind, client_id, ay, password */
  uploadImport: (form: FormData) => request<StagedImport[]>("POST", "/imports", undefined, form),
  patchImport: (id: number, data: {
    items?: { key: string; value?: string; accepted?: boolean; dropped?: boolean; enter?: boolean }[];
    client_id?: number; ay?: string; as_of?: string; discard?: boolean;
  }) => patch<StagedImport>(`/imports/${id}`, data),
  importPassword: (id: number, password: string) => post<StagedImport>(`/imports/${id}/password`, { password }),
  commitImport: (id: number, options: { block_row_id?: number | null; filing_regime?: string } = {}) => post<StagedImport>(`/imports/${id}/commit`, options),

  ais: (id: number) => get<AisComparison>(`/computations/${id}/ais`),

  itrInfo: (id: number) => get<ItrInfo>(`/computations/${id}/itr-info`),
  saveItrInfo: (id: number, answers: Record<string, InfoAnswer>) => put<ItrInfo>(`/computations/${id}/itr-info`, { answers }),

  confirmCarried: (id: number) => put<ItrInfo>(`/computations/${id}/itr-info`, { confirm_carried: true }),

  settings: (scope: SettingScope, of: { client?: number; computation?: number } = {}) => get<Settings>(`/settings?${query({ scope, ...of })}`),
  /** value null: as the broader scope says */
  putSetting: (scope: SettingScope, of: { client?: number; computation?: number }, key: string, value: string | null) => put<Settings>("/settings", { scope, ...of, key, value }),
  putRegimeOption: (id: number, data: { regime: string; state: string; exercised_on: string | null; ack_no: string; from_ay: string; withdrawn_ay: string }) =>
    put<SheetPayload>(`/computations/${id}/regime-option`, data),
  deleteRegimeOption: (id: number) => del<SheetPayload>(`/computations/${id}/regime-option`),

  changes: (id: number, f: ChangeFilter) => get<ChangeList>(`/computations/${id}/changes?${changeQuery(f)}`),
  changesCsv: (id: number, f: ChangeFilter) => `/computations/${id}/changes.csv?${changeQuery(f)}`,

  pipeline: (q: Record<string, string>) => get<Pipeline>(`/pipeline?${query(q)}`),
  pipelineOne: (id: number) => get<PipelineOne>(`/pipeline/${id}`),
  movePipeline: (id: number, data: { owner_id: number } | { awaiting: string } | { resume: true }) => post<PipelineOne>(`/pipeline/${id}`, data),
  carryForward: (id: number) => post<StagedImport>(`/computations/${id}/carry-forward`),

  search: (id: number, q: string) => get<SearchResult>(`/computations/${id}/search?${query({ q })}`),
  where: (q: string, at: { computation?: number; ay?: string; status?: string }) => get<WhereResult>(`/where?${query({ q, ...at })}`),
  reference: (ay = "", status = "") => get<Reference>(`/reference?${query({ ay, status })}`),

  challans: (id: number) => get<Challan[]>(`/computations/${id}/challans`),
  prepareChallan: (id: number, data: { kind: ChallanKind; quarter?: string; demand_id?: number }) => post<Challan>(`/computations/${id}/challans`, data),
  challanPaid: (id: number, challan: number, data: { bsr_code: string; serial_no: string; deposited_on: string; amount: string; crn: string }) =>
    post<Challan>(`/computations/${id}/challans/${challan}/paid`, data),
  challanCrn: (id: number, challan: number, crn: string) => post<Challan>(`/computations/${id}/challans/${challan}/crn`, { crn }),
  cancelChallan: (id: number, challan: number) => post<Challan>(`/computations/${id}/challans/${challan}/cancel`),

  /** The e-return file. It can hold the full Aadhaar number, so it is not kept: it goes straight to the person's disk. */
  makeEreturn: (id: number, verification: string, aadhaar: string) => post<{ file_name: string; content: string; sha256: string }>(`/computations/${id}/ereturn`, { verification, aadhaar }),
  filing: (id: number) => get<FilingState>(`/computations/${id}/filing`),
  /** verification, filed_on, ack_no, verified_on, file */
  fileReturn: (id: number, form: FormData) => request<FilingState>("POST", `/computations/${id}/filing`, undefined, form),
  /** ack_no and / or file */
  acknowledgement: (id: number, form: FormData) => request<FilingState>("POST", `/computations/${id}/filing/acknowledgement`, undefined, form),
  addFilingStatus: (id: number, state: string, on: string, note: string) => post<FilingState>(`/computations/${id}/filing/status`, { state, on, note }),
  /** kind, dated, result, amount, part_<key>, reference, demand_reference, respond_by, note, file */
  addIntimation: (id: number, form: FormData) => request<FilingState>("POST", `/computations/${id}/filing/intimation`, undefined, form),
  closeReturn: (id: number, route: string, reason: string, start_return: boolean) =>
    post<FilingState & { new_computation_id: number | null }>(`/computations/${id}/filing/close`, { route, reason, start_return }),
  reopenReturn: (id: number) => post<FilingState>(`/computations/${id}/filing/reopen`),
  setRemarks: (id: number, remarks: string) => put<FilingState>(`/computations/${id}/filing/remarks`, { remarks }),
  postFiling: (show: string, ay: string) => get<PostFilingQueue>(`/post-filing?show=${show}&ay=${ay}`),
  alerts: () => get<FilingAlert[]>("/alerts"),
  alertSeen: (id: number) => post<void>(`/alerts/${id}/seen`),

  portalLogin: (clientId: number) => get<PortalLogin>(`/clients/${clientId}/credential`),
  savePortalLogin: (clientId: number, username: string, password: string) => put<PortalLogin>(`/clients/${clientId}/credential`, { username, password }),
  deletePortalLogin: (clientId: number) => del<PortalLogin>(`/clients/${clientId}/credential`),
  portalDownload: (clientId: number, ay: string, wanted: string[] = []) =>
    post<{ imports: StagedImport[]; queued: string[]; steps: string[]; logged_out: boolean }>(`/clients/${clientId}/portal/download?ay=${ay}`, { wanted }),
  portalRequests: (clientId?: number) => get<{ requests: PortalRequest[]; arrived: number }>(`/portal/requests${clientId ? `?client=${clientId}` : ""}`),
  addPortalRequest: (clientId: number, ay: string, source: string, reference: string) =>
    post<{ requests: PortalRequest[]; arrived: number }>(`/portal/requests?ay=${ay}&client=${clientId}`, { client_id: clientId, source, reference }),
  patchPortalRequest: (id: number, data: { status?: string; seen?: boolean }) => patch<PortalRequest>(`/portal/requests/${id}`, data),

  entries26as: (clientId: number, ay: string) => get<Entry26AS[]>(`/clients/${clientId}/26as?ay=${ay}`),
  add26as: (clientId: number, ay: string, data: Partial<Entry26AS>) =>
    post<Entry26AS[]>(`/clients/${clientId}/26as?ay=${ay}`, data),
  delete26as: (clientId: number, entryId: number) => del<void>(`/clients/${clientId}/26as/${entryId}`),
};
