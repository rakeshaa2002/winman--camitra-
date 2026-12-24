// The columns of a register: what each one is and at which rate. Tally names them after the client's own ledgers, so only the
// preparer knows. It is said once and kept for the client; what is only guessed from a name has to be agreed to.
import { useState } from "react";
import { dmyTime } from "../format";
import type { GstImport, MapChange, MapEntry } from "../gstApi";

export default function GstMapping({ imp, busy, onAssign }: { imp: GstImport; busy: boolean; onAssign: (data: { changes?: MapChange[]; sheet?: string; row?: number; go?: boolean }) => void }) {
  const m = imp.columns!;
  const [onlyOpen, setOnlyOpen] = useState(false);
  const [asking, setAsking] = useState(!m.found || m.no_gstin);
  const open = new Set(m.undecided);
  const guesses = m.entries.filter((e) => e.how === "suggested" && e.to && e.rate);
  const shown = onlyOpen ? m.entries.filter((e) => open.has(e.column)) : m.entries;
  return (
    <div className="stack mapping" style={{ gap: 14 }}>
      {m.no_gstin && <div className="alert err" role="alert">{imp.error}</div>}
      <section className="card stack">
        <div className="row"><h3>Row of the headings</h3>
          <span>{m.sheets.length > 1 && <>Sheet <b>{m.sheet}</b>, </>}row <b>{m.row}</b></span>
          <span className={`badge${m.by_hand ? " teal" : m.found ? " ok" : " warn"}`}>{m.by_hand ? "Set by you" : m.found ? "Found by itself" : "Not sure"}</span><span className="grow" />
          <button className="btn sm" aria-expanded={asking} onClick={() => setAsking(!asking)}>{asking ? "Hide the first rows" : "Look, or correct it"}</button></div>
        {asking && <>
          {m.sheets.length > 1 && <label className="row">Sheet <select className="select" name="sheet" value={m.sheet} disabled={busy} onChange={(e) => onAssign({ sheet: e.target.value })}>{m.sheets.map((s) => <option key={s}>{s}</option>)}</select></label>}
          <div className="grid-scroll preview-scroll"><table className="preview"><tbody>{m.preview.map((p) => (
            <tr key={p.number} className={p.number === m.row ? "on" : ""}><td><label className="row"><input type="radio" name="heading_row" checked={p.number === m.row} disabled={busy} onChange={() => onAssign({ row: p.number })} />{p.number}</label></td>{p.cells.map((c, i) => <td key={i} title={c}>{c}</td>)}</tr>
          ))}</tbody></table></div>
          <div className="muted small">Choose the row with the names of the columns. The invoices begin below it.</div>
        </>}
      </section>
      {m.entries.length > 0 && (
        <section className="card stack">
          <div className="row"><h3>What each column is</h3>
            {m.saved ? <span className="muted small">Kept for {imp.client_name}: version {m.saved.version}{m.saved.by && `, by ${m.saved.by}`}, {dmyTime(m.saved.at)}. {open.size > 0 ? "This file has columns it does not know. Deciding them makes the next version." : "Every column of this file is known."}</span>
              : <span className="muted small">The first register of this client. What you decide here is kept for the next ones.</span>}
            <span className="grow" />
            <label className="row small"><input type="checkbox" checked={onlyOpen} onChange={(e) => setOnlyOpen(e.target.checked)} />Only the open ones</label></div>
          <table className="list map-table">
            <thead><tr><th>Column in source file</th><th>For example</th><th>Destination field</th><th>Tax Rate (%)</th><th /></tr></thead>
            <tbody>{shown.map((e) => <Entry key={e.column} e={e} open={open.has(e.column)} to={m.to} rates={m.rates} busy={busy} onSet={(c) => onAssign({ changes: [{ column: e.column, ...c }] })} />)}
              {!shown.length && <tr><td colSpan={5} className="muted">Every column is decided.</td></tr>}</tbody>
          </table>
          <ul className="statement-notes">
            <li>Several ledgers can be Taxable value. The rate is what tells them apart.</li>
            <li>Exempted, nil-rated and non-GST sales: Taxable value at the rate NA, not 0. A rate of 0 would file them as taxable.</li>
            <li>A column without a meaning for GST is set to NA. Nothing is left out without being decided.</li>
          </ul>
        </section>
      )}
      <div className="row foot-bar">
        <div className="grow muted">{m.no_gstin ? "" : m.missing.length ? <span className="late">No column is {m.missing.join(" or ")} yet.</span> : open.size ? `${open.size} column${open.size === 1 ? "" : "s"} to decide.` : "Every column is decided."}</div>
        {guesses.length > 0 && <button className="btn" disabled={busy} onClick={() => onAssign({ changes: guesses.map((e) => ({ column: e.column, agree: true })) })}>Agree to {guesses.length === 1 ? "the suggestion" : `all ${guesses.length} suggestions`}</button>}
        <button className="btn primary" disabled={busy || m.no_gstin || open.size > 0 || m.missing.length > 0} onClick={() => onAssign({ go: true })}>{busy ? "Reading…" : "Continue to the invoices"}</button>
      </div>
    </div>
  );
}

const HOW: Record<string, [string, string]> = { saved: ["ok", "As last time"], structure: ["", "Always so"], chosen: ["teal", "Decided"], suggested: ["warn", "Suggested"], "": ["err", "Open"] };

function Entry({ e, open, to, rates, busy, onSet }: { e: MapEntry; open: boolean; to: { value: string; label: string }[]; rates: string[]; busy: boolean; onSet: (c: { to?: string; rate?: string; agree?: boolean }) => void }) {
  const [tone, said] = HOW[e.how] ?? HOW[""];
  return (
    <tr className={open ? "undecided" : ""} data-column={e.column}>
      <td><b>{e.column}</b></td><td className="muted">{e.sample}</td>
      <td><select className="select" aria-label={`Destination of ${e.column}`} value={e.to} disabled={busy} onChange={(x) => onSet({ to: x.target.value })}>{!e.to && <option value="">Choose…</option>}{to.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select></td>
      <td>{e.needs_rate ? <select className="select" aria-label={`Tax rate of ${e.column}`} value={e.rate} disabled={busy} onChange={(x) => onSet({ rate: x.target.value })}>{!e.rate && <option value="">Choose…</option>}{!rates.includes(e.rate) && e.rate && <option value={e.rate}>{e.rate}</option>}{rates.map((r) => <option key={r} value={r}>{r}</option>)}</select> : <span className="muted">{e.to ? "NA" : ""}</span>}</td>
      <td className="nowrap"><span className={`badge ${tone}`}>{e.to && !e.rate ? "Rate?" : said}</span>{e.how === "suggested" && e.to && e.rate && <button className="btn sm" style={{ marginLeft: 8 }} disabled={busy} onClick={() => onSet({ agree: true })}>Agree</button>}</td>
    </tr>
  );
}
