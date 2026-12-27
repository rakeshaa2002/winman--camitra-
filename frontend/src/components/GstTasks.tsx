// Forms that are filled in on the portal itself. Here each is a task: client, period, due date, status, the acknowledgement
// number and the documents. The server knows the periods and when each is due.
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { dmy, errorText } from "../format";
import { gst } from "../gstApi";
import type { GstTask, TaskHint, TaskKind, TaskState } from "../gstApi";
import { SidePanel } from "./GstForms";

const STATES: [TaskState, string][] = [["OPEN", "Open"], ["FILED", "Filed"], ["NOT_NEEDED", "Not needed"]];
const TONE: Record<TaskState, string> = { OPEN: "indigo", FILED: "ok", NOT_NEEDED: "" };

/** Due, late, filed or not needed. */
export function TaskStatus({ t }: { t: GstTask }) {
  if (t.status !== "OPEN") return <><span className={`badge ${TONE[t.status]}`}>{t.status_label}</span>{t.filed_on && <span className="muted small"> on {dmy(t.filed_on)}</span>}</>;
  return <span className={`badge ${t.late ? "err" : t.days !== null && t.days <= 7 ? "warn" : "indigo"}`}>{t.late ? `Late by ${-t.days!} day${t.days === -1 ? "" : "s"}` : t.days === null ? "Open" : t.days === 0 ? "Due today" : `${t.days} day${t.days === 1 ? "" : "s"} left`}</span>;
}

export default function GstTasks({ reg, on, type, first = "", onClose }: { reg: number; on: string; type: string; /** the form it was opened for */ first?: string; onClose: () => void }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["gst-tasks", reg, on, type], queryFn: () => gst.tasks(reg, on, type), staleTime: 0, gcTime: 0 });
  const [kind, setKind] = useState(first);
  const [open, setOpen] = useState<number | null>(null);
  const [adding, setAdding] = useState<TaskHint | "" | null>(null); // with what is proposed, or blank
  const d = q.data, k = d?.kinds.find((x) => x.kind === kind);
  const rows = d?.tasks.filter((t) => !kind || t.kind === kind) ?? [], hints = d?.hints.filter((h) => !kind || h.kind === kind) ?? [];
  const again = async () => { await q.refetch(); qc.invalidateQueries({ queryKey: ["gst-screen"] }); };
  const choose = (x: string) => { setKind(x); setAdding(null); setOpen(null); };
  return (
    <SidePanel title="Forms filled in on the portal" note={d?.period} onClose={onClose}>
      {q.error && <div className="alert err">{errorText(q.error)}</div>}
      {!d && !q.error && <div className="muted">Loading…</div>}
      {d && <>
        <div className="tabs" role="tablist">{[{ kind: "", name: "All" }, ...d.kinds].map((x) => <button key={x.kind} role="tab" className={`tab${x.kind === kind ? " on" : ""}`} aria-selected={x.kind === kind} data-kind={x.kind} onClick={() => choose(x.kind)}>{x.name.split(":")[0]} <span className="muted small">{d.tasks.filter((t) => (!x.kind || t.kind === x.kind) && t.status === "OPEN").length || ""}</span></button>)}</div>
        {k ? <div className="stack" style={{ gap: 4 }}><div>{k.about}</div><div className="muted small">On the portal: {k.where}. {k.law}.</div>{k.note && <div className="muted small">{k.note}</div>}</div>
          : <div className="muted small">The form itself is filled in on the portal. Here you keep its due date, the acknowledgement number and the documents.</div>}
        {hints.map((h) => <div key={`${h.kind}${h.start}`} className="alert warn row" data-hint={h.kind}><span className="grow"><b>{h.name}, {h.label}:</b> {h.text}</span><button className="btn sm primary" onClick={() => { setKind(h.kind); setAdding(h); setOpen(null); }}>Enter it</button></div>)}
        {rows.length > 0 && <table className="list task-list"><thead><tr><th>Form</th><th>Period</th><th>Due</th><th>Status</th><th>ARN</th><th>Documents</th><th /></tr></thead>
          <tbody>{rows.map((t) => <tr key={t.id} data-task={t.kind} data-status={t.status}><td>{t.name.split(":")[0]}{t.reference && <div className="muted small">{t.reference}</div>}</td><td className="nowrap">{t.label}</td><td className="nowrap">{t.due_date ? dmy(t.due_date) : ""}</td><td><TaskStatus t={t} /></td><td>{t.arn}</td><td>{t.files.length || ""}</td>
            <td><button className="btn sm" onClick={() => { setOpen(open === t.id ? null : t.id); setAdding(null); }}>{open === t.id ? "Close" : "Open"}</button></td></tr>)}</tbody></table>}
        {!rows.length && <div className="muted">None entered yet.</div>}
        {rows.filter((t) => t.id === open).map((t) => <TaskForm key={t.id} t={t} onChanged={again} onGone={() => { setOpen(null); again(); }} />)}
        {k && adding === null && <div><button className="btn primary" onClick={() => { setAdding(""); setOpen(null); }}>Add {k.name.split(":")[0]}</button></div>}
        {k && adding !== null && <NewTask key={`${k.kind}${adding ? adding.start : ""}`} reg={reg} k={k} on={on} hint={adding || undefined} onCancel={() => setAdding(null)} onDone={async (t) => { setAdding(null); await again(); setOpen(t.id); }} />}
        <div className="muted small">Due dates are worked out by the general rules and can be changed. {d.flag}.</div>
      </>}
    </SidePanel>
  );
}

function NewTask({ reg, k, on, hint, onDone, onCancel }: { reg: number; k: TaskKind; on: string; hint?: TaskHint; onDone: (t: GstTask) => void; onCancel: () => void }) {
  const now = k.periods.findIndex((p) => (hint ? p.start === hint.start && p.end === hint.end : p.start <= on && on <= p.end));
  const [at, setAt] = useState(String(Math.max(0, now)));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const p = k.periods[Number(at)];
  const send = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault(); setBusy(true); setError("");
    const f = Object.fromEntries([...new FormData(e.currentTarget)].map(([n, v]) => [n, String(v).trim()]));
    try { onDone(await gst.addTask(reg, { kind: k.kind, ...f, ...(k.on_a_day ? {} : { start: p.start, end: p.end }) })); } catch (x) { setError(errorText(x)); setBusy(false); }
  };
  return (
    <form className="card stack" data-new-task={k.kind} style={{ padding: "12px 14px", gap: 10 }} onSubmit={send}>
      <h3>New: {k.name}</h3>
      {!k.on_a_day && !k.periods.length ? <div className="muted">{k.note || `There is no period of FY ${k.fy} for it.`}</div> : <>
        <div className="grid-3">
          {!k.on_a_day && <label className="field"><span>Period</span><select className="select" autoFocus value={at} onChange={(e) => setAt(e.target.value)}>{k.periods.map((x, i) => <option key={x.start + x.end} value={i}>{x.label}</option>)}</select></label>}
          {k.event && <label className="field"><span>{k.event}</span><input className="input" type="date" name="event_on" required autoFocus={k.on_a_day} defaultValue={hint?.event_on ?? ""} /></label>}
          {k.notice && <label className="field"><span>Reference No. of the notice</span><input className="input" name="reference" maxLength={40} /></label>}
          <label className="field"><span>Note</span><input className="input" name="note" maxLength={500} /></label>
        </div>
        {p?.due_date && !k.on_a_day && <div className="muted small">Due on {dmy(p.due_date)}.</div>}
        {error && <div className="alert err" role="alert">{error}</div>}
        <div className="row"><button className="btn primary" disabled={busy}>Add</button><button type="button" className="btn" onClick={onCancel}>Cancel</button></div></>}
    </form>
  );
}

/** One task: what is known about it, whether it is filed, and its documents. */
export function TaskForm({ t, onChanged, onGone }: { t: GstTask; onChanged: () => void; onGone: () => void }) {
  const [state, setState] = useState<TaskState>(t.status);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const run = async (call: () => Promise<unknown>, after = onChanged): Promise<boolean> => {
    setBusy(true); setError(""); setSaved(false);
    try { await call(); after(); return true; } catch (x) { setError(errorText(x)); return false; } finally { setBusy(false); }
  };
  const send = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const f = Object.fromEntries([...new FormData(e.currentTarget)].map(([n, v]) => [n, String(v).trim()]));
    if (f.due_date === (t.due_date ?? "")) delete f.due_date; // nobody typed another one
    if (await run(() => gst.changeTask(t.id, { ...f, status: state }))) setSaved(true);
  };
  return (
    <form className="card stack task-form" data-task-form={t.kind} style={{ padding: "12px 14px", gap: 10 }} onSubmit={send} onChange={() => setSaved(false)}>
      <h3>{t.name} <span className="muted small">{t.client_name}, {t.gstin}, {t.label}</span></h3>
      <div className="grid-4">
        <label className="field"><span>Status</span><select className="select" name="state" value={state} onChange={(e) => setState(e.target.value as TaskState)}>{STATES.map(([s, said]) => <option key={s} value={s}>{said}</option>)}</select></label>
        {state === "FILED" && <><label className="field"><span>Filed on</span><input className="input" type="date" name="filed_on" required defaultValue={t.filed_on ?? ""} /></label>
          <label className="field"><span>Acknowledgement No. (ARN)</span><input className="input" name="arn" required maxLength={20} defaultValue={t.arn} style={{ textTransform: "uppercase" }} /></label></>}
        {t.event && <label className="field"><span>{t.event}</span><input className="input" type="date" name="event_on" required defaultValue={t.event_on ?? ""} key={`e${t.event_on}`} /></label>}
        <label className="field"><span>Due date</span><input className="input" type="date" name="due_date" defaultValue={t.due_date ?? ""} key={`d${t.due_date}`} title="Leave it blank to go back to what the rules say" /></label>
        <label className="field"><span>Reference No.</span><input className="input" name="reference" maxLength={40} defaultValue={t.reference} /></label>
      </div>
      <label className="field"><span>{state === "NOT_NEEDED" ? "Why it is not needed" : "Note"}</span><input className="input" name="note" maxLength={500} required={state === "NOT_NEEDED"} defaultValue={t.note} /></label>
      <div className="stack" style={{ gap: 6 }} data-documents><b className="small">Documents</b>
        {t.files.map((f) => <div key={f.id} className="row"><button type="button" className="go-line link" onClick={() => run(() => gst.openTaskFile(t.id, f.id), () => {})}>{f.name}</button><span className="muted small grow">{Math.max(1, Math.round(f.size / 1024))} KB</span><button type="button" className="btn sm danger" disabled={busy} onClick={() => { if (confirm(`Delete ${f.name}?`)) run(() => gst.dropTaskFile(t.id, f.id)); }}>Delete</button></div>)}
        <input className="input file" type="file" aria-label="Attach a document: PDF, JPEG or PNG" accept=".pdf,.jpg,.jpeg,.png" disabled={busy} onChange={(e) => { const f = e.target.files?.[0], el = e.target; e.stopPropagation(); if (f) run(() => gst.attachToTask(t.id, f)).finally(() => { el.value = ""; }); }} /></div>
      {error && <div className="alert err" role="alert">{error}</div>}
      <div className="row"><button className="btn primary" disabled={busy}>Save</button>{saved && <span className="badge ok" role="status">Saved</span>}<span className="grow" />{t.status !== "FILED" && <button type="button" className="btn danger" disabled={busy} onClick={() => { if (confirm(`Take ${t.name.split(":")[0]}, ${t.label} off the list?`)) run(() => gst.dropTask(t.id), onGone); }}>Delete the task</button>}</div>
    </form>
  );
}
