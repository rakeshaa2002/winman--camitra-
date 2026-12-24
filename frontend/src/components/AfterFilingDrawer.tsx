// One filed return: every status with its date, the department's orders and their figures against ours, the payment of a
// demand, and how the matter was closed. Which ways to go on are offered depends on what was found.
import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import { api, openFile } from "../api";
import { dmy, errorText, inr, today } from "../format";
import type { AfterFiling, FilingState, Money, Order, PostFilingRow } from "../types";
import ChallanDrawer from "./ChallanDrawer";

/** Tax is positive and a refund negative on the server; in words that is easier to read. */
export function TaxOrRefund({ v }: { v: Money }) {
  if (v === null) return <span className="muted">-</span>;
  const n = Number(v);
  return n === 0 ? <>Nil</> : <>{inr(v, { abs: true })} <span className={`badge ${n > 0 ? "warn" : "teal"}`}>{n > 0 ? "tax" : "refund"}</span></>;
}

export const differenceText = (r: PostFilingRow) => ({ "": "", same: "Nil", demand: `${inr(r.difference, { abs: true })} more to pay`, refund_reduced: `${inr(r.difference, { abs: true })} less refund`, refund_increased: `${inr(r.difference, { abs: true })} more refund` }[r.kind]);

type Do = (fn: () => Promise<FilingState>) => Promise<boolean>;

export default function AfterFilingDrawer({ compId, onClose, onChanged }: { compId: number; onClose: () => void; onChanged: () => void }) {
  const qc = useQueryClient();
  const nav = useNavigate();
  const key = ["filing", compId];
  const q = useQuery({ queryKey: key, queryFn: () => api.filing(compId), gcTime: 0 });
  const [error, setError] = useState("");
  const [pay, setPay] = useState<number | null>(null);
  const [adding, setAdding] = useState<"status" | "order" | null>(null);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => { const t = setTimeout(() => ref.current?.focus(), 0); return () => clearTimeout(t); }, []);
  const run: Do = async (fn) => {
    setError("");
    try {
      qc.setQueryData(key, await fn());
      qc.removeQueries({ queryKey: ["sheet", compId] });
      onChanged();
      return true;
    } catch (e) { setError(errorText(e)); return false; }
  };
  const f = q.data, a = f?.after;
  const file = (id: number) => openFile(`/documents/${id}/file`).catch((e) => setError(errorText(e)));

  return (
    <div className="overlay" onMouseDown={onClose}>
      <div className="drawer" ref={ref} tabIndex={-1} role="dialog" aria-label="After filing" onMouseDown={(e) => e.stopPropagation()}
           onKeyDown={(e) => { if (e.key === "Escape" && !pay) { e.preventDefault(); if (adding) setAdding(null); else onClose(); } }}>
        <div className="drawer-head">
          <h2 className="grow">{a ? <>{a.name} <span className="muted" style={{ fontWeight: 400 }}>{a.pan} · A.Y. {a.ay} · u/s {a.filing_section}</span></> : "After filing"}</h2>
          {a && <Link className="btn sm" to={`/computations/${compId}`}>Open the computation</Link>}
          <button className="btn ghost" onClick={onClose} aria-label="Close">✕</button>
        </div>
        <div className="drawer-body stack" style={{ gap: 14 }}>
          {(error || q.error) && <div className="alert err" role="alert">{error || errorText(q.error)}</div>}
          {q.isLoading && <div className="muted">Loading…</div>}
          {f && a && <>
            <section className="card figures">
              <div><span>As per the return</span><b><TaxOrRefund v={a.filed} /></b></div>
              <div><span>As per the intimation</span><b><TaxOrRefund v={a.assessed} /></b></div>
              <div><span>Difference</span><b className={a.is_difference ? "differs" : ""}>{differenceText(a) || "-"}</b></div>
              <div><span>{a.closed ? "Closed" : "Open"}</span><b>{a.closed ? (a.by_itself ? "By itself" : `By ${a.closed_by}`) : a.state_label}</b></div>
            </section>

            <section className="card stack">
              <div className="row"><h3 className="grow">Status history</h3>{adding !== "status" && <button className="btn sm" onClick={() => setAdding("status")}>Add a status</button>}</div>
              <ol className="history">
                {a.history.map((h, i) => <li key={i} className={i === a.history.length - 1 ? "last" : ""}><b>{dmy(h.on)}</b><span className="grow">{h.label}{h.note && <span className="muted small"> · {h.note}</span>}</span><span className="muted small">{h.source}</span></li>)}
              </ol>
              {adding === "status" && <StatusForm a={a} onCancel={() => setAdding(null)} onSave={async (s, on, note) => { if (await run(() => api.addFilingStatus(compId, s, on, note))) setAdding(null); }} />}
            </section>

            <section className="card stack">
              <div className="row"><h3 className="grow">Intimations and notices</h3>{adding !== "order" && <button className="btn sm" onClick={() => setAdding("order")}>Record an intimation or notice</button>}</div>
              {a.orders.length === 0 && adding !== "order" && <div className="muted small">None yet. The intimation u/s 143(1) comes by e-mail and is on the portal.</div>}
              {a.orders.map((o) => <OrderLine key={o.id} o={o} parts={a.components} onFile={file} onPay={() => setPay(o.id)} />)}
              {adding === "order" && <OrderForm a={a} onCancel={() => setAdding(null)} onSave={async (form) => { if (await run(() => api.addIntimation(compId, form))) setAdding(null); }} />}
            </section>

            <Closing a={a} run={run} onClose={async (route, reason, start) => {
              await run(async () => {
                const done = await api.closeReturn(compId, route, reason, start);
                if (done.new_computation_id) { qc.invalidateQueries({ queryKey: ["computations"] }); nav(`/computations/${done.new_computation_id}`); }
                return done;
              });
            }} />
            <Kept key={`${a.ack_no}|${a.remarks}`} f={f} a={a} run={run} onFile={file} />
          </>}
        </div>
      </div>
      {pay && <div onMouseDown={(e) => e.stopPropagation()}><ChallanDrawer compId={compId} what={{ kind: "regular", demand_id: pay }} onClose={() => { setPay(null); ref.current?.focus(); }}
                                                                             onPaid={() => { run(() => api.filing(compId)); }} /></div>}
    </div>
  );
}

function StatusForm({ a, onSave, onCancel }: { a: AfterFiling; onSave: (state: string, on: string, note: string) => void; onCancel: () => void }) {
  const [state, setState] = useState(""), [on, setOn] = useState(today()), [note, setNote] = useState("");
  return (
    <form className="stack recorded" onSubmit={(e) => { e.preventDefault(); onSave(state, on, note); }}>
      <div className="grid-3">
        <label className="field"><span>Status on the portal</span><select className="select" required autoFocus value={state} onChange={(e) => setState(e.target.value)}>
          <option value="">Select…</option>{a.states.map((s) => <option key={s.code} value={s.code}>{s.label}</option>)}</select></label>
        <label className="field"><span>Date</span><input className="input" type="date" required min={a.filed_on ?? undefined} max={today()} value={on} onChange={(e) => setOn(e.target.value)} /></label>
        <label className="field"><span>Note</span><input className="input" value={note} onChange={(e) => setNote(e.target.value)} /></label>
      </div>
      <div className="row"><button className="btn sm primary">Add</button><button type="button" className="btn sm" onClick={onCancel}>Cancel</button></div>
    </form>
  );
}

function OrderLine({ o, parts, onFile, onPay }: { o: Order; parts: AfterFiling["components"]; onFile: (id: number) => void; onPay: () => void }) {
  const amount = Number(o.amount);
  return (
    <div className="order">
      <div className="row"><b className="grow">{o.kind_label} of {dmy(o.dated)}</b>
        {o.kind !== "139(9)" && <span className={`badge ${amount > 0 ? "err" : "ok"}`}>{amount > 0 ? `demand ${inr(o.amount)}` : amount < 0 ? `refund ${inr(o.amount, { abs: true })}` : "no demand or refund"}</span>}
        {o.document && <button className="btn sm" onClick={() => onFile(o.document!.id)}>PDF</button>}
        {o.left !== null && Number(o.left) > 0 && <button className="btn sm primary" onClick={onPay}>Pay this ({inr(o.left)})</button>}
        {o.left !== null && Number(o.left) <= 0 && <span className="badge ok">paid</span>}</div>
      <div className="muted small">{[o.reference && `Reference ${o.reference}`, o.demand_reference && `Demand no. ${o.demand_reference}`, o.respond_by && `Answer by ${dmy(o.respond_by)}`, o.note,
        parts.filter((p) => Number(o.parts[p.key] ?? 0)).map((p) => `${p.label} ${inr(o.parts[p.key])}`).join(", ")].filter(Boolean).join(" · ")}</div>
    </div>
  );
}

function OrderForm({ a, onSave, onCancel }: { a: AfterFiling; onSave: (form: FormData) => void; onCancel: () => void }) {
  const [kind, setKind] = useState("143(1)"), [result, setResult] = useState("nil");
  const notice = kind === "139(9)";
  const send = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    for (const [k, v] of [...form.entries()]) {
      if (typeof v === "string" && !v.trim() || v instanceof File && !v.size) form.delete(k);
      else if (typeof v === "string" && (k === "amount" || k.startsWith("part_"))) form.set(k, v.replace(/[,₹\s]/g, ""));
    }
    onSave(form);
  };
  const text = (name: string, label: string, more: React.InputHTMLAttributes<HTMLInputElement> = {}) => <label className="field"><span>{label}</span><input className="input" name={name} {...more} /></label>;
  return (
    <form className="stack recorded" onSubmit={send}>
      <div className="grid-3">
        <label className="field"><span>What came</span><select className="select" name="kind" autoFocus value={kind} onChange={(e) => setKind(e.target.value)}>{a.order_kinds.map((k) => <option key={k.code} value={k.code}>{k.label}</option>)}</select></label>
        {text("dated", "Date of the order", { type: "date", required: true, min: a.filed_on ?? undefined, max: today() })}
        {text("reference", "Document no. (DIN)")}
        {!notice && <label className="field"><span>It shows</span><select className="select" name="result" value={result} onChange={(e) => setResult(e.target.value)}>
          <option value="nil">No demand and no refund</option><option value="refund">A refund</option><option value="demand">A demand</option></select></label>}
        {!notice && result !== "nil" && text("amount", result === "demand" ? "Amount of the demand" : "Amount of the refund", { required: true, inputMode: "decimal", className: "input num" })}
        {!notice && result === "demand" && text("demand_reference", "Demand reference no.")}
        {notice && text("respond_by", "Answer by (blank: the usual time)", { type: "date" })}
        {text("note", "Note")}
        <label className="field"><span>The order (PDF)</span><input type="file" name="file" accept="application/pdf" /></label>
      </div>
      {!notice && result === "demand" && <details><summary className="small">Breakup of the demand, if the order gives one (the challan then carries it)</summary>
        <div className="grid-3" style={{ marginTop: 6 }}>{a.components.map((c) => <div key={c.key}>{text(`part_${c.key}`, c.label, { inputMode: "decimal", className: "input num" })}</div>)}</div></details>}
      <div className="row"><button className="btn sm primary">Record</button><button type="button" className="btn sm" onClick={onCancel}>Cancel</button></div>
    </form>
  );
}

function Closing({ a, run, onClose }: { a: AfterFiling; run: Do; onClose: (route: string, reason: string, start: boolean) => void }) {
  const [route, setRoute] = useState(""), [reason, setReason] = useState(""), [start, setStart] = useState(true);
  const r = a.routes.find((x) => x.code === route);
  if (a.closed) {
    return (
      <section className="card stack">
        <div className="row"><h3 className="grow">Closed {a.by_itself ? "by itself" : `by ${a.closed_by}`}</h3><button className="btn sm" onClick={() => run(() => api.reopenReturn(a.computation_id))}>Open it again</button></div>
        <div>{[a.route !== "none" && a.route_label, a.reason].filter(Boolean).join(". ")}</div>
      </section>
    );
  }
  return (
    <form className="card stack" onSubmit={(e) => { e.preventDefault(); onClose(route, reason, !!r?.starts_return && start); }}>
      <h3>How to go on</h3>
      {a.routes.map((x) => (
        <label key={x.code} className={`choice${route === x.code ? " on" : ""}`}>
          <input type="radio" name="route" checked={route === x.code} onChange={() => setRoute(x.code)} />
          <span><b>{x.label}</b>{x.until && <span className={`small ${x.over ? "info-error" : "muted"}`}>{x.over ? `The time for this ended on ${dmy(x.until)}` : `Open until ${dmy(x.until)}`}</span>}</span>
        </label>
      ))}
      {r && <>
        <label className="field"><span>Reason (kept with the return)</span><textarea className="input" rows={2} required value={reason} onChange={(e) => setReason(e.target.value)} /></label>
        {r.starts_return && <label className="row small"><input type="checkbox" checked={start} onChange={(e) => setStart(e.target.checked)} />Start that return now, as a copy of this one</label>}
        <div className="row"><button className="btn primary" disabled={!reason.trim()}>Close{r.starts_return && start ? " and start it" : ""}</button></div>
      </>}
    </form>
  );
}

/** What is kept with the filed return: acknowledgement, verification, remarks. */
function Kept({ f, a, run, onFile }: { f: FilingState; a: AfterFiling; run: Do; onFile: (id: number) => void }) {
  const [remarks, setRemarks] = useState(a.remarks), [ack, setAck] = useState("");
  const send = (k: string, v: string | File) => { const form = new FormData(); form.append(k, v); return run(() => api.acknowledgement(a.computation_id, form)); };
  return (
    <section className="card stack">
      <h3>Acknowledgement and remarks</h3>
      <div className="row" style={{ flexWrap: "wrap" }}>
        <span>Filed on <b>{dmy(a.filed_on)}</b></span>
        {a.ack_no ? <span>· acknowledgement no. <b>{a.ack_no}</b></span>
          : <span className="row"><input className="input" aria-label="Acknowledgement no." placeholder="Acknowledgement no." inputMode="numeric" value={ack} onChange={(e) => setAck(e.target.value)} /><button className="btn sm" disabled={!ack.trim()} onClick={() => send("ack_no", ack.trim())}>Save</button></span>}
        {f.verification && <span className="muted">· {f.verification_options.find((o) => o.code === f.verification)?.label}{f.verified_on ? `, verified on ${dmy(f.verified_on)}` : ", not verified yet"}</span>}
      </div>
      <div className="row">{f.acknowledgement && <button className="btn sm" onClick={() => onFile(f.acknowledgement!.id)}>Open the acknowledgement</button>}
        <label className="row small">{f.acknowledgement ? "Replace it" : "Acknowledgement (PDF)"} <input type="file" aria-label="Acknowledgement PDF" accept="application/pdf" onChange={(e) => e.target.files?.[0] && send("file", e.target.files[0])} /></label></div>
      <label className="field"><span>Remarks</span><input className="input" value={remarks} onChange={(e) => setRemarks(e.target.value)} onBlur={() => remarks.trim() !== a.remarks && run(() => api.setRemarks(a.computation_id, remarks))} /></label>
    </section>
  );
}
