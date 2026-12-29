// What stands under the tables that are made from the others: the HSN-wise summary against the invoice tables, and the series
// of Documents issued that the invoice numbers suggest. Every figure and every suggestion comes from the server.
import { useState } from "react";
import { inr } from "../format";
import type { Against, HsnSummary, ListEntry, SeriesOf, Suggested } from "../gstApi";

/** One block of the HSN-wise summary against its tables. What is missing at a rate can be entered as one of the goods. */
export function HsnAgainst({ of, items, title, locked, busy, onAdd, onNew }: {
  of: Against; items: ListEntry[]; title: string; locked: boolean; busy: boolean; onAdd: (rate: string, item: string, quantity: string) => Promise<boolean>; onNew: (done: (e: ListEntry) => void) => void;
}) {
  const even = Number(of.difference) === 0 && !of.rest.length;
  if (even && !Number(of.tables) && !Number(of.summary)) return null;
  return (
    <div className="hsn-against stack" data-against={of.side} data-even={even}>
      <div className="row facts"><span className="fact">Taxable value in the tables <b>{inr(of.tables)}</b></span><span className="fact">in this summary <b>{inr(of.summary)}</b></span>
        <span className={`fact${even ? " done" : " on"}`}>{even ? "They are equal" : <>Difference <b>{inr(of.difference)}</b></>}</span></div>
      {of.rest.map((r) => <Rest key={r.gst_rate} r={r} items={items} title={title} locked={locked} busy={busy} onAdd={onAdd} onNew={onNew} />)}
    </div>
  );
}

function Rest({ r, items, title, locked, busy, onAdd, onNew }: { r: Against["rest"][number]; items: ListEntry[]; title: string; locked: boolean; busy: boolean; onAdd: (rate: string, item: string, quantity: string) => Promise<boolean>; onNew: (done: (e: ListEntry) => void) => void }) {
  const fits = items.filter((i) => r.items.includes(Number(i.value))), others = items.filter((i) => !fits.includes(i));
  const [item, setItem] = useState(fits.length === 1 ? String(fits[0].value) : "");
  const [quantity, setQuantity] = useState("");
  const rate = `${Number(r.gst_rate)}%`, missing = Number(r.value) > 0, one = items.find((i) => String(i.value) === item);
  const what = <span>At {rate}: Rs {inr(r.value, { abs: true })} {missing ? "is not in it yet" : "too much is in it"}.</span>;
  if (!missing || locked) return <div className="row small rest">{what}</div>;
  return (
    <form className="row small rest" data-rest={Number(r.gst_rate)} onSubmit={(e) => { e.preventDefault(); if (item) onAdd(r.gst_rate, item, quantity); }}>
      {what}
      <select className="input" aria-label={`${title}, ${rate}: what was sold`} value={item} disabled={busy} onChange={(e) => (e.target.value === "+" ? onNew((x) => setItem(String(x.value))) : setItem(e.target.value))}>
        <option value="">What was sold?</option>
        {fits.length > 0 && <optgroup label={`With ${rate} in the list`}>{fits.map((i) => <option key={i.value} value={i.value}>{i.label} (HSN {i.hsn})</option>)}</optgroup>}
        {others.length > 0 && <optgroup label="With another rate">{others.map((i) => <option key={i.value} value={i.value}>{i.label} (HSN {i.hsn}, {i.rate}%)</option>)}</optgroup>}
        <option value="+">+ Add goods or a service to the list…</option>
      </select>
      {!one?.is_service && <input className="input num" style={{ width: 110 }} inputMode="decimal" aria-label={`${title}, ${rate}: quantity`} placeholder={one?.unit ? `Quantity, ${one.unit}` : "Quantity"} value={quantity} disabled={busy} onChange={(e) => setQuantity(e.target.value)} />}
      <button className="btn sm" disabled={busy || !item}>Add it here</button>
    </form>
  );
}

/** What is said about the summary as a whole. */
/** What stands beside the information icon of the summary of a month. */
export const hsnSays = (of: HsnSummary): string[] => (of.portal_text ? [`${of.digits > 0 ? `At least ${of.digits} digits of the HSN code. ` : ""}${of.digits_why}`, "Grey lines are added up from the invoices and are changed there.", of.portal_text] : []);

export function HsnNotes({ of }: { of: HsnSummary }) {
  if (!of.portal_text) { // the annual return: no invoices of its own
    const rest = Number(of.difference);
    return (
      <section className="stack hsn-summary">
        {rest !== 0 && <div className="alert warn">Rs {inr(of.difference, { abs: true })} of the turnover in table 5N is {rest > 0 ? "not in this summary yet" : "too much in this summary"}.</div>}
        <div className={of.short.length ? "alert warn" : "muted small"}>{of.short.length ? `HSN ${of.short.join(", ")}: shorter than ${of.digits} digits. ` : ""}{of.digits_why}</div>
      </section>
    );
  }
  return (
    <section className="stack hsn-summary">
      {of.without > 0 && <div className="alert warn">{of.without} line{of.without === 1 ? "" : "s"} of invoices {of.without === 1 ? "has" : "have"} no goods or service from the list, so {of.without === 1 ? "it is" : "they are"} not in the summary by {of.without === 1 ? "itself" : "themselves"}. Choose them in the invoices, or enter what is missing under the block.</div>}
    </section>
  );
}

/** Documents issued: series found in the numbers of the return, entered with one click, and what does not fit. */
export function SeriesHint({ of, busy, onUse }: { of: SeriesOf; busy: boolean; onUse: (s: Suggested) => void }) {
  return (
    <section className="stack series-hint" data-series>
      {of.suggested.length > 0 && <div className="alert info stack" role="status">
        <b>From the numbers in this return</b>
        {of.suggested.map((s) => <div key={`${s.nature}${s.from_no}`} className="row"><span className="grow">{s.label}: <b>{s.from_no}</b>{s.to_no !== s.from_no && <> to <b>{s.to_no}</b></>}, {s.total} number{s.total === 1 ? "" : "s"}. <span className="muted">{s.text}</span></span>
          <button className="btn sm primary" disabled={busy} aria-label={`Use the series from ${s.from_no}`} onClick={() => onUse(s)}>Use it</button></div>)}
        <span className="muted small">Enter the cancelled ones in the row afterwards.</span>
      </div>}
      {of.remarks.map((r) => <div key={r.text} className={r.level === "warning" ? "alert warn" : "muted small"} role={r.level === "warning" ? "status" : undefined}>{r.text}</div>)}
    </section>
  );
}
