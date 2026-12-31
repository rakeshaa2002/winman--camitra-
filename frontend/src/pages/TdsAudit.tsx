// The TDS part of the tax audit report: the clients of a year, and the report of one.
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams, useSearchParams } from "react-router-dom";
import PageHead, { EmptyRow } from "../components/PageHead";
import { Demo } from "../components/TdsBits";
import TdsNav from "../components/TdsNav";
import { dmy, dmyTime, errorText, inr } from "../format";
import { firm } from "../tdsFirmApi";
import type { Audit, AuditChange, AuditLine } from "../tdsFirmApi";

const STATE = { "": <span className="muted">Not begun</span>, draft: <span className="badge">Draft</span>, confirmed: <span className="badge ok">Confirmed</span> };

export default function TdsAudits() {
  const [at, setAt] = useSearchParams(), fy = at.get("fy") ?? "", [text, setText] = useState("");
  const q = useQuery({ queryKey: ["tds-audits", fy], queryFn: () => firm.audits(fy), staleTime: 0 }), d = q.data;
  const rows = d?.rows.filter((r) => r.name.toLowerCase().includes(text.trim().toLowerCase())) ?? [];
  return (
    <div className="stack">
      <PageHead title="Tax audit: the TDS part" said="Made from the filed returns. The figures of the books are typed, and a reviewer confirms." way={<Link to="/tds/firm">TDS and TCS</Link>}>
        <input className="input search" aria-label="Search" placeholder="Search client" value={text} onChange={(e) => setText(e.target.value)} />
        {d && <select className="select" aria-label="Year" value={d.fy} onChange={(e) => setAt({ fy: e.target.value }, { replace: true })}>{d.years.map((y) => <option key={y.fy} value={y.fy}>{y.label}</option>)}</select>}
      </PageHead>
      <TdsNav />
      {q.error && <div className="alert err">{errorText(q.error)}</div>}
      {d && <div className="table-wrap"><table className="list"><thead><tr><th>Client</th><th>TANs</th><th>Report of {d.fy}</th></tr></thead>
        <tbody>{rows.map((r) => <tr key={r.id}><td className="lead"><Link to={`/tds/audit/${r.id}/${d.fy}`}>{r.name}</Link></td><td>{r.tans.map((t) => t.tan).join("; ")}</td><td>{STATE[r.state]}{r.by && <span className="muted small"> by {r.by}</span>}</td></tr>)}
          {!rows.length && <EmptyRow span={3} title={d.rows.length ? "Nothing found" : "No client has a TAN yet"} />}</tbody></table></div>}
    </div>
  );
}

const amount = (v: string | null) => (v && Number(v) ? inr(v) : v === null ? "" : "0");

/** An amount of the books. It is saved when the box is left. */
function Typed({ value, label, locked, onSave }: { value: string | null; label: string; locked: boolean; onSave: (v: string) => void }) {
  if (locked) return <>{amount(value)}</>;
  const shown = value === null ? "" : inr(value);
  return <input className="input num" key={value ?? "none"} aria-label={label} inputMode="decimal" defaultValue={shown} placeholder="From the books" onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} onBlur={(e) => { if (e.target.value.trim() !== shown) onSave(e.target.value.trim()); }} />;
}

export function TdsAuditPage() {
  const { client, fy = "" } = useParams(), id = Number(client), qc = useQueryClient(), key = ["tds-audit", id, fy];
  const [error, setError] = useState(""), [busy, setBusy] = useState(false), [adding, setAdding] = useState("");
  const q = useQuery({ queryKey: key, queryFn: () => firm.audit(id, fy), staleTime: 0 }), d = q.data;
  const act = async (what: () => Promise<Audit>) => { setBusy(true); setError(""); try { qc.setQueryData(key, await what()); return true; } catch (x) { setError(errorText(x)); await qc.invalidateQueries({ queryKey: key }); return false; } finally { setBusy(false); } };
  const change = (data: AuditChange) => act(() => firm.changeAudit(id, fy, data));
  if (!d) return q.error ? <div className="alert err">{errorText(q.error)}</div> : <div className="muted">Loading…</div>;
  const locked = !!d.confirmed || !d.can.PREPARE, of = (l: AuditLine) => ({ tan: l.tan_id, purpose: l.purpose, code: l.code });
  const heading = (k: string, title: string) => <div className="row wrap audit-head"><h2>{d.clauses[k] && <span className="muted">Clause {d.clauses[k]} </span>}{title}</h2>{d.clause_open.includes(k) && !locked && <label className="field inline"><span>Clause number</span><input className="input" aria-label={`Clause number: ${title}`} key={d.clauses[k]} maxLength={20} defaultValue={d.clauses[k]} onBlur={(e) => { if (e.target.value.trim() !== d.clauses[k]) change({ clauses: { [k]: e.target.value.trim() } }); }} /></label>}</div>;
  const sum = (k: "total" | "liable" | "taxed" | "tax" | "low_taxed" | "low_tax" | "not_deposited") => inr(String(d.lines.reduce((s, l) => s + Number(l[k] ?? 0), 0)));
  const suggest = () => change({ lines: d.lines.filter((l) => l.total === null || l.liable === null).map((l) => ({ ...of(l), ...(l.total === null ? { total: l.at_least.total } : {}), ...(l.liable === null ? { liable: l.at_least.liable } : {}) })) });
  const file = (as: "xlsx" | "pdf" | "docx") => { setError(""); firm.auditFile(id, fy, as).catch((x) => setError(errorText(x))); };
  return (
    <div className="stack audit">
      <PageHead title={<>{d.client} {d.demo && <Demo />}</>} said={`TDS part of the tax audit report, Form ${d.form}. ${d.year}.`} way={<><Link to="/tds/firm">TDS and TCS</Link> / <Link to={`/tds/audit?fy=${fy}`}>Tax audit</Link></>}>
        <button className="btn" onClick={() => file("xlsx")}>Excel</button><button className="btn" onClick={() => file("pdf")}>PDF</button><button className="btn" onClick={() => file("docx")}>Word</button>
        {d.can.REVIEW && (d.confirmed ? <button className="btn" disabled={busy} onClick={() => act(() => firm.auditStep(id, fy, "open"))}>Open again</button> : <button className="btn primary" disabled={busy} onClick={() => act(() => firm.auditStep(id, fy, "confirm"))}>Confirm</button>)}
      </PageHead>
      {error && <div className="alert err" role="alert">{error}</div>}
      {d.confirmed ? <div className={`alert ${d.changed ? "warn" : "ok"}`} role="status">Confirmed by {d.confirmed.by} on {dmyTime(d.confirmed.at)}. {d.changed ? "The returns say something else since then. Open it again to take over the new figures." : "These figures stay as they are."}</div>
        : d.clause_open.some((k) => !d.clauses[k]) && <div className="alert warn">CA to confirm: the clause numbers of Form {d.form} are not loaded. Type them from the official form.</div>}
      <section className="card stack">{heading("audit_deducted", "Tax deducted or collected")}
        <div className="row wrap"><p className="muted small grow">Total payments and the amount liable come from the books. The rest is from the filed returns; tax under a certificate for a lower rate stands under the lower rate.</p>{!locked && d.missing > 0 && d.lines.length > 0 && <button className="btn sm" disabled={busy} onClick={suggest} title="Fills only the empty boxes. Compare them with the books afterwards">Fill empty boxes from the returns</button>}</div>
        <div className="grid-scroll"><table className="list audit-table"><thead><tr><th>{d.code}</th><th>Nature of payment</th><th className="num">Total payments</th><th className="num">Liable to tax</th><th className="num">Taxed, normal rate</th><th className="num">Tax</th><th className="num">Taxed, lower rate</th><th className="num">Tax</th><th className="num">Not deposited</th></tr></thead>
          <tbody>{d.lines.map((l) => <tr key={`${l.tan_id}${l.purpose}${l.code}`} data-nature={l.code || "SALARY"}><td className="nowrap"><b>{l.label}</b><div className="muted small">Form {l.form}{d.tans.length > 1 && <><br />{l.tan}</>}</div></td><td>{l.name}{l.only_books && !locked && <div><button className="link-btn small" onClick={() => change({ lines: [{ ...of(l), remove: true }] })}>Remove</button></div>}</td>
            <td className="num"><Typed value={l.total} locked={locked} label={`Total payments, ${l.label}`} onSave={(v) => change({ lines: [{ ...of(l), total: v }] })} />{!locked && !l.only_books && <div className="muted small">Returns: {amount(l.at_least.total)}</div>}</td>
            <td className="num"><Typed value={l.liable} locked={locked} label={`Liable, ${l.label}`} onSave={(v) => change({ lines: [{ ...of(l), liable: v }] })} />{!locked && !l.only_books && <div className="muted small">Returns: {amount(l.at_least.liable)}</div>}</td>
            <td className="num">{amount(l.taxed)}</td><td className="num">{amount(l.tax)}</td><td className="num">{amount(l.low_taxed)}</td><td className="num">{amount(l.low_tax)}</td><td className={`num${Number(l.not_deposited) ? " minus" : ""}`}>{amount(l.not_deposited)}</td></tr>)}
            {!d.lines.length && <EmptyRow span={9} title="No TDS or TCS in this year" />}</tbody>
          {d.lines.length > 1 && <tfoot><tr><td colSpan={2}>Total</td>{(["total", "liable", "taxed", "tax", "low_taxed", "low_tax", "not_deposited"] as const).map((k) => <td key={k} className="num">{sum(k)}</td>)}</tr></tfoot>}</table></div>
        {!locked && <form className="row wrap ends" onSubmit={async (e) => { e.preventDefault(); const g = new FormData(e.currentTarget), [purpose, code] = adding.split("|"); if (code && await change({ lines: [{ tan: Number(g.get("tan")), purpose, code }] })) setAdding(""); }}>
          {d.tans.length > 1 ? <label className="field"><span>TAN</span><select className="select" name="tan">{d.tans.map((t) => <option key={t.id} value={t.id}>{t.tan}</option>)}</select></label> : <input type="hidden" name="tan" value={d.tans[0]?.id ?? ""} />}
          <label className="field grow"><span>A payment that is in the books and in no return</span><select className="select" aria-label="Add a nature of payment" value={adding} onChange={(e) => setAdding(e.target.value)}><option value="" />{d.natures.map((n) => <option key={n.value} value={n.value}>{n.label}</option>)}</select></label><button className="btn" disabled={!adding || busy}>Add</button></form>}
      </section>
      {d.differs.length > 0 && <section className="card stack"><h2>Differences between the books, CA Mitra and the filed returns</h2><div className="grid-scroll"><table className="list"><thead><tr><th>Where</th><th>What</th><th className="num">First</th><th className="num">Second</th><th className="num">Difference</th></tr></thead>
        <tbody>{d.differs.map((x, i) => <tr key={i}><td>{x.where}</td><td>{x.what}</td><td className="num">{inr(x.a)}</td><td className="num">{inr(x.b)}</td><td className="num">{inr(String(Number(x.a) - Number(x.b)))}</td></tr>)}</tbody></table></div></section>}
      <section className="card stack">{heading("audit_returns", "Statements")}<div className="grid-scroll"><table className="list"><thead><tr><th>Form</th><th>Quarter</th><th>Last day</th><th>Filed on</th><th>Complete</th></tr></thead>
        <tbody>{d.statements.map((s, i) => <tr key={i}><td>{s.link ? <Link to={`/tds/returns/${s.link}`}>Form {s.form}</Link> : `Form ${s.form}`}{d.tans.length > 1 && <span className="muted small"> {s.tan}</span>}</td><td>Q{s.quarter}</td><td>{s.due && dmy(s.due)}</td><td className={s.due && s.filed_on && s.filed_on > s.due ? "minus" : ""}>{s.filed_on && dmy(s.filed_on)}</td><td>{s.complete ? "Yes" : <span className="minus">No. {s.why}</span>}</td></tr>)}{!d.statements.length && <EmptyRow span={5} title="No statement in this year" />}</tbody></table></div></section>
      <section className="card stack">{heading("audit_interest", "Interest")}<div className="grid-scroll"><table className="list"><thead><tr><th>Form</th><th>Quarter</th><th className="num">Payable</th><th className="num">Paid</th><th>Paid on</th></tr></thead>
        <tbody>{d.interest.map((s, i) => <tr key={i}><td>Form {s.form}{d.tans.length > 1 && <span className="muted small"> {s.tan}</span>}</td><td>Q{s.quarter}</td><td className="num">{inr(s.payable)}</td><td className="num">{inr(s.paid)}</td><td>{s.dates.map(dmy).join(", ")}</td></tr>)}{!d.interest.length && <EmptyRow span={5} title="No interest" />}</tbody></table></div></section>
      <section className="card stack">{heading("audit_not_deducted", "Payments without tax, or with tax not deposited")}<p className="muted small">A list of payments to look at. Whether and how much is disallowed is decided by the auditor.</p><div className="grid-scroll"><table className="list"><thead><tr><th>Name</th><th>{d.code}</th><th>Form</th><th>Paid or credited</th><th className="num">Amount</th><th className="num">Tax</th><th>Why</th></tr></thead>
        <tbody>{d.without.map((s, i) => <tr key={i}><td><Link to={`/tds/returns/${s.link}`}>{s.name}</Link></td><td>{s.code}</td><td>{s.form}, Q{s.quarter}</td><td>{dmy(s.paid_on)}</td><td className="num">{inr(s.amount)}</td><td className="num">{inr(s.tax)}</td><td>{s.why}</td></tr>)}{!d.without.length && <EmptyRow span={7} title="Nothing to look at" />}</tbody></table></div></section>
      <section className="card stack"><h2>Note</h2>{locked ? <p>{d.note || <span className="muted">None.</span>}</p> : <textarea className="input" aria-label="Note" rows={3} maxLength={1000} key={d.note} defaultValue={d.note} onBlur={(e) => { if (e.target.value.trim() !== d.note) change({ note: e.target.value }); }} />}</section>
    </div>
  );
}
