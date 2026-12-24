// One purchase of the books, corrected from the reconciliation, with what GSTR-2B says beside each field that is not the same.
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { dmy, errorText, inr, parseTyped } from "../format";
import { gst } from "../gstApi";
import type { PurchaseOf, Recon } from "../gstApi";

const HEADS = [["taxable_value", "Taxable value"], ["igst", "IGST"], ["cgst", "Central Tax"], ["sgst", "State Tax"], ["cess", "Cess"]];
type Held = PurchaseOf & { lines: Record<string, string>[] };
const empty = () => ({ gst_rate: "", ...Object.fromEntries(HEADS.map(([h]) => [h, ""])) });

export default function GstPurchase({ reg, on, row, onSend, onClose, error }: {
  reg: number; on: string; row: number; /** the call gets the view that is shown, and what it answers goes there */ onSend: (call: (view: string) => Promise<Recon>) => Promise<boolean>; onClose: () => void; error: string;
}) {
  const q = useQuery({ queryKey: ["gst-purchase", reg, on, row], queryFn: () => gst.purchase(reg, on, row), gcTime: 0, staleTime: 0, refetchOnWindowFocus: false });
  const [p, setP] = useState<Held | null>(null);
  const [busy, setBusy] = useState(false);
  const [tried, setTried] = useState(false);
  const d = q.data;
  useEffect(() => { if (d && !p) setP(d.purchase); }, [d]); // eslint-disable-line react-hooks/exhaustive-deps
  const set = (name: keyof PurchaseOf, value: string | boolean) => setP((x) => x && { ...x, [name]: value });
  const setLine = (i: number, name: string, value: string) => setP((x) => x && { ...x, lines: x.lines.map((l, n) => (n === i ? { ...l, [name]: value } : l)) });
  const send = async (call: (view: string) => Promise<Recon>) => { setBusy(true); setTried(true); if (!(await onSend(call))) setBusy(false); };
  /** What the other side has, where it is not the same. One click takes it. */
  const theirs = (name: keyof PurchaseOf, shown: (v: string) => string = (v) => v) => {
    const v = d?.twob?.[name];
    if (v === undefined || v === "" || !p || v === p[name]) return null;
    return <button type="button" className="mini theirs" title="Take this over" onClick={() => set(name, v)}>GSTR-2B: {typeof v === "boolean" ? (v ? "Yes" : "No") : shown(v)}</button>;
  };
  const label = (list: { value: string; label: string }[]) => (v: string) => list.find((o) => o.value === v)?.label ?? v;
  const save = (e: React.FormEvent) => { e.preventDefault(); if (p) send((view) => gst.correctPurchase(reg, on, view, row, { ...p, invoice_value: parseTyped(p.invoice_value) ?? "", lines: p.lines.map((l) => ({ ...l, ...Object.fromEntries(HEADS.map(([h]) => [h, parseTyped(l[h]) ?? "0"])) })) })); };
  return (
    <div className="overlay" onMouseDown={onClose}>
      <form className="modal stack purchase" style={{ gap: 14, width: "min(900px, 95vw)" }} role="dialog" aria-label="Correct the purchase" onSubmit={save} onMouseDown={(e) => e.stopPropagation()} onKeyDown={(e) => { e.stopPropagation(); if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); onClose(); } }}>
        <div className="row"><h2 className="grow">Purchase in the books {d && <span className="muted small">{d.period}</span>}</h2><button type="button" className="btn ghost" aria-label="Close" onClick={onClose}>✕</button></div>
        {q.error && <div className="alert err">{errorText(q.error)}</div>}
        {d && p && <>
          <div className="grid-3">
            <label className="field"><span>Invoice No.</span><input className="input" name="doc_no" autoFocus required maxLength={50} value={p.doc_no} onChange={(e) => set("doc_no", e.target.value)} />{theirs("doc_no")}</label>
            <label className="field"><span>Invoice Date</span><input className="input" type="date" name="doc_date" required value={p.doc_date} onChange={(e) => set("doc_date", e.target.value)} />{theirs("doc_date", dmy)}</label>
            <label className="field"><span>Document</span><select className="select" name="doc_kind" value={p.doc_kind} onChange={(e) => set("doc_kind", e.target.value)}>{!d.kinds.some((k) => k.value === p.doc_kind) && <option value={p.doc_kind}>{p.doc_kind}</option>}{d.kinds.map((k) => <option key={k.value} value={k.value}>{k.label}</option>)}</select>{theirs("doc_kind", label(d.kinds))}</label>
            <label className="field"><span>Supplier GSTIN</span><input className="input" name="counterparty_gstin" maxLength={15} style={{ textTransform: "uppercase" }} value={p.counterparty_gstin} onChange={(e) => set("counterparty_gstin", e.target.value.toUpperCase())} />{theirs("counterparty_gstin")}</label>
            <label className="field"><span>Supplier</span><input className="input" name="counterparty_name" maxLength={200} value={p.counterparty_name} onChange={(e) => set("counterparty_name", e.target.value)} /></label>
            <label className="field"><span>State of supply</span><select className="select" name="place_of_supply" value={p.place_of_supply} onChange={(e) => set("place_of_supply", e.target.value)}><option value="">(not known)</option>{d.states.map((x) => <option key={x.value} value={x.value}>{x.label}</option>)}</select>{theirs("place_of_supply", label(d.states))}</label>
            <label className="field"><span>Reverse Charge</span><select className="select" name="reverse_charge" value={p.reverse_charge ? "yes" : "no"} onChange={(e) => set("reverse_charge", e.target.value === "yes")}><option value="no">No</option><option value="yes">Yes</option></select>{theirs("reverse_charge")}</label>
            <label className="field"><span>Invoice value</span><input className="input num" name="invoice_value" inputMode="decimal" value={p.invoice_value} onChange={(e) => set("invoice_value", e.target.value)} />{theirs("invoice_value", inr)}</label>
          </div>
          <table className="purchase-lines"><thead><tr><th>Tax Rate (%)</th>{HEADS.map(([h, l]) => <th key={h} className="num">{l}</th>)}<th aria-label="Delete" /></tr></thead>
            <tbody>{p.lines.map((l, i) => <tr key={i}><td><select className="select" aria-label={`Tax Rate, line ${i + 1}`} value={l.gst_rate} onChange={(e) => setLine(i, "gst_rate", e.target.value)}><option value="">(not known)</option>{l.gst_rate && !d.rates.includes(l.gst_rate) && <option value={l.gst_rate}>{l.gst_rate}%</option>}{d.rates.map((x) => <option key={x} value={x}>{x}%</option>)}</select></td>
              {HEADS.map(([h, name]) => <td key={h}><input className="input num" name={`${h}${i}`} aria-label={`${name}, line ${i + 1}`} inputMode="decimal" value={l[h]} onChange={(e) => setLine(i, h, e.target.value)} /></td>)}
              <td>{p.lines.length > 1 && <button type="button" className="del" title="Delete this line" aria-label={`Delete line ${i + 1}`} onClick={() => setP({ ...p, lines: p.lines.filter((_, n) => n !== i) })}>✕</button>}</td></tr>)}</tbody>
            {d.twob && <tfoot><tr><td>GSTR-2B has</td>{HEADS.map(([h]) => <td key={h} className={`num${d.differs.includes(h) ? " broke" : ""}`}>{inr(String(d.twob![h])) || "0"}</td>)}<td /></tr></tfoot>}</table>
          <div><button type="button" className="btn sm" onClick={() => setP({ ...p, lines: [...p.lines, empty()] })}>Add a line for another rate</button></div>
          <div className="muted small">This corrects the purchases taken in here. Correct them in the client's books too, or the next import brings the old figures back.</div>
        </>}
        {tried && !busy && error && <div className="alert err" role="alert">{error}</div>}
        <div className="row"><button type="button" className="btn danger" disabled={busy || !p} onClick={() => { if (confirm("Delete this purchase from the books here? Its answer goes with it.")) send((view) => gst.dropPurchase(reg, on, view, row)); }}>Delete the purchase</button><span className="grow" /><button type="button" className="btn" onClick={onClose}>Cancel</button><button className="btn primary" disabled={busy || !p}>{busy ? "Saving…" : "Save and match again"}</button></div>
      </form>
    </div>
  );
}
