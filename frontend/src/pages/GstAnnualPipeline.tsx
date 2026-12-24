// The annual returns of every GSTIN of the firm for one year: GSTR-9, then GSTR-9C, then DRC-03. Each waits for the one
// before it, as on the portal, so this page shows who is held up, at which step and by what.
import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { STEP_SAID } from "../components/GstAnnual";
import { dmy, errorText, today } from "../format";
import { gst } from "../gstApi";
import type { ChainStep } from "../gstApi";

const STEPS: [ChainStep["code"], string][] = [["GSTR9", "GSTR-9"], ["GSTR9C", "GSTR-9C"], ["DRC03", "DRC-03"]];
const STATES: ChainStep["state"][] = ["BLOCKED", "OPEN", "UNKNOWN", "DONE", "NOT_NEEDED"];

export default function GstAnnualPipeline() {
  const [at, setAt] = useSearchParams();
  const fy = at.get("fy") ?? "", step = at.get("step") ?? "", state = at.get("state") ?? "";
  const q = useQuery({ queryKey: ["gst-annual", fy], queryFn: () => gst.annualPipeline(fy), placeholderData: (old) => old });
  const d = q.data;
  const put = (changes: Record<string, string>) => { const next = new URLSearchParams(at); Object.entries(changes).forEach(([k, v]) => (v ? next.set(k, v) : next.delete(k))); setAt(next); };
  const rows = d?.rows.filter((r) => !step || r.steps.some((s) => s.code === step && s.state === state)) ?? [];
  return (
    <div className="stack annual-pipeline" style={{ maxWidth: 1240 }}>
      <div className="row">
        <h1 className="grow"><Link to="/gst" className="muted">GST</Link> <span className="muted">/</span> Annual returns</h1>
        {d && <select className="select" aria-label="Financial year" value={d.fy} onChange={(e) => put({ fy: e.target.value, step: "", state: "" })}>{d.years.map((y) => <option key={y} value={y}>FY {y}</option>)}</select>}
      </div>
      {q.error && <div className="alert err">{errorText(q.error)}</div>}
      {!d && !q.error && <div className="muted">Loading…</div>}
      {d && <>
        <div className="muted">GSTR-9 opens when every GSTR-1 and GSTR-3B of the year is filed, GSTR-9C when GSTR-9 is filed, and DRC-03 is for what the two show as still to be paid.{d.due_date && <> <span className={d.due_date < today() ? "status late" : ""}>{d.due_date < today() ? "Was due" : "Due"} on {dmy(d.due_date)}.</span></>}</div>
        <div className="grid-3">{STEPS.map(([code, name], n) => <section key={code} className="card stack step-count" data-step={code} style={{ padding: "10px 14px", gap: 8 }}>
          <h3>{n + 1}. {name}</h3>
          <div className="row" style={{ flexWrap: "wrap", gap: 6 }}>{STATES.filter((s) => d.counts[code]?.[s]).map((s) => { const on = step === code && state === s; return <button key={s} className={`badge state go ${STEP_SAID[s][1]}${on ? " chosen" : ""}`} data-count={s} aria-pressed={on} onClick={() => put(on ? { step: "", state: "" } : { step: code, state: s })}>{STEP_SAID[s][0]} {d.counts[code][s]}</button>; })}
            {!STATES.some((s) => d.counts[code]?.[s]) && <span className="muted small">None</span>}</div></section>)}</div>
        <table className="list">
          <thead><tr><th>Client</th><th>GSTIN</th>{STEPS.map(([code, name]) => <th key={code}>{name}</th>)}</tr></thead>
          <tbody>
            {rows.map((r) => <tr key={r.registration} data-gstin={r.gstin}>
              <td>{r.client_name}{r.trade_name && <div className="muted small">{r.trade_name}</div>}</td>
              <td className="nowrap"><Link to={`/gst/${r.registration}?on=${d.on}&type=YEAR`}>{r.gstin}</Link></td>
              {STEPS.map(([code]) => { const s = r.steps.find((x) => x.code === code); return <td key={code} data-step={code} data-state={s?.state} className={r.at === code ? "at" : ""}>{s && <><span className={`badge ${STEP_SAID[s.state][1]}`}>{STEP_SAID[s.state][0]}</span><div className="muted small">{s.why}</div></>}</td>; })}
            </tr>)}
            {!rows.length && <tr><td colSpan={5} className="muted">{d.rows.length ? "None at this step." : "No regular GSTIN in this year."}</td></tr>}
          </tbody>
        </table>
        {step && <button className="btn sm" style={{ alignSelf: "start" }} onClick={() => put({ step: "", state: "" })}>Show all {d.rows.length}</button>}
      </>}
    </div>
  );
}
