// The certificates of every filed return of the firm: how many have to be given, how far they are, and what is overdue.
import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import PageHead, { EmptyRow } from "../components/PageHead";
import TdsNav from "../components/TdsNav";
import { Demo } from "../components/TdsBits";
import { dmy, errorText } from "../format";
import { certs } from "../tdsCertsApi";
import type { Counted, FirmFilter, FirmRow } from "../tdsCertsApi";

const KEYS = ["fy", "purpose", "quarter", "show", "search"] as const;
const COLUMNS: [Counted, string][] = [["needed", "To give"], ["needed_now", "Not asked for"], ["requested", "Requested"], ["ready", "Ready"], ["downloaded", "Downloaded"], ["signed", "Signed"], ["sent", "Sent"], ["overdue", "Overdue"]];

export default function TdsCertList() {
  const [at, setAt] = useSearchParams(), f = Object.fromEntries(KEYS.map((k) => [k, at.get(k) ?? ""])) as FirmFilter;
  const [text, setText] = useState(f.search), [error, setError] = useState("");
  const q = useQuery({ queryKey: ["tds-certs", f], queryFn: () => certs.firm(f), placeholderData: keepPreviousData, staleTime: 0 });
  const d = q.data, filtered = KEYS.some((k) => f[k]), set = (k: string, v: string) => { const p = new URLSearchParams(at); if (v) p.set(k, v); else p.delete(k); setAt(p, { replace: true }); };
  const pick = (k: "fy" | "purpose" | "quarter" | "show", label: string, all: string, of: { value: string; label: string }[]) => <label className="field"><span>{label}</span><select className="select" aria-label={label} value={f[k]} onChange={(e) => set(k, e.target.value)}><option value="">{all}</option>{of.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select></label>;
  const file = (as: "xlsx" | "pdf") => { setError(""); certs.firmFile(f, as).catch((x) => setError(errorText(x))); };
  const row = (r: FirmRow) => (
    <tr key={r.id} data-return={r.id}><td className="lead"><Link to={`/tds/returns/${r.id}?tab=certificates`}>{r.client_name}</Link> {r.demo && <Demo />}<div className="muted small">{[r.branch, r.tan].filter(Boolean).join(", ")}</div></td>
      <td className="nowrap">Form {r.form}<div className="muted small">{r.yearly ? r.fy : `Q${r.quarter} ${r.fy}`}</div></td><td className={`nowrap${r.overdue ? " minus" : ""}`}>{r.due && dmy(r.due)}</td>
      {COLUMNS.map(([k]) => <td key={k} className={`num${k === "overdue" && r[k] ? " minus" : ""}`} data-count={k}>{r[k] || ""}</td>)}
      <td className="small">{r.look_now && <div className="minus">Look at TRACES now</div>}{r.wrong > 0 && <div className="minus">{r.wrong} with unmatched or overbooked challans</div>}{r.without_pan > 0 && <div>{r.without_pan} without a valid PAN</div>}</td></tr>
  );
  return (
    <div className="stack tds-status">
      <PageHead title="TDS and TCS certificates" said="Who still has to get a certificate, for every filed return of the firm." way={<Link to="/tds/firm">TDS and TCS</Link>}>
        {d?.links.TRACES && <a className="btn" href={d.links.TRACES.url} target="_blank" rel="noreferrer">Open TRACES</a>}<button className="btn" disabled={!d?.total} onClick={() => file("xlsx")}>Excel</button><button className="btn" disabled={!d?.total} onClick={() => file("pdf")}>PDF</button>
      </PageHead>
      <TdsNav />
      {(error || q.error) && <div className="alert err" role="alert">{error || errorText(q.error)}</div>}
      {d && <form className="row wrap ends" onSubmit={(e) => { e.preventDefault(); set("search", text.trim()); }}>
        <label className="field grow"><span>Client, or full TAN</span><input className="input" name="search" value={text} onChange={(e) => { setText(e.target.value); if (!e.target.value) set("search", ""); }} /></label>
        {pick("fy", "Year", "All years", d.years.map((y) => ({ value: y, label: y })))}{pick("purpose", "Certificate", "All forms", d.forms)}{pick("quarter", "Quarter", "All", ["1", "2", "3", "4"].map((n) => ({ value: n, label: n })))}{pick("show", "Show", "All", d.shows)}
        <button className="btn">Search</button></form>}
      {d && <div className="muted small" data-total={d.total}>{d.total} {d.total === 1 ? "return" : "returns"}, {d.sum.needed - d.sum.sent} of {d.sum.needed} certificates still to give{d.look_now > 0 && <>, <b className="minus">{d.look_now} to look up now</b></>}.{d.total > d.rows.length && ` The first ${d.rows.length} are shown; the Excel file has all of them.`}</div>}
      {!d && !q.error ? <div className="muted">Loading…</div> : d && <div className="table-wrap"><table className="list"><thead><tr><th>Client</th><th>Certificate</th><th>Last day</th>{COLUMNS.map(([k, label]) => <th key={k} className="num">{label}</th>)}<th /></tr></thead>
        <tbody>{d.rows.map(row)}{!d.rows.length && <EmptyRow span={12} title={filtered ? "Nothing found" : "No certificates to give yet"}>{filtered ? "Take away a filter." : "They come here when a return is filed."}</EmptyRow>}</tbody></table></div>}
    </div>
  );
}
