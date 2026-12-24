// "Pay this": the breakup a payment needs, every component by itself, worked out from the sheet by the server. The payment is
// made on the portal or at a bank. What comes back (BSR code, date, serial number) is recorded here, and the payment then
// stands in the taxes paid of the return without being typed there.
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { dmy, errorText, inr, today } from "../format";
import type { Challan, ChallanKind, OpenComputation } from "../types";

/** What is to be paid: the row "Pay this" stands on, or a demand of the department. */
export type PayWhat = { kind: "self_assessment" | "advance" } | { kind: "regular"; demand_id: number };

export default function ChallanDrawer({ compId, pay, what, onClose, onPaid }: {
  compId: number; /** what the sheet offers; not needed for a demand */ pay?: OpenComputation["pay"]; what: PayWhat; onClose: () => void; onPaid: () => void;
}) {
  const qc = useQueryClient();
  const key = ["challans", compId];
  const q = useQuery({ queryKey: key, queryFn: () => api.challans(compId), gcTime: 0 });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [printing, setPrinting] = useState<Challan | null>(null);
  const ref = useRef<HTMLDivElement>(null);
  const asked = useRef(false);

  const prepare = async (data: { kind: ChallanKind; quarter?: string; demand_id?: number }) => {
    setBusy(true);
    setError("");
    try { await api.prepareChallan(compId, data); await qc.invalidateQueries({ queryKey: key }); } catch (e) { setError(errorText(e)); } finally { setBusy(false); }
  };
  // one thing to pay: its challan is ready when the drawer opens. The same figures give the same challan, not a second one.
  useEffect(() => {
    if (asked.current) return;
    asked.current = true;
    if (what.kind === "regular") prepare({ kind: "regular", demand_id: what.demand_id });
    else if (what.kind === "self_assessment" && pay?.self_assessment) prepare({ kind: "self_assessment" });
  });
  useEffect(() => { const t = setTimeout(() => ref.current?.focus(), 0); return () => clearTimeout(t); }, []);
  useEffect(() => {
    if (!printing) return;
    const done = () => setPrinting(null);
    window.addEventListener("afterprint", done);
    const t = setTimeout(() => window.print(), 50);
    return () => { clearTimeout(t); window.removeEventListener("afterprint", done); };
  }, [printing]);

  const shown = (q.data ?? []).filter((c) => c.kind === what.kind && (what.kind !== "regular" || c.demand?.id === what.demand_id));
  const act = async (fn: () => Promise<unknown>, paid = false) => {
    await fn();
    await qc.invalidateQueries({ queryKey: key });
    if (paid) onPaid();
  };
  const title = { self_assessment: "Pay self-assessment tax", advance: "Pay advance tax", regular: "Pay the demand" }[what.kind];

  return (
    <div className="overlay" onMouseDown={onClose}>
      <div className="drawer" ref={ref} tabIndex={-1} role="dialog" aria-label={title} onMouseDown={(e) => e.stopPropagation()}
           onKeyDown={(e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); onClose(); } }}>
        <div className="drawer-head"><h2 className="grow">{title}</h2><button className="btn ghost" onClick={onClose} aria-label="Close">✕</button></div>
        <div className="drawer-body stack" style={{ gap: 12 }}>
          {error && <div className="alert err" role="alert">{error}</div>}
          {what.kind === "advance" && pay && (pay.advance.length ? (
            <table className="list">
              <thead><tr><th>Instalment</th><th>Due on</th><th className="num">Still to pay</th><th /></tr></thead>
              <tbody>{pay.advance.map((a) => (
                <tr key={a.quarter}><td>{a.label}</td><td>{dmy(a.due_on)}</td><td className="num">{inr(a.amount)}</td>
                  <td><button className="btn sm primary" disabled={busy} onClick={() => prepare({ kind: "advance", quarter: a.quarter })}>Prepare challan</button></td></tr>
              ))}</tbody>
            </table>
          ) : <div className="alert info">{pay.advance_note || "Nothing is left to pay as advance tax."}</div>)}
          {q.isLoading && <div className="muted">Loading…</div>}
          {shown.map((c) => (
            <ChallanCard key={c.id} c={c} onPrint={() => setPrinting(c)} onCrn={(crn) => act(() => api.challanCrn(compId, c.id, crn))}
                         onCancel={() => act(() => api.cancelChallan(compId, c.id))} onPaid={(d) => act(() => api.challanPaid(compId, c.id, d), true)} />
          ))}
          {q.data && !shown.length && what.kind !== "advance" && !busy && !error && <div className="muted">Nothing is left to pay.</div>}
        </div>
        <div className="drawer-foot">
          <span className="grow muted small">Create the payment on the portal (e-Pay Tax) with these figures. A payment goes against one head: {`${shown[0]?.minor_label ?? "advance, self-assessment or regular assessment tax"}`}.</span>
          <button className="btn" onClick={onClose}>Close</button>
        </div>
      </div>
      {printing && createPortal(<PrintedChallan c={printing} />, document.body)}
    </div>
  );
}

function ChallanCard({ c, onPrint, onCrn, onCancel, onPaid }: {
  c: Challan; onPrint: () => void; onCrn: (crn: string) => Promise<void>; onCancel: () => Promise<void>;
  onPaid: (d: { bsr_code: string; serial_no: string; deposited_on: string; amount: string; crn: string }) => Promise<void>;
}) {
  const [recording, setRecording] = useState(false);
  const [paid, setPaid] = useState({ bsr_code: "", serial_no: "", deposited_on: today(), amount: c.amount.replace(/\.00$/, "") });
  const [crn, setCrn] = useState(c.crn);
  const [error, setError] = useState("");
  const late = c.status === "prepared" && !!c.worked_to && c.worked_to < today();
  const run = async (fn: () => Promise<void>) => { setError(""); try { await fn(); } catch (e) { setError(errorText(e)); } };
  const field = (k: keyof typeof paid, label: string, more: React.InputHTMLAttributes<HTMLInputElement> = {}) => (
    <label className="field"><span>{label}</span><input className="input" required {...more} value={paid[k]} onChange={(e) => setPaid({ ...paid, [k]: e.target.value })} /></label>
  );
  return (
    <div className="card stack challan" data-challan={c.id}>
      <div className="row">
        <h3 className="grow">{c.kind_label}{c.quarter_label && ` · ${c.quarter_label}`} · A.Y. {c.ay}</h3>
        <span className={`badge ${c.status === "paid" ? "ok" : "warn"}`}>{c.status_label}</span>
      </div>
      <div className="muted small">Major head {c.major_head} ({c.major_label}) · Minor head {c.minor_head} ({c.minor_label}){c.demand && ` · Demand ${c.demand.reference || ""} of ${dmy(c.demand.dated)}`}</div>
      <table className="sched-table breakup">
        <thead><tr><th>Component</th><th>Box on the challan</th><th className="num">Amount</th></tr></thead>
        <tbody>
          {c.parts.map((p) => <tr key={p.key}><td>{p.label}</td><td className="muted">{p.box}</td><td className="num">{inr(p.amount)}</td></tr>)}
          <tr className="total"><td>Total</td><td /><td className="num">{inr(c.amount)}</td></tr>
        </tbody>
      </table>
      <div className="muted small">{c.in_words}{c.worked_to && c.status === "prepared" && !late && <> · Interest is worked out up to {dmy(c.worked_to)}, the expected filing date.</>}</div>
      {late && <div className="alert warn">Interest is worked out only up to {dmy(c.worked_to)}, the expected filing date, and that day has passed. Change the date at the top of the sheet first; otherwise too little is paid.</div>}
      {c.status === "paid" ? (
        <div className="alert info">Paid {inr(c.paid_amount)} on {dmy(c.deposited_on)} · BSR code {c.bsr_code} · serial no. {c.serial_no}{c.crn && ` · CRN ${c.crn}`}{c.kind !== "regular" && ". It stands in the taxes paid of the return."}</div>
      ) : <>
        <div className="row" style={{ flexWrap: "wrap" }}>
          <label className="row small">CRN <input className="input" style={{ width: 170 }} aria-label="CRN" placeholder="given by e-Pay Tax" value={crn} onChange={(e) => setCrn(e.target.value)} onBlur={() => crn !== c.crn && run(() => onCrn(crn))} /></label>
          <span className="grow" />
          <button className="btn sm ghost danger" onClick={() => confirm("Cancel this challan? It has not been paid.") && run(onCancel)}>Cancel challan</button>
          {!recording && <button className="btn sm primary" onClick={() => setRecording(true)}>It is paid: record it</button>}
        </div>
        {recording && (
          <form className="stack recorded" onSubmit={(e) => { e.preventDefault(); run(() => onPaid({ ...paid, amount: paid.amount.replace(/[,₹\s]/g, ""), crn })); }}>
            <div className="grid-4">
              {field("bsr_code", "BSR code", { maxLength: 7, autoFocus: true, placeholder: "7 characters" })}
              {field("deposited_on", "Date of deposit", { type: "date", max: today() })}
              {field("serial_no", "Challan serial no.", { inputMode: "numeric", maxLength: 5 })}
              {field("amount", "Amount paid", { inputMode: "decimal" })}
            </div>
            <div className="row"><button className="btn sm primary">Record the payment</button><button type="button" className="btn sm" onClick={() => setRecording(false)}>Not yet</button></div>
          </form>
        )}
      </>}
      {error && <div className="alert err" role="alert">{error}</div>}
      <div><button className="btn sm" onClick={onPrint}>Print</button></div>
    </div>
  );
}

/** On paper: the particulars for the counter or the file. It does not copy the department's form, and says so. */
function PrintedChallan({ c }: { c: Challan }) {
  const head: [string, string][] = [["PAN", c.pan], ["Name", c.name], ["Address", c.address || "-"], ["Assessment year", c.ay], ["Major head", `${c.major_head} - ${c.major_label}`], ["Minor head", `${c.minor_head} - ${c.minor_label}`],
    ...(c.demand ? [["Demand", `${c.demand.reference || "-"} dated ${dmy(c.demand.dated)}`] as [string, string]] : []), ...(c.quarter_label ? [["Instalment", c.quarter_label] as [string, string]] : []), ["CRN", c.crn || "____________________"]];
  return (
    <div className="print-sheet">
      <h1>Particulars of income-tax payment</h1>
      <p className="lead">{c.kind_label}, A.Y. {c.ay}</p>
      <table className="head"><tbody>{head.map(([k, v]) => <tr key={k}><th>{k}</th><td>{v}</td></tr>)}</tbody></table>
      <table>
        <thead><tr><th>Component</th><th>Box on the challan</th><th className="num">Amount (Rs)</th></tr></thead>
        <tbody>
          {c.parts.map((p) => <tr key={p.key}><td>{p.label}</td><td>{p.box}</td><td className="num">{inr(p.amount)}</td></tr>)}
          <tr className="total"><td>Total</td><td /><td className="num">{inr(c.amount)}</td></tr>
        </tbody>
      </table>
      <p>{c.in_words}</p>
      <table className="head"><tbody>
        <tr><th>Paid by</th><td>Cash / cheque / draft no. ________________ dated ____________ drawn on ____________________</td></tr>
        <tr><th>BSR code</th><td>{c.bsr_code || "______________"}</td></tr>
        <tr><th>Date of deposit</th><td>{c.deposited_on ? dmy(c.deposited_on) : "______________"}</td></tr>
        <tr><th>Challan serial no.</th><td>{c.serial_no || "______________"}</td></tr>
      </tbody></table>
      <p className="foot">Prepared from the computation on {dmy(c.prepared_on)}. This sheet is not the department's challan: the challan with its reference number (CRN) is created on the e-filing portal under e-Pay Tax, with these figures.</p>
    </div>
  );
}
