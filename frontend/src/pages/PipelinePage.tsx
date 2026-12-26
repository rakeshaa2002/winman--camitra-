// Every return of the firm and how far it is. The longest in its phase comes first: in September those are the ones that
// miss the date. Up to approval people move a return; from "Filed" on the department's answers do.
import { useEffect, useRef, useState } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../api";
import { useMe } from "../App";
import { Pages } from "../components/ChangesDrawer";
import PageHead, { EmptyRow } from "../components/PageHead";
import { useSettled } from "../components/Finder";
import { dmy, errorText } from "../format";
import type { PipelineOne, PipelineRow } from "../types";

const days = (n: number | null) => (n === null ? "" : `${n} day${n === 1 ? "" : "s"}`);

export default function PipelinePage() {
  const qc = useQueryClient();
  const nav = useNavigate();
  const me = useMe();
  const [asked, setAsked] = useSearchParams();
  const get = (k: string) => asked.get(k) ?? "";
  const set = (data: Record<string, string>) => setAsked((p) => { const n = new URLSearchParams(p); Object.entries({ page: "", ...data }).forEach(([k, v]) => (v ? n.set(k, v) : n.delete(k))); return n; }, { replace: true });
  const [text, setText] = useState(get("q"));
  const name = useSettled(text);
  useEffect(() => { if (name !== get("q")) set({ q: name }); }, [name]); // eslint-disable-line react-hooks/exhaustive-deps
  const wanted = Object.fromEntries(["ay", "phase", "owner", "form", "min_days", "q", "page"].map((k) => [k, get(k)]));
  const q = useQuery({ queryKey: ["pipeline", wanted], queryFn: () => api.pipeline(wanted), placeholderData: keepPreviousData });
  const [error, setError] = useState("");
  const open = Number(get("return")) || null;
  const d = q.data;
  const all = d ? Object.values(d.counts).reduce((a, b) => a + b, 0) : 0;
  const assign = async (r: PipelineRow, owner: number) => {
    setError("");
    try { await api.movePipeline(r.computation_id!, { owner_id: owner }); qc.invalidateQueries({ queryKey: ["pipeline"] }); } catch (e) { setError(errorText(e)); }
  };
  const go = (r: PipelineRow) => (r.computation_id ? set({ return: String(r.computation_id), page: get("page") }) : nav(`/clients/${r.client.id}`));

  return (
    <div className="stack" style={{ gap: 14 }}>
      <PageHead title="Pipeline" said="How far each return is. The longest in its phase comes first." />
      <div className="row filters" role="group" aria-label="Phase">
        <button className={`btn sm${!get("phase") ? " primary" : ""}`} aria-pressed={!get("phase")} onClick={() => set({ phase: "" })}>All ({all})</button>
        {d?.phases.map((p) => <button key={p.code} className={`btn sm${get("phase") === p.code ? " primary" : ""}`} aria-pressed={get("phase") === p.code} onClick={() => set({ phase: p.code })}>{p.label} ({d.counts[p.code] ?? 0})</button>)}
      </div>
      <div className="row filters" role="group" aria-label="Filter">
        <label className="field"><span>Client or PAN</span><input className="input" type="search" name="q" value={text} onChange={(e) => setText(e.target.value)} /></label>
        <label className="field"><span>Owner</span><select className="select" name="owner" value={get("owner")} onChange={(e) => set({ owner: e.target.value })}>
          <option value="">Anyone</option>{me.data && <option value={me.data.id}>Me</option>}<option value="none">No one yet</option>{d?.people.filter((p) => p.id !== me.data?.id).map((p) => <option key={p.id} value={p.id}>{p.username}</option>)}</select></label>
        <label className="field"><span>Assessment year</span><select className="select" name="ay" value={get("ay") || d?.ay || ""} onChange={(e) => set({ ay: e.target.value })}>{d?.years.map((y) => <option key={y} value={y}>{y}</option>)}<option value="all">All</option></select></label>
        <label className="field"><span>Form</span><select className="select" name="form" value={get("form")} onChange={(e) => set({ form: e.target.value })}><option value="">Any</option>{d?.forms.map((f) => <option key={f} value={f}>{f}</option>)}</select></label>
        <label className="field"><span>At least so many days in its phase</span><input className="input" name="min_days" type="number" min={0} style={{ width: 110 }} value={get("min_days")} onChange={(e) => set({ min_days: e.target.value })} /></label>
      </div>
      {(error || q.error) && <div className="alert err" role="alert">{error || errorText(q.error)}</div>}
      <div className="table-wrap">
        <table className="list after">
          <thead><tr><th>Client</th><th>A.Y.</th><th>Form</th><th>Phase</th><th className="num" aria-sort="descending">Days in it ↓</th><th>Since</th><th>Owner</th><th>Waiting for</th></tr></thead>
          <tbody>
            {d?.rows.map((r) => (
              <tr key={r.computation_id ?? `c${r.client.id}`} className="clickable" tabIndex={0} onClick={() => go(r)} onKeyDown={(e) => e.key === "Enter" && e.target === e.currentTarget && go(r)}>
                <td><b>{r.client.name}</b><div className="muted small">{r.client.pan}</div></td>
                <td className="nowrap">{r.ay}{r.filing_section && !["139(1)", "139(4)"].includes(r.filing_section) && <div className="muted small">{r.filing_section}</div>}</td><td className="nowrap">{r.form}</td>
                <td><span className={`badge ${r.phase === "awaiting_client" || r.phase === "awaiting_verification" ? "warn" : r.phase === "closed" ? "ok" : r.phase === "not_started" ? "" : "indigo"}`}>{r.phase_label}</span></td>
                <td className="num"><b>{r.days}</b></td><td className="nowrap">{dmy(r.entered_on)}</td>
                <td onClick={(e) => e.stopPropagation()}>{r.computation_id ? <select className="select" aria-label={`Owner of ${r.client.name}`} value={r.owner_id ?? ""} onChange={(e) => e.target.value && assign(r, Number(e.target.value))}>
                  {!r.owner_id && <option value="">No one yet</option>}{d.people.map((p) => <option key={p.id} value={p.id}>{p.username}</option>)}</select> : <span className="muted">-</span>}</td>
                <td className="small">{r.note}</td>
              </tr>
            ))}
            {d?.rows.length === 0 && (all ? <EmptyRow span={8} title="No return fits these filters">Change or clear a filter above.</EmptyRow> : <EmptyRow span={8} title="No client yet" action={<Link className="btn" to="/clients">Open Clients</Link>}>Add one under Clients.</EmptyRow>)}
          </tbody>
        </table>
      </div>
      {d && d.pages > 1 && <Pages page={d.page} pages={d.pages} onPage={(n) => set({ page: String(n) })} />}
      {open && <OneReturn key={open} id={open} onClose={() => set({ return: "", page: get("page") })} onMoved={() => qc.invalidateQueries({ queryKey: ["pipeline"] })} />}
    </div>
  );
}

/** The way of one return so far, who has it, and whether it waits for the client. */
function OneReturn({ id, onClose, onMoved }: { id: number; onClose: () => void; onMoved: () => void }) {
  const qc = useQueryClient();
  const key = ["pipeline-one", id];
  const q = useQuery({ queryKey: key, queryFn: () => api.pipelineOne(id), gcTime: 0 });
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const p = q.data;
  const box = useRef<HTMLDivElement>(null);
  const move = async (data: Parameters<typeof api.movePipeline>[1]) => {
    setError("");
    try { qc.setQueryData<PipelineOne>(key, await api.movePipeline(id, data)); setNote(""); onMoved(); box.current?.focus(); } catch (e) { setError(errorText(e)); }
  };
  return (
    <div className="overlay" onMouseDown={onClose}>
      <div className="drawer narrow-drawer" ref={box} tabIndex={-1} role="dialog" aria-label="Where the return stands" onMouseDown={(e) => e.stopPropagation()} onKeyDown={(e) => { if (e.key === "Escape") { e.preventDefault(); onClose(); } }}>
        <div className="drawer-head"><h2 className="grow">{p ? `${p.client.name} · A.Y. ${p.ay}` : "Loading…"}</h2><button className="btn ghost" autoFocus onClick={onClose} aria-label="Close">✕</button></div>
        <div className="drawer-body stack" style={{ gap: 16 }}>
          {(error || q.error) && <div className="alert err" role="alert">{error || errorText(q.error)}</div>}
          {p && <>
            <div className="row"><span className="badge indigo">{p.phase_label}</span><span className="grow muted">for {days(p.days)}</span><Link className="btn primary" to={`/computations/${id}`}>Open the sheet</Link></div>
            <label className="field"><span>Owner of this phase</span><select className="select" name="phase_owner" value={p.owner_id ?? ""} onChange={(e) => e.target.value && move({ owner_id: Number(e.target.value) })}>
              {!p.owner_id && <option value="">No one yet</option>}{p.people.map((x) => <option key={x.id} value={x.id}>{x.username} ({x.role})</option>)}</select></label>
            {p.phase === "awaiting_client" && <div className="alert warn row"><span className="grow">Waiting for the client: <b>{p.note}</b></span><button className="btn sm" onClick={() => move({ resume: true })}>It has come</button></div>}
            {p.by_hand && <form className="stack" onSubmit={(e) => { e.preventDefault(); move({ awaiting: note }); }}>
              <label className="field"><span>{p.phase === "awaiting_client" ? "Change what it waits for" : "Waiting for the client? What do they still have to give?"}</span><input className="input" name="awaiting" required maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Form 16 of the second employer" /></label>
              <div><button className="btn">{p.phase === "awaiting_client" ? "Change it" : "Mark as waiting"}</button></div>
            </form>}
            <section><h3 style={{ marginBottom: 6 }}>Its way so far</h3>
              <ul className="history">{p.history.map((h, i) => (
                <li key={i} className={h.left_on ? "" : "last"}><b>{dmy(h.entered_on)}</b><span>{h.label}<span className="muted small"> · {h.left_on ? days(h.days) : `${days(h.days)} so far`}{h.owner && ` · ${h.owner}`}{h.note && ` · ${h.note}`}</span></span></li>
              ))}</ul></section>
          </>}
        </div>
      </div>
    </div>
  );
}
