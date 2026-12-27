// What was filed in earlier periods and can be amended in this return. Choosing one makes the amendment with EVERY rate of
// the original in it: an amendment restates the whole document, and what is left out is withdrawn for good. One that was
// amended already says so and cannot be chosen: the portal takes one amendment of a document, ever.
// A document that was filed in the wrong table is moved in one go: out of the one, into the other, so neither half is forgotten.
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { dmy, errorText, inr } from "../format";
import { gst } from "../gstApi";
import type { Original, Originals } from "../gstApi";

export default function GstAmend({ ret, table, schedule, title, onDone, onClose }: { ret: number; table: string; schedule: string; title: string; onDone: (said: string[]) => void; onClose: () => void }) {
  const [q, setQ] = useState("");
  const [asked, setAsked] = useState("");
  const found = useQuery({ queryKey: ["gst-originals", ret, table, schedule, asked], queryFn: () => gst.originals(ret, table, asked, schedule), gcTime: 0, staleTime: 0 });
  const d = found.data;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [moving, setMoving] = useState<Original | null>(null);
  const run = async (call: () => Promise<string[]>) => { setBusy(true); setError(""); try { onDone(await call()); } catch (e) { setError(errorText(e)); setBusy(false); } };
  const amend = (o: Original) => run(async () => { const r = await gst.amend(ret, table, o.original); return [`Amendment of ${o.name.split(" / ")[0]} made${rated ? `, with ${r.rates} rate${r.rates === 1 ? "" : "s"}` : ""}: change what was wrong. ${rated ? "Every rate" : "The whole amount"} is filed again.`, ...r.warnings]; });
  const b2c = ["B2C", "ADV", "ECO"].includes(table); // a total, found by its period and a state or an operator
  const whose = table === "ECO" ? "operator" : "state", rated = table !== "ECO";
  return (
    <div className="overlay" onMouseDown={onClose}>
      <div className="modal stack amend" style={{ gap: 12, width: "min(900px, 96vw)" }} role="dialog" aria-label={`Amend: ${title}`} onMouseDown={(e) => e.stopPropagation()} onKeyDown={(e) => { e.stopPropagation(); if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); onClose(); } }}>
        <h2>Amend what was filed <span className="muted small">{title}</span></h2>
        <div className="alert info">An amendment restates the whole {b2c ? `${whose} and period` : "document"}: {rated ? "every rate" : "the whole amount"} comes in and all of it is filed again. What is left out is treated as withdrawn, and it can be amended only once.</div>
        <form className="row" onSubmit={(e) => { e.preventDefault(); setAsked(q.trim()); }}><input className="input grow" autoFocus name="q" placeholder={b2c ? (rated ? "State or period" : "Operator or period") : "Number, customer or GSTIN"} aria-label="Search" value={q} onChange={(e) => setQ(e.target.value)} /><button className="btn sm">Search</button></form>
        {found.error && <div className="alert err">{errorText(found.error)}</div>}
        {d && (d.rows.length ? (
          <div className="kept-scroll">
            <table className="list originals">
              <thead><tr><th>{!b2c ? "Document" : rated ? "State of supply" : "Operator"}</th><th>Filed in</th><th>{b2c ? "" : "Date"}</th><th className="num">Taxable value</th><th>Rates</th><th /></tr></thead>
              <tbody>{d.rows.map((o, i) => <Line key={o.id ?? i} o={o} d={d} b2c={b2c} busy={busy} open={moving === o} onAmend={() => amend(o)} onMove={() => setMoving(moving === o ? null : o)}
                                                onMoved={(data) => run(async () => { const r = await gst.correct(ret, data); return [`${r.out.name.split(" / ")[0]} is taken out of this table and entered in the other: two rows, to be filed together.`, ...r.warnings]; })} />)}</tbody>
            </table>
          </div>
        ) : <div className="muted">{asked ? "Nothing found." : "No filed return with rows of this table is kept here. Enter the amendment in the table itself: the whole document, every rate, with the original number and date."}</div>)}
        {d?.more && <div className="muted small">More than these: search to find the others.</div>}
        {error && <div className="alert err" role="alert">{error}</div>}
        <div className="row"><span className="grow" /><button className="btn" onClick={onClose}>Close</button></div>
      </div>
    </div>
  );
}

function Line({ o, d, b2c, busy, open, onAmend, onMove, onMoved }: { o: Original; d: Originals; b2c: boolean; busy: boolean; open: boolean; onAmend: () => void; onMove: () => void; onMoved: (data: Record<string, unknown>) => void }) {
  const [to, setTo] = useState(d.to[0]?.value ?? "");
  const dest = d.to.find((t) => t.value === to);
  const send = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const f = new FormData(e.currentTarget), get = (k: string) => String(f.get(k) ?? "").trim();
    const document: Record<string, unknown> = { ...(get("counterparty_gstin") ? { counterparty_gstin: get("counterparty_gstin").toUpperCase() } : {}) };
    if (b2c) Object.assign(document, { doc_no: get("doc_no"), doc_date: get("doc_date"), counterparty_name: get("counterparty_name"), place_of_supply: o.original.original_state, lines: [{ gst_rate: get("gst_rate"), taxable_value: get("taxable_value").replace(/,/g, "") }] });
    onMoved(b2c ? { from_table: d.table, to_table: to, ...o.original, document } : { from_table: d.table, to_table: to, row: o.id, document });
  };
  return <>
    <tr data-original={o.name} className={o.can ? "" : "cannot"}>
      <td><b>{b2c ? o.name : o.name.split(" / ")[0]}</b>{o.party && <div className="muted small">{o.party}</div>}</td><td>{o.in}</td><td>{b2c ? "" : dmy(o.date)}</td><td className="num">{inr(o.value)}</td><td>{o.rates.join(", ")}</td>
      <td className="row" style={{ justifyContent: "flex-end" }}>{o.can ? <button className="btn sm primary" disabled={busy} onClick={onAmend}>Amend</button> : null}{o.can && d.to.length > 0 && <button className="btn sm" aria-expanded={open} onClick={onMove}>Filed in the wrong table…</button>}</td>
    </tr>
    {!o.can && <tr className="why"><td colSpan={6} className="muted small" role="note">{o.why}</td></tr>}
    {o.can && o.why && <tr className="why"><td colSpan={6} className="muted small">{o.why}</td></tr>}
    {open && <tr className="move"><td colSpan={6}>
      <form className="stack" style={{ gap: 8 }} onSubmit={send}>
        <div className="grid-4">
          <label className="field"><span>It belongs in</span><select className="select" name="to" value={to} onChange={(e) => setTo(e.target.value)}>{d.to.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}</select></label>
          {dest?.needs_gstin && <label className="field"><span>GSTIN of the customer</span><input className="input" name="counterparty_gstin" required maxLength={15} style={{ textTransform: "uppercase" }} /></label>}
          {b2c && <>
            <label className="field"><span>Invoice No.</span><input className="input" name="doc_no" required maxLength={16} style={{ textTransform: "uppercase" }} /></label>
            <label className="field"><span>Invoice Date</span><input className="input" type="date" name="doc_date" required /></label>
            <label className="field"><span>Customer</span><input className="input" name="counterparty_name" /></label>
            <label className="field"><span>Tax Rate (%)</span><select className="select" name="gst_rate" required defaultValue={o.rates[0]?.replace("%", "")}>{o.rates.map((r) => <option key={r} value={r.replace("%", "")}>{r}</option>)}</select></label>
            <label className="field"><span>Taxable value</span><input className="input num" name="taxable_value" required inputMode="decimal" /></label>
          </>}
        </div>
        <div className="row"><button className="btn sm primary" disabled={busy || !to}>Move it: one amendment here, one entry there</button><span className="muted small">Both are made together, and the return is not filed with one of them missing.</span></div>
      </form>
    </td></tr>}
  </>;
}
