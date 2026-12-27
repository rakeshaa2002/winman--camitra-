// The home page of a GSTIN: who the taxpayer is, monthly or quarterly returns, which forms there are, and the lists the returns
// are entered from. What is changed here is changed where it belongs: the client, or the filing scheme of the GSTIN.
import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api } from "../api";
import { GstinDetails } from "../components/GstinDialogs";
import PageHead from "../components/PageHead";
import useLostKeys from "../components/useLostKeys";
import { dmy, errorText } from "../format";
import { gst } from "../gstApi";

export default function GstHome() {
  const id = Number(useParams().id);
  const [at, setAt] = useSearchParams();
  const fy = at.get("fy") ?? "";
  const nav = useNavigate();
  const qc = useQueryClient();
  const key = ["gst-home", id, fy];
  const q = useQuery({ queryKey: key, queryFn: () => gst.home(id, fy), staleTime: 0, placeholderData: (old) => (old?.registration.id === id ? old : undefined) });
  const h = q.data;
  const [mobile, setMobile] = useState("");
  const [from, setFrom] = useState("");
  const [error, setError] = useState("");
  const [said, setSaid] = useState("");
  const [busy, setBusy] = useState(false);
  const [details, setDetails] = useState(false);
  useLostKeys("F12", "Escape");
  useEffect(() => { setMobile(h?.client.mobile ?? ""); }, [h?.client.id, h?.client.mobile]);
  useEffect(() => { setFrom(h?.quarterly?.current ?? ""); }, [h?.registration.id, h?.fy, h?.quarterly?.current]);
  useEffect(() => { setError(""); setSaid(""); }, [id, fy]);
  if (!h) return <div className={q.error ? "alert err" : "muted"}>{q.error ? errorText(q.error) : "Loading…"}</div>;
  const r = h.registration, m = h.quarterly;
  const run = async (call: () => Promise<unknown>, done: string) => {
    setBusy(true); setError(""); setSaid("");
    try { await call(); await qc.invalidateQueries({ queryKey: ["gst-home"] }); qc.removeQueries({ queryKey: ["gst-screen"] }); setSaid(done); } catch (e) { setError(errorText(e)); } finally { setBusy(false); }
  };
  const saveMobile = () => { if (mobile.trim() !== h.client.mobile) run(async () => { await api.updateClient(h.client.id, { mobile: mobile.trim() }); qc.invalidateQueries({ queryKey: ["client"] }); qc.invalidateQueries({ queryKey: ["clients"] }); }, "Mobile number saved."); };
  const tick = (on: boolean) => {
    const day = m!.from.find((x) => x.value === from)?.label ?? dmy(from);
    if (confirm(on ? `Quarterly GSTR-1 and GSTR-3B, with a payment every month, from ${day}?` : `GSTR-1 and GSTR-3B every month again, from ${day}?`)) run(() => gst.setHeld(r.id, { scheme: on ? m!.values.yes : m!.values.no, valid_from: from }), on ? `Quarterly returns from ${day}.` : `Monthly returns from ${day}.`);
  };
  return (
    <div className="stack gst-home">
      <PageHead title="GST: home page" way={<><Link to="/gst" className="muted">GST</Link><span>/</span><Link to={`/clients/${h.client.id}`} className="muted">{h.client.name}</Link></>}>
        <Link className="btn primary" to={`/gst/${r.id}?on=${h.on}`}>Open the returns</Link>
      </PageHead>
      {error && <div className="alert err" role="alert">{error}</div>}
      {said && <div className="alert info" role="status">{said}</div>}
      <section className="card home-fields" aria-label="Taxpayer">
        <label className="field"><span>Financial Year</span><select className="select" name="fy" value={h.fy} onChange={(e) => setAt({ fy: e.target.value }, { replace: true })}>{h.years.map((y) => <option key={y}>{y}</option>)}</select></label>
        <div className="field-shown" data-field="kind"><span>Tax-Payer Type</span><b>{h.kind || "Not a taxpayer in this year"}</b></div>
        {r.others.length ? <label className="field"><span>GSTIN</span><select className="select" name="gstin" value={r.id} onChange={(e) => nav(`/gst/${e.target.value}/home?fy=${h.fy}`)}><option value={r.id}>{r.gstin}</option>{r.others.map((o) => <option key={o.id} value={o.id}>{o.gstin}</option>)}</select></label>
          : <div className="field-shown" data-field="gstin"><span>GSTIN</span><b>{r.gstin}</b></div>}
        <div className="field-shown" data-field="name"><span>Legal name</span><b>{h.client.name}</b></div>
        <label className="field"><span>Mobile No.</span><input className="input" name="mobile" inputMode="tel" autoComplete="off" maxLength={15} value={mobile} onChange={(e) => setMobile(e.target.value)} onBlur={saveMobile} onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); else if (e.key === "Escape") { e.preventDefault(); setMobile(h.client.mobile); } }} /></label>
        <div className="field-shown"><span>Other info</span><button type="button" className="btn" onClick={() => setDetails(true)}>GSTIN details…</button></div>
        {m && <div className="home-quarterly">
          <label className="group-switch"><input type="checkbox" name="quarterly" checked={m.on} disabled={busy || !from || (!m.on && m.allowed === false)} onChange={(e) => tick(e.target.checked)} /><span>{m.label}</span></label>
          {m.from.length > 0 && <label className="row small">A change counts from the quarter that starts on <select className="select" name="quarter" value={from} disabled={busy} onChange={(e) => setFrom(e.target.value)}>{m.from.map((x) => <option key={x.value} value={x.value}>{x.label}</option>)}</select></label>}
          <span className="muted small">{[m.since && `As it is now since ${dmy(m.since)}.`, m.why].filter(Boolean).join(" ")}</span></div>}
      </section>
      <div className="home-lists">
        <section className="card" aria-label="Forms">
          <h2>Forms</h2>
          <table className="list"><thead><tr><th>Form</th><th>Filed in FY {h.fy}</th><th /></tr></thead>
            <tbody>{h.forms.map((f) => <tr key={f.form} data-form={f.form}><td className="lead">{f.name}</td><td>{f.due || f.filed ? `${f.filed} of ${Math.max(f.due, f.filed)} due so far` : ""}</td><td className="muted small">{f.note}</td></tr>)}</tbody></table>
        </section>
        <section className="card" aria-label="Lists">
          <h2>Lists</h2>
          <table className="list"><thead><tr><th>List</th><th className="num">Entries</th></tr></thead>
            <tbody>{h.lists.map((l) => <tr key={l.kind} data-list={l.kind}><td className="lead"><Link to={`/gst/masters/${h.client.id}?kind=${l.kind}`}>{l.label}</Link></td><td className="num">{l.count}</td></tr>)}</tbody></table>
        </section>
      </div>
      {details && <GstinDetails id={r.id} onClose={() => { setDetails(false); qc.invalidateQueries({ queryKey: ["gst-home"] }); }} />}
    </div>
  );
}
