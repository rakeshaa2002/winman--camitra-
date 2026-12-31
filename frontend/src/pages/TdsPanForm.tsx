// One form by PAN: its details, the worksheet for the portal, and what came back from there.
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import PanDetails from "../components/PanDetails";
import PanFiling from "../components/PanFiling";
import PanSheet from "../components/PanSheet";
import { Demo, Masked } from "../components/TdsBits";
import { dmy, errorText, inr } from "../format";
import { byPan } from "../tdsByPanApi";
import type { PanForm } from "../tdsByPanApi";

export default function TdsPanForm() {
  const id = Number(useParams().id), nav = useNavigate(), qc = useQueryClient(), [at, setAt] = useSearchParams(), [error, setError] = useState(""), [going, setGoing] = useState(false);
  const key = ["tds-pan-form", id], q = useQuery({ queryKey: key, queryFn: () => byPan.get(id), staleTime: 0 }), d = q.data;
  if (q.error) return <div className="alert err">{errorText(q.error)}</div>;
  if (!d) return <div className="muted">Loading…</div>;
  const tab = at.get("tab") ?? "details", tabs = [["details", "Details"], ["sheet", "Worksheet"], ["filed", d.status === "FILED" ? "Filed" : "Filing"]] as const;
  const take = (f: PanForm) => { setError(""); qc.setQueryData(key, f); qc.invalidateQueries({ queryKey: [...key, "sheet"] }); qc.invalidateQueries({ queryKey: ["tds-by-pan"] }); };
  const run = async (step: () => Promise<unknown>) => { setError(""); try { await step(); } catch (x) { setError(errorText(x)); } };
  const t = d.totals, late = d.status === "DRAFT" && t.days_late > 0;
  return (
    <div className="stack tds-page pan-form">
      <header className="tds-top">
        <div className="who"><div className="crumb-line"><Link to="/tds/firm">TDS and TCS</Link><span>/</span><Link to="/tds/by-pan">Forms by PAN</Link></div><h1>{d.client_name} {d.demo && <Demo />}</h1></div>
        <div className="field-shown"><span>PAN of the payer</span><b className="as-text"><Masked number={d.pan} what="payer" id={d.id} can={d.can.PAN} /></b></div>
        <div className="field-shown"><span>Month of deduction</span><b className="as-text">{d.month_label}</b></div>
        {d.can_go_on && !d.next && d.can.PREPARE && <button className="btn sm" onClick={() => setGoing(true)}>Next instalment…</button>}
        {d.can.CHANGE && <button className="btn sm" onClick={() => window.confirm("Delete this form? It was not filed.") && run(async () => { await byPan.remove(d.id); qc.invalidateQueries({ queryKey: ["tds-by-pan"] }); nav("/tds/by-pan"); })}>Delete</button>}
        <div className="stands"><span className={`badge ${d.status === "FILED" ? "ok" : late ? "err" : "indigo"}`} data-status={d.status}>{late ? "Late" : d.status_label}</span>{d.due && <span className={`small ${late ? "minus" : "muted"}`}>Last day {dmy(d.due)}</span>}</div>
      </header>
      <div className="muted small">Form {d.form}{d.schedule && `, Schedule ${d.schedule}`}: {d.title}. {d.year_word} {d.fy}. {d.act}.
        {d.previous && <> Instalment before: <Link to={`/tds/by-pan/${d.previous.id}`}>{d.previous.month_label}, {d.previous.status_label.toLowerCase()}</Link>.</>}{d.next && <> Next instalment: <Link to={`/tds/by-pan/${d.next.id}`}>{d.next.month_label}, {d.next.status_label.toLowerCase()}</Link>.</>}</div>
      {error && <div className="alert err" role="alert">{error}</div>}
      <div className="tabs" role="tablist">{tabs.map(([k, label]) => <button key={k} role="tab" aria-selected={k === tab} className={`tab${k === tab ? " on" : ""}`} onClick={() => setAt(k === "details" ? {} : { tab: k }, { replace: true })}>{label}</button>)}</div>
      {tab === "details" && <Problems d={d} />}
      {tab === "sheet" ? <PanSheet key={d.id} d={d} /> : tab === "filed" ? <PanFiling key={`${d.id}${d.status}`} d={d} onForm={take} /> : <PanDetails key={d.id} d={d} onForm={take} />}
      {d.status !== "NOT_FILED" && <div className="sum-strip" data-total={t.total}><span>Tax <b data-sum="tax">{inr(t.tax) || "0"}</b></span><span className={Number(t.interest) ? "minus" : ""}>Interest <b data-sum="interest">{inr(t.interest) || "0"}</b></span><span className={Number(t.fee) ? "minus" : ""}>Late fee <b data-sum="fee">{inr(t.fee) || "0"}</b></span><span>To pay <b data-sum="total">{inr(t.total) || "0"}</b></span>
        {d.can.CHANGE ? <label className="row small nowrap">if it is paid on <input className="input" type="date" name="pay_on" style={{ width: 150 }} value={d.pay_on ?? t.as_on} onChange={(e) => e.target.value && run(async () => take(await byPan.change(d.id, { pay_on: e.target.value })))} /></label> : d.filed_on && <span className="small muted">paid on {dmy(d.filed_on)}</span>}</div>}
      {going && <NextOne d={d} onClose={() => setGoing(false)} />}
    </div>
  );
}

function Problems({ d }: { d: PanForm }) {
  const wrong = d.problems.filter((p) => p.level === "error"), notes = d.problems.filter((p) => p.level === "note");
  if (d.locked || !d.problems.length) return null;
  return <>{wrong.length > 0 && <div className="alert warn" data-problems={wrong.length}><b>Still to do</b><ul className="tight">{wrong.map((p, i) => <li key={i}>{p.text}</li>)}</ul></div>}
    {notes.length > 0 && <div className="alert info" data-notes={notes.length}><ul className="tight">{notes.map((p, i) => <li key={i}>{p.text}</li>)}</ul></div>}</>;
}

/** The same property, buyers and sellers. What was paid so far counts as paid before. */
function NextOne({ d, onClose }: { d: PanForm; onClose: () => void }) {
  const nav = useNavigate(), [error, setError] = useState(""), [busy, setBusy] = useState(false);
  const save = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault(); setBusy(true); setError("");
    try { const { id } = await byPan.next(d.id, Object.fromEntries([...new FormData(e.currentTarget)].map(([k, v]) => [k, String(v)]))); onClose(); nav(`/tds/by-pan/${id}`); } catch (x) { setError(errorText(x)); setBusy(false); }
  };
  return (
    <div className="overlay" onMouseDown={onClose}><form className="modal stack" style={{ gap: 12, width: "min(480px, 94vw)" }} role="dialog" aria-label="Next instalment" onSubmit={save} onMouseDown={(e) => e.stopPropagation()} onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } }}>
      <h2>Next instalment</h2>
      <div className="grid-2"><label className="field"><span>Date paid or credited</span><input className="input" type="date" name="day" required autoFocus /></label><label className="field"><span>Date of deduction</span><input className="input" type="date" name="deducted_on" /><em className="small">blank: the same day</em></label></div>
      <label className="field"><span>Which one</span><select className="select" name="part" defaultValue="NEXT"><option value="NEXT">A later one, not the last</option><option value="LAST">The last one</option></select></label>
      {error && <div className="alert err" role="alert">{error}</div>}
      <div className="row"><span className="grow" /><button type="button" className="btn" onClick={onClose}>Cancel</button><button className="btn primary" disabled={busy}>Create</button></div></form></div>
  );
}
