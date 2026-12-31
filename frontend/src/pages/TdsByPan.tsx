// The forms by PAN of the whole firm: rent, property, contracts and virtual assets. The payer needs no TAN.
import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../api";
import PageHead, { EmptyRow } from "../components/PageHead";
import TdsNav from "../components/TdsNav";
import { Demo } from "../components/TdsBits";
import { dmy, errorText, inr } from "../format";
import type { Choice2 } from "../types";
import { byPan } from "../tdsByPanApi";
import type { PanFilter, PanFormLine } from "../tdsByPanApi";

const KEYS = ["fy", "purpose", "show", "search", "client"] as const;

function NewForm({ purposes, onClose, onMade }: { purposes: Choice2[]; onClose: () => void; onMade: (id: number) => void }) {
  const clients = useQuery({ queryKey: ["clients", ""], queryFn: () => api.clients() }).data;
  const [error, setError] = useState(""), [busy, setBusy] = useState(false);
  const save = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault(); setBusy(true); setError("");
    try { onMade((await byPan.open(Object.fromEntries([...new FormData(e.currentTarget)].map(([k, v]) => [k, String(v)])))).id); } catch (x) { setError(errorText(x)); setBusy(false); }
  };
  return (
    <div className="overlay" onMouseDown={onClose}>
      <form className="modal stack" style={{ gap: 12, width: "min(560px, 94vw)" }} role="dialog" aria-label="New form by PAN" onSubmit={save} onMouseDown={(e) => e.stopPropagation()} onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } }}>
        <h2>New form by PAN</h2>
        <label className="field"><span>Client who pays</span><select className="select" name="client" required autoFocus defaultValue=""><option value="" />{clients?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
        <label className="field"><span>What for</span><select className="select" name="purpose" required defaultValue=""><option value="" />{purposes.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}</select></label>
        <div className="grid-2">
          <label className="field"><span>Date paid or credited, the earlier one</span><input className="input" type="date" name="day" required /></label>
          <label className="field"><span>Date of deduction</span><input className="input" type="date" name="deducted_on" /><em className="small">blank: the same day</em></label>
        </div>
        <p className="muted small" style={{ margin: 0 }}>The date decides which Act and which form it is. Each month of deduction has a form of its own.</p>
        {error && <div className="alert err" role="alert">{error}</div>}
        <div className="row"><span className="grow" /><button type="button" className="btn" onClick={onClose}>Cancel</button><button className="btn primary" disabled={busy}>Create</button></div>
      </form>
    </div>
  );
}

export default function TdsByPan() {
  const nav = useNavigate(), [at, setAt] = useSearchParams(), f = Object.fromEntries(KEYS.map((k) => [k, at.get(k) ?? ""])) as PanFilter;
  const [text, setText] = useState(f.search), [adding, setAdding] = useState(false);
  const q = useQuery({ queryKey: ["tds-by-pan", f], queryFn: () => byPan.list(f), placeholderData: keepPreviousData, staleTime: 0 });
  const d = q.data, filtered = KEYS.some((k) => f[k]), set = (k: string, v: string) => { const p = new URLSearchParams(at); if (v) p.set(k, v); else p.delete(k); setAt(p, { replace: true }); };
  const pick = (k: "fy" | "purpose" | "show", label: string, all: string, of: Choice2[]) => <label className="field"><span>{label}</span><select className="select" aria-label={label} value={f[k]} onChange={(e) => set(k, e.target.value)}><option value="">{all}</option>{of.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select></label>;
  const add = d?.can.PREPARE && <button className="btn primary" onClick={() => setAdding(true)}>New form</button>;
  const row = (r: PanFormLine) => (
    <tr key={r.id} className="clickable" data-form={r.id} onClick={() => nav(`/tds/by-pan/${r.id}`)}><td className="lead"><Link to={`/tds/by-pan/${r.id}`} onClick={(e) => e.stopPropagation()}>{r.client_name}</Link> {r.demo && <Demo />}<div className="muted small">{r.pan}</div></td>
      <td>Form {r.form}{r.schedule && `, Schedule ${r.schedule}`}<div className="muted small">{r.purpose_label}</div></td><td className="nowrap">{r.month_label}</td><td>{r.payees.join(", ") || <span className="muted">nobody yet</span>}</td><td className="num">{inr(r.tax)}</td>
      <td className={`nowrap${r.late ? " minus" : ""}`}>{r.due && dmy(r.due)}</td><td className="nowrap"><span className={`badge ${r.status === "FILED" ? "ok" : r.late ? "err" : ""}`}>{r.late ? "Late" : r.status_label}</span></td>
      <td className="small">{r.to_give > 0 && <span className={r.certificate_late ? "minus" : ""}>{r.to_give} still to give</span>}{r.to_give > 0 && r.given > 0 && ", "}{r.given > 0 && `${r.given} given`}</td></tr>
  );
  return (
    <div className="stack tds-status">
      <PageHead title="Forms by PAN" said="Rent, property, contracts and virtual assets: tax that a payer deducts without a TAN." way={<Link to="/tds/firm">TDS and TCS</Link>}>{add}</PageHead>
      <TdsNav />
      {q.error && <div className="alert err" role="alert">{errorText(q.error)}</div>}
      {d && <form className="row wrap ends" onSubmit={(e) => { e.preventDefault(); set("search", text.trim()); }}>
        <label className="field grow"><span>Client, payee, full PAN or acknowledgement number</span><input className="input" name="search" value={text} onChange={(e) => { setText(e.target.value); if (!e.target.value) set("search", ""); }} /></label>
        {pick("fy", "Year", "All years", d.years.map((y) => ({ value: y, label: y })))}{pick("purpose", "What for", "Everything", d.purposes)}{pick("show", "Show", "All", d.show)}<button className="btn">Search</button></form>}
      {!d && !q.error ? <div className="muted">Loading…</div> : d && <div className="table-wrap"><table className="list"><thead><tr><th>Client</th><th>Form</th><th>Month</th><th>Paid to</th><th className="num">Tax</th><th>Last day</th><th>Status</th><th>Certificate</th></tr></thead>
        <tbody>{d.forms.map(row)}{!d.forms.length && (filtered ? <EmptyRow span={8} title="Nothing found">Take away a filter.</EmptyRow> : <EmptyRow span={8} title="No form by PAN yet" action={add}>For a client who buys a house, pays rent, or pays a contractor or for a virtual asset.</EmptyRow>)}</tbody></table></div>}
      {d && d.total > d.forms.length && <div className="muted small">The first {d.forms.length} of {d.total} are shown. Pick a year or search.</div>}
      {adding && d && <NewForm purposes={d.purposes} onClose={() => setAdding(false)} onMade={(id) => nav(`/tds/by-pan/${id}`)} />}
    </div>
  );
}
