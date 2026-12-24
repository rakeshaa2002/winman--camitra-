// Challans: made here with the whole breakup (tax, interest, late fee under each head), paid on the portal, and entered
// again as the portal returned them. The figures come from the return, which holds them apart already: typed again, money
// lands under the wrong head and does not clear the demand.
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { dmy, errorText, inr, today } from "../format";
import { gst } from "../gstApi";
import type { ChallanMatrix, Challans, GstChallan } from "../gstApi";

const money = (v: string | undefined) => (Number(v) ? inr(v) : "");

/** Kinds of payment down, heads across: as the challan of the portal has them. */
export function Matrix({ m }: { m: ChallanMatrix }) {
  const rows = m.rows.filter((r) => Number(r.total));
  return (
    <table className="list challan-matrix">
      <thead><tr><th />{m.heads.map((h) => <th key={h.name} className="num">{h.label}</th>)}<th className="num">Total</th></tr></thead>
      <tbody>
        {rows.map((r) => <tr key={r.code} data-part={r.code}><th scope="row">{r.label}</th>{m.heads.map((h) => <td key={h.name} className="num">{money(r[h.name])}</td>)}<td className="num">{money(r.total)}</td></tr>)}
        {!rows.length && <tr><td colSpan={m.heads.length + 2} className="muted">Nothing to pay.</td></tr>}
      </tbody>
      {rows.length > 0 && <tfoot><tr><th scope="row">Total</th>{m.heads.map((h) => <td key={h.name} className="num">{money(m.total[h.name]) || "0"}</td>)}<td className="num"><b>{inr(m.total.total)}</b></td></tr></tfoot>}
    </table>
  );
}

/** One challan. Not paid yet: what the portal returned is entered here; paid: it is shown. */
function One({ c, onChanged }: { c: GstChallan; onChanged: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const run = async (call: () => Promise<unknown>) => { setBusy(true); setError(""); try { await call(); onChanged(); } catch (e) { setError(errorText(e)); } finally { setBusy(false); } };
  const pay = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    run(() => gst.payChallan(c.id, Object.fromEntries([...f.entries()].map(([k, v]) => [k, String(v)]))));
  };
  return (
    <div className="card stack challan" data-challan={c.id} style={{ padding: "10px 12px", gap: 10 }}>
      <div className="row"><b>{c.for}</b><span className="badge">{c.kind_label}</span>{c.cause_label && <span className="badge indigo">{c.cause_label}</span>}<span className="grow" />
        {c.is_paid ? <span className="badge ok">Paid on {dmy(c.paid_on)}</span> : <span className="badge warn">Not entered as paid</span>}</div>
      <Matrix m={c.matrix} />
      {c.note && <div className="muted small">{c.note}</div>}
      {c.is_paid ? (
        <div className="grid-4 small"><div className="field-shown"><span>CPIN</span><b>{c.cpin}</b></div><div className="field-shown"><span>BSR code</span><b>{c.bsr_code}</b></div><div className="field-shown"><span>Challan serial No. (CIN)</span><b>{c.serial_no}</b></div><div className="field-shown"><span>Amount</span><b>Rs {inr(c.paid_amount)}</b></div></div>
      ) : (
        <form className="stack" style={{ gap: 8 }} onSubmit={pay}>
          <div className="muted small">Make the payment on the portal with these amounts under these heads (Services › Payments › Create Challan). Then enter the challan as the portal returned it.</div>
          <div className="grid-4">
            <label className="field"><span>CPIN</span><input className="input" name="cpin" required inputMode="numeric" maxLength={14} /></label>
            <label className="field"><span>BSR code of the bank</span><input className="input" name="bsr_code" required maxLength={11} style={{ textTransform: "uppercase" }} /></label>
            <label className="field"><span>Date of deposit</span><input className="input" type="date" name="paid_on" required max={today()} /></label>
            <label className="field"><span>Challan serial No. (CIN)</span><input className="input" name="serial_no" required maxLength={20} style={{ textTransform: "uppercase" }} /></label>
            <label className="field"><span>Amount paid</span><input className="input num" name="paid_amount" required inputMode="decimal" defaultValue={Number(c.total)} /></label>
            <label className="field"><span>Bank reference (optional)</span><input className="input" name="reference" maxLength={20} /></label>
          </div>
          <div className="row"><button className="btn sm primary" disabled={busy}>Enter the payment</button><span className="grow" />{c.can_delete && <button type="button" className="btn sm danger" disabled={busy} onClick={() => { if (confirm("Delete this challan? A record of it is kept.")) run(() => gst.dropChallan(c.id)); }}>Delete challan</button>}</div>
        </form>
      )}
      {error && <div className="alert err" role="alert">{error}</div>}
    </div>
  );
}

/** The challans of one return, or of one month that has only a payment, with the button that makes the next one. */
export default function GstChallans({ reg, ret, on, onChanged }: { reg: number; ret?: number; /** a day of the month, where the month has only a payment */ on?: string; onChanged: () => void }) {
  const qc = useQueryClient();
  const key = ["gst-challans", reg, ret ?? 0];
  const q = useQuery({ queryKey: key, queryFn: () => gst.challans(reg, ret), gcTime: 0, staleTime: 0 });
  const [draft, setDraft] = useState<Awaited<ReturnType<typeof gst.challanDraft>> | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const of = ret ? { ret } : { on };
  const again = () => { qc.invalidateQueries({ queryKey: ["gst-challans"] }); onChanged(); };
  const run = async (call: () => Promise<unknown>) => { setBusy(true); setError(""); try { await call(); } catch (e) { setError(errorText(e)); } finally { setBusy(false); } };
  const mine = (q.data?.challans ?? []).filter((c) => (ret ? c.return === ret : on ? c.kind === "PMT06" && !c.return && c.on.slice(0, 7) === on.slice(0, 7) : true));
  return (
    <div className="stack challans" style={{ gap: 10 }}>
      {mine.map((c) => <One key={c.id} c={c} onChanged={again} />)}
      {draft && <div className="card stack" style={{ padding: "10px 12px", gap: 10 }} data-draft>
        <div className="row"><b>Challan for {draft.for}</b><span className="grow" /><span className="muted small">not made yet</span></div>
        <Matrix m={draft.matrix} />
        {draft.note && <div className="muted small">{draft.note}</div>}
        <div className="row"><button className="btn sm primary" disabled={busy || !Number(draft.total)} onClick={() => run(async () => { await gst.makeChallan(reg, { kind: "PMT06", ...of }); setDraft(null); again(); })}>Create challan for Rs {inr(draft.total) || "0"}</button><button className="btn sm" onClick={() => setDraft(null)}>Cancel</button></div>
      </div>}
      {!draft && !mine.some((c) => !c.is_paid) && <div className="row"><button className="btn sm primary" disabled={busy} onClick={() => run(async () => setDraft(await gst.challanDraft(reg, of)))}>Create challan</button><span className="muted small">With tax, interest and late fee apart, under each head, as the return has them.</span></div>}
      {error && <div className="alert err" role="alert">{error}</div>}
    </div>
  );
}

/** Every challan of a GSTIN, and DRC-03: a voluntary payment, for what a reconciliation or an auditor finds. */
export interface VoluntaryStart { cause: string; span: string; on: string; breakup: Record<string, Record<string, string>> }

export function ChallanBook({ reg, start, onClose }: { reg: number; /** a DRC-03 begun elsewhere, with its amounts */ start?: VoluntaryStart; onClose: () => void }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["gst-challans", reg, 0], queryFn: () => gst.challans(reg), gcTime: 0, staleTime: 0 });
  const d = q.data;
  const [adding, setAdding] = useState(!!start);
  const again = () => qc.invalidateQueries({ queryKey: ["gst-challans"] });
  return (
    <div className="overlay" onMouseDown={onClose}>
      <div className="drawer wide-drawer" role="dialog" aria-label="Challans" onMouseDown={(e) => e.stopPropagation()} onKeyDown={(e) => { if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); onClose(); } }}>
        <div className="drawer-head"><h2 className="grow">Challans <span className="muted small">PMT-06 and DRC-03 of this GSTIN</span></h2><button className="btn ghost" autoFocus aria-label="Close" onClick={onClose}>✕</button></div>
        <div className="drawer-body stack" style={{ gap: 14 }}>
          {q.error && <div className="alert err">{errorText(q.error)}</div>}
          {d && !adding && <div className="row"><button className="btn sm primary" onClick={() => setAdding(true)}>New DRC-03 (voluntary payment)</button><span className="muted small">For liability that a reconciliation, the annual return or an auditor finds. A challan for a return is made from the return (e-Pay).</span></div>}
          {d && adding && <Voluntary reg={reg} lists={d} start={start} onDone={() => { setAdding(false); again(); }} onCancel={() => setAdding(false)} />}
          {d?.challans.map((c) => <One key={c.id} c={c} onChanged={again} />)}
          {d && !d.challans.length && !adding && <div className="muted">No challan yet.</div>}
        </div>
      </div>
    </div>
  );
}

function Voluntary({ reg, lists, start, onDone, onCancel }: { reg: number; lists: Challans; start?: VoluntaryStart; onDone: () => void; onCancel: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const heads = lists.heads, parts = lists.parts;
  const send = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const breakup: Record<string, Record<string, string>> = {};
    heads.forEach((h) => parts.forEach((p) => { const v = String(f.get(`${h.name}.${p.value}`) ?? "").replace(/,/g, "").trim(); if (v) (breakup[h.name] ??= {})[p.value] = v; }));
    setBusy(true); setError("");
    try { await gst.makeChallan(reg, { kind: "DRC03", cause: f.get("cause"), span: f.get("span"), on: f.get("on"), note: f.get("note"), breakup }); onDone(); } catch (x) { setError(errorText(x)); setBusy(false); }
  };
  return (
    <form className="card stack" style={{ padding: "12px 14px", gap: 10 }} aria-label="New DRC-03" onSubmit={send}>
      <b>DRC-03: voluntary payment</b>
      <div className="grid-4">
        <label className="field"><span>Cause of payment</span><select className="select" name="cause" required defaultValue={start?.cause ?? ""}><option value="" disabled>Choose</option>{lists.causes.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}</select></label>
        <label className="field"><span>For a</span><select className="select" name="span" defaultValue={start?.span ?? lists.spans[0]?.value}>{lists.spans.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}</select></label>
        <label className="field"><span>A day in that period</span><input className="input" type="date" name="on" required max={today()} defaultValue={start?.on} /></label>
        <label className="field"><span>Note</span><input className="input" name="note" maxLength={300} /></label>
      </div>
      <table className="list challan-matrix">
        <thead><tr><th />{heads.map((h) => <th key={h.name} className="num">{h.label}</th>)}</tr></thead>
        <tbody>{parts.map((p) => <tr key={p.value}><th scope="row">{p.label}</th>{heads.map((h) => <td key={h.name}><input className="input num" name={`${h.name}.${p.value}`} aria-label={`${p.label}, ${h.label}`} inputMode="numeric" defaultValue={start?.breakup[h.name]?.[p.value]} /></td>)}</tr>)}</tbody>
      </table>
      <div className="muted small">Whole rupees. Each amount goes under its own head and kind: that is how it is set off against the demand.</div>
      {error && <div className="alert err" role="alert">{error}</div>}
      <div className="row"><button className="btn sm primary" disabled={busy}>Create challan</button><button type="button" className="btn sm" onClick={onCancel}>Cancel</button></div>
    </form>
  );
}
