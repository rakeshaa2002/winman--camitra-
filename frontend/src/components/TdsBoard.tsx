// The TDS work of the firm: one line for each TAN, with what is due next and what is wrong.
import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { dmy, errorText, inr } from "../format";
import { firm } from "../tdsFirmApi";
import type { BoardFilter, BoardRow, NextDue, QuarterForm } from "../tdsFirmApi";
import { EmptyRow } from "./PageHead";
import { Demo } from "./TdsBits";
import TdsReminders from "./TdsReminders";

const KEYS = ["fy", "search", "who", "show", "from"] as const;
const TONE: Record<string, string> = { DRAFT: "", NOT_BEGUN: "", REVIEW: "warn", READY: "indigo", FILED: "teal", ACCEPTED: "ok", PROCESSED: "ok", REJECTED: "err", DEFAULTS: "err", CORRECTED: "" };
const SHORT: Record<string, string> = { DEFAULTS: "Defaults", PROCESSED: "Processed" };

const Day = ({ of }: { of: NextDue }) => <div className={`small ${of.late ? "minus" : "muted"}`}>{of.day ? `${of.late ? "Was due" : "By"} ${dmy(of.day)}` : "No last day"}</div>;
const Cell = ({ f, tan, fy }: { f: QuarterForm; tan: number; fy: string }) => (
  <Link to={f.id ? `/tds/returns/${f.id}` : `/tds/${tan}?fy=${fy}`} className={`quarter-form${f.late ? " late" : ""}`} data-status={f.status} title={`Form ${f.form}: ${f.label}${f.due ? `. Last day ${dmy(f.due)}` : ""}${f.late ? ". Late" : ""}`}>
    <b>{f.form}</b><span className={`badge ${f.late ? "err" : TONE[f.status] ?? ""}`}>{SHORT[f.status] ?? f.label}</span></Link>
);

export default function TdsBoard() {
  const [at, setAt] = useSearchParams(), f = Object.fromEntries(KEYS.map((k) => [k, at.get(k) ?? ""])) as BoardFilter;
  const [text, setText] = useState(f.search), [error, setError] = useState("");
  const q = useQuery({ queryKey: ["tds-board", f], queryFn: () => firm.board(f), placeholderData: keepPreviousData, staleTime: 0 }), d = q.data;
  const set = (k: string, v: string) => { const p = new URLSearchParams(at); if (v) p.set(k, v); else p.delete(k); if (k !== "from") p.delete("from"); setAt(p, { replace: true }); };
  const file = (as: "xlsx" | "pdf") => { setError(""); firm.boardFile(f, as).catch((x) => setError(errorText(x))); };
  const tiles: [string, string, string | number, boolean][] = d ? [["late", "TANs with something late", d.sum.late, d.sum.late > 0], ["deposit", "Tax to deposit", inr(d.sum.deposit), false], ["return", "Returns to file", d.sum.statement, false], ["challans", "Challans not matched", d.sum.challans, false],
    ["pans", "PANs to correct", d.sum.pans, d.sum.pans > 0], ["defaults", "Defaults", inr(d.sum.defaults), Number(d.sum.defaults) > 0], ["certificates", "Certificates to give", d.sum.certificates, false]] : [];
  const row = (r: BoardRow) => (
    <tr key={r.id} data-tan={r.id}>
      <td className="lead"><Link to={`/tds/${r.id}`}>{r.client_name}</Link> {r.demo && <Demo />}<div className="muted small">{[r.branch, r.tan].filter(Boolean).join(", ")}</div></td>
      <td className="small">{r.in_charge_name || <span className="muted">Nobody</span>}</td>
      <td className="num" data-col="deposit">{r.deposit && <><Link to={r.deposit.link}>{inr(r.deposit.amount)}</Link><Day of={r.deposit} /></>}</td>
      <td data-col="statement">{r.statement && <><Link to={r.statement.link}>Form {r.statement.form}, {r.statement.period}</Link><Day of={r.statement} />{r.statement.number > 1 && <div className="muted small">and {r.statement.number - 1} more</div>}</>}</td>
      {r.quarters.map((forms, i) => <td key={i} className="quarter" data-quarter={i + 1}>{forms.map((x) => <Cell key={x.purpose} f={x} tan={r.id} fy={d!.fy} />)}</td>)}
      <td className="small" data-col="wrong">{r.challans.wrong > 0 && <div className="minus">{r.challans.wrong} {r.challans.wrong === 1 ? "challan" : "challans"} not matched</div>}{r.challans.unchecked > 0 && <div>{r.challans.unchecked} {r.challans.unchecked === 1 ? "challan" : "challans"} not checked</div>}
        {r.pans > 0 && <div className="minus">{r.pans} {r.pans === 1 ? "PAN" : "PANs"} to correct</div>}{r.defaults.count > 0 ? <div className="minus">Defaults {inr(r.defaults.amount)}</div> : r.defaults.returns > 0 && <div className="minus">Defaults, amount not read</div>}</td>
      <td className="num" data-col="certificates">{r.certificates && <><Link to={r.certificates.link}>{r.certificates.count}</Link><Day of={r.certificates} /></>}</td></tr>
  );
  const filtered = !!(f.search || f.who || f.show), last = d ? d.from + d.rows.length : 0;
  return (
    <>
      <TdsReminders />
      {(error || q.error) && <div className="alert err" role="alert">{error || errorText(q.error)}</div>}
      {!d && !q.error && <div className="muted">Loading…</div>}
      {d && <>
        <div className="tiles" role="group" aria-label="Show only">{tiles.map(([key, label, value, bad]) => <button key={key} type="button" className={`tile${f.show === key ? " on" : ""}`} aria-pressed={f.show === key} data-tile={key} onClick={() => set("show", f.show === key ? "" : key)}><b className={bad ? "minus" : ""}>{value}</b><span>{label}</span></button>)}</div>
        <form className="row wrap ends two-up" onSubmit={(e) => { e.preventDefault(); set("search", text.trim()); }}>
          <label className="field grow"><span>Client, or full TAN</span><input className="input" name="search" value={text} onChange={(e) => { setText(e.target.value); if (!e.target.value) set("search", ""); }} /></label>
          <label className="field"><span>Year</span><select className="select" aria-label="Year" value={d.fy} onChange={(e) => set("fy", e.target.value)}>{d.years.map((y) => <option key={y}>{y}</option>)}</select></label>
          <label className="field"><span>In charge</span><select className="select" aria-label="In charge" value={f.who} onChange={(e) => set("who", e.target.value)}><option value="">Everybody</option>{d.users.map((u) => <option key={u.value} value={u.value}>{u.label}</option>)}<option value="none">Nobody</option></select></label>
          <label className="field"><span>Show</span><select className="select" aria-label="Show" value={f.show} onChange={(e) => set("show", e.target.value)}><option value="">All</option>{d.show.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}</select></label>
          <button className="btn">Search</button><button type="button" className="btn" disabled={!d.total} onClick={() => file("xlsx")}>Excel</button><button type="button" className="btn" disabled={!d.total} onClick={() => file("pdf")}>PDF</button></form>
        <div className="table-wrap"><table className="list board"><thead><tr><th>Client</th><th>In charge</th><th className="num">Tax to deposit</th><th>Return to file</th>{[1, 2, 3, 4].map((n) => <th key={n}>Q{n}</th>)}<th>To look at</th><th className="num">Certificates</th></tr></thead>
          <tbody>{d.rows.map(row)}{!d.rows.length && <EmptyRow span={10} title={d.all ? "Nothing found" : "No TAN entered yet"}>{d.all ? filtered ? "Take away a filter." : "" : "Add the TAN of a client to begin their TDS returns."}</EmptyRow>}</tbody></table></div>
        <div className="row wrap muted small" data-total={d.total}><span className="grow">{d.total > d.rows.length ? `${d.from + 1} to ${last} of ${d.total} TANs` : `${d.total} ${d.total === 1 ? "TAN" : "TANs"}`}. Tax, returns and certificates that are due are of all years; the quarters and the rest are of {d.fy}.</span>
          {d.from > 0 && <button className="btn sm" onClick={() => set("from", String(Math.max(0, d.from - 200)))}>Back</button>}{last < d.total && <button className="btn sm" onClick={() => set("from", String(last))}>Next {Math.min(200, d.total - last)}</button>}</div>
      </>}
    </>
  );
}
