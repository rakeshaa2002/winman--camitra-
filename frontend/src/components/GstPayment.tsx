// e-Payment for a month that has no return of its own: both ways of working it out, side by side, with what each means for
// the interest, and what was paid.
import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { dmy, errorText, inr, today } from "../format";
import { gst } from "../gstApi";
import type { Payment, Values } from "../gstApi";
import FixedRows from "./FixedRows";
import GstChallans from "./GstChallans";

const HEADS = [["igst", "IGST"], ["cgst", "Central Tax"], ["sgst", "State Tax"], ["cess", "Cess"]];

export default function GstPayment({ reg, on, title, onClose, onChanged }: { reg: number; on: string; title: string; onClose: () => void; onChanged: () => void }) {
  const qc = useQueryClient();
  const key = ["gst-payment", reg, on];
  const q = useQuery({ queryKey: key, queryFn: () => gst.payment(reg, on), gcTime: 0, staleTime: 0, refetchOnWindowFocus: false });
  const p = q.data;
  const box = useRef<HTMLDivElement>(null);
  const [error, setError] = useState<{ key: string; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const line = useRef<Promise<boolean>>(Promise.resolve(true));
  useEffect(() => { const t = setTimeout(() => box.current?.focus(), 0); return () => clearTimeout(t); }, []);
  const send = (what: string, data: Values) => {
    const next = line.current.then(async () => {
      setBusy(true);
      try { qc.setQueryData<Payment>(key, await gst.pay(reg, on, data)); setError(null); onChanged(); return true; } catch (e) { setError({ key: what, text: errorText(e) }); return false; } finally { setBusy(false); }
    });
    line.current = next;
    return next;
  };
  const close = async () => {
    (document.activeElement as HTMLElement | null)?.blur?.();
    await new Promise((done) => setTimeout(done, 0));
    if (!(await line.current)) { line.current = Promise.resolve(true); box.current?.focus(); return; }
    onClose();
  };
  const heads = HEADS.filter(([h]) => !p?.hidden.some((x) => x.key === `show_${h}`) || p?.methods.some((m) => Number(m.heads[h])));
  const figures = (sections: Payment["sections"]) => <FixedRows blocks={sections} error={error} onPut={(k, v) => send(k, { key: k, value: v })} />;
  const inside = error && p?.sections.some((b) => b.rows.some((r) => Object.values(r.cells).some((c) => c.key === error.key)));
  return (
    <div className="overlay" onMouseDown={close}>
      <div className="drawer wide-drawer" ref={box} tabIndex={-1} role="dialog" aria-label={title} onMouseDown={(e) => e.stopPropagation()}
           onKeyDown={(e) => { if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); if (!e.repeat) close(); } else if (e.key === "F11") e.preventDefault(); }}>
        <div className="drawer-head">
          <h2 className="grow">{title} {p && <span className="muted small">{p.period}{p.due_date && ` · due on ${dmy(p.due_date)}`}</span>}</h2>
          <span className={`saving${busy ? " on" : ""}`} role="status">{busy ? "Saving…" : ""}</span>
          <button className="btn ghost" onClick={close} aria-label="Close">✕</button>
        </div>
        <div className="drawer-body stack" style={{ gap: 16 }}>
          {q.isLoading && <div className="muted">Loading…</div>}
          {q.error && !p && <div className="alert err">{errorText(q.error)}</div>}
          {p && <>
            <table className="methods">
              <thead><tr><td />{p.methods.map((m) => <th key={m.code} scope="col" className={p.method === m.code ? "on" : ""}>{m.label} {m.safe && <span className="badge ok">Safe harbour</span>}{p.method === m.code && <span className="badge teal">Chosen</span>}<div className="muted small">{m.said}</div></th>)}</tr></thead>
              <tbody>
                {heads.map(([h, name]) => <tr key={h}><th scope="row">{name}</th>{p.methods.map((m) => <td key={m.code} className="num">{m.known ? inr(m.heads[h]) || "0" : "?"}</td>)}</tr>)}
                <tr className="total"><th scope="row">To be paid</th>{p.methods.map((m) => <td key={m.code} className="num">{m.known ? inr(m.total) || "0" : "?"}</td>)}</tr>
                <tr><th scope="row">Interest</th>{p.methods.map((m) => <td key={m.code} className="said">{m.interest}</td>)}</tr>
                <tr><td />{p.methods.map((m) => <td key={m.code}><button className={`btn sm${m.safe ? " primary" : ""}`} disabled={!m.known || busy} title={m.known ? "" : "Enter first what was paid in cash with the last return"} onClick={() => send("use", { use: m.code })}>Pay this sum</button></td>)}</tr>
              </tbody>
            </table>
            {error && !inside && <div className="alert err" role="alert">{error.text}</div>}
            {figures(p.sections)}
            <div className="grid-4 recorded">
              <label className="field"><span>Paid by</span><select className="select" name="method" value={p.method} onChange={(e) => send("method", { method: e.target.value })}><option value="">Not chosen yet</option>{p.methods.map((m) => <option key={m.code} value={m.code}>{m.label}</option>)}</select></label>
              <label className="field"><span>Paid on</span><input className="input" type="date" name="paid_on" max={today()} key={`d${p.paid_on}`} defaultValue={p.paid_on ?? ""} onBlur={(e) => { if (e.target.value !== (p.paid_on ?? "")) send("paid_on", { paid_on: e.target.value || null }); }} /></label>
              <label className="field"><span>Challan No. (CPIN / CIN)</span><input className="input" name="challan_no" maxLength={30} key={`c${p.challan_no}`} defaultValue={p.challan_no} onBlur={(e) => { if (e.target.value.trim() !== p.challan_no) send("challan_no", { challan_no: e.target.value }); }} /></label>
              <div className="field-shown"><span>Interest</span><b>{Number(p.interest) ? `Rs ${inr(p.interest)}` : p.paid_on ? "None" : "-"}</b>{p.late > 0 && <em className="small late">{p.late} day{p.late === 1 ? "" : "s"} late</em>}{Number(p.interest) > 0 && <em className="small">Goes into the set-off of the quarter</em>}</div>
            </div>
            <section className="stack">
              <h3>Challan (PMT-06) <span className="muted small">for the sum of the method that is chosen; entered as paid, it fills in "Paid on" and the challan number above</span></h3>
              {p.method ? <GstChallans reg={reg} on={on} onChanged={() => { q.refetch(); onChanged(); }} /> : <div className="muted small">Choose first which sum is paid.</div>}
            </section>
          </>}
        </div>
        <div className="drawer-foot"><div className="help-keys grow"><span>The payment itself is made on the portal; it is kept here for the set-off of the quarter.</span><span><span className="kbd">F12</span> or <span className="kbd">Esc</span> close</span></div><button className="btn" onClick={close}>Close</button></div>
      </div>
    </div>
  );
}
