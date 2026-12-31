// Every filed TDS and TCS return of the firm with what the department says about it: accepted, processed, with defaults. The list of TRACES
// changes many at once, after a look at what it would change.
import { useState } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import PageHead, { EmptyRow } from "../components/PageHead";
import TdsNav from "../components/TdsNav";
import { Demo, Status } from "../components/TdsBits";
import { FileDrop } from "../components/TdsImportBits";
import { dmy, errorText } from "../format";
import { filing } from "../tdsFilingApi";
import type { SaidLine, SaidList, StatusFilter, StatusList, StatusRow } from "../tdsFilingApi";

const KEYS = ["fy", "purpose", "quarter", "status", "search"] as const;
const said = (v: boolean | null) => (v === null ? "" : v ? "Yes" : "No");
const DOES: Record<SaidLine["action"], [string, string]> = { change: ["Will change", "indigo"], same: ["Is so already", ""], none: ["Left alone", "warn"] };

export default function TdsStatus() {
  const [at, setAt] = useSearchParams(), f = Object.fromEntries(KEYS.map((k) => [k, at.get(k) ?? ""])) as StatusFilter;
  const [text, setText] = useState(f.search), [error, setError] = useState(""), [bring, setBring] = useState(false);
  const q = useQuery({ queryKey: ["tds-status", f], queryFn: () => filing.statuses(f), placeholderData: keepPreviousData, staleTime: 0 });
  const d = q.data, set = (k: string, v: string) => { const p = new URLSearchParams(at); if (v) p.set(k, v); else p.delete(k); setAt(p, { replace: true }); };
  const pick = (k: "fy" | "purpose" | "quarter" | "status", label: string, all: string, of: { value: string; label: string }[]) => <label className="field"><span>{label}</span><select className="select" aria-label={label} value={f[k]} onChange={(e) => set(k, e.target.value)}><option value="">{all}</option>{of.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select></label>;
  const row = (r: StatusRow) => (
    <tr key={r.id} data-return={r.id} data-status={r.status}><td className="lead"><Link to={`/tds/returns/${r.id}?tab=filing`}>{r.client_name}</Link> {r.demo && <Demo />}<div className="muted small">{[r.branch, r.tan].filter(Boolean).join(", ")}</div></td>
      <td className="nowrap">Form {r.form}<div className="muted small">Q{r.quarter} {r.fy}, {r.called.toLowerCase()}</div></td><td className="nowrap">{r.filed_on && dmy(r.filed_on)}<div className="muted small">{r.token_no}</div></td>
      <td><Status code={r.status} label={r.status_label} />{r.look_now ? <div className="small minus">Look at TRACES now</div> : r.look_on && <div className="muted small">Look from {dmy(r.look_on)}</div>}{r.on && <div className="muted small">since {dmy(r.on)}</div>}</td>
      <td>{said(r.facts.accepted)}</td><td>{said(r.facts.processed)}</td><td className={r.facts.defaults ? "minus" : ""}>{said(r.facts.defaults)}</td><td className="small">{r.note}</td>
      <td className="acts">{r.status === "DEFAULTS" && <Link className="btn sm" to={`/tds/returns/${r.id}?tab=defaults`}>Defaults</Link>}</td></tr>
  );
  return (
    <div className="stack tds-status">
      <PageHead title="Status of the filed returns" said="Accepted, processed, with defaults: what TRACES says about every return of the firm." way={<Link to="/tds/firm">TDS and TCS</Link>}>
        {d?.links.TRACES && <a className="btn" href={d.links.TRACES.url} target="_blank" rel="noreferrer">Open TRACES</a>}
        <button className="btn" disabled={!d?.total} onClick={() => { setError(""); filing.statusFile(f).catch((x) => setError(errorText(x))); }}>Excel</button>
        {d?.can.PREPARE && <button className="btn primary" aria-expanded={bring} onClick={() => setBring(!bring)}>Bring in the list of TRACES</button>}
      </PageHead>
      <TdsNav />
      {(error || q.error) && <div className="alert err" role="alert">{error || errorText(q.error)}</div>}
      {bring && d && <Bring d={d} fy={f.fy} onClose={() => setBring(false)} />}
      {d && <form className="row wrap ends" onSubmit={(e) => { e.preventDefault(); set("search", text.trim()); }}>
        <label className="field grow"><span>Client, or token number</span><input className="input" name="search" value={text} onChange={(e) => { setText(e.target.value); if (!e.target.value) set("search", ""); }} /></label>
        {pick("fy", "Year", "All years", d.years.map((y) => ({ value: y, label: y })))}{pick("purpose", "Form", "All forms", d.forms)}{pick("quarter", "Quarter", "All", ["1", "2", "3", "4"].map((n) => ({ value: n, label: n })))}{pick("status", "Status", "All", d.statuses)}
        <button className="btn">Search</button></form>}
      {d && <div className="muted small" data-total={d.total}>{d.total} {d.total === 1 ? "return" : "returns"}{d.look_now > 0 && <>, <b className="minus">{d.look_now} to look up now</b></>}{d.total > d.rows.length && `. The first ${d.rows.length} are shown; the Excel file has all.`}</div>}
      {!d && !q.error ? <div className="muted">Loading…</div> : d && <div className="table-wrap"><table className="list"><thead><tr><th>Client</th><th>Return</th><th>Filed</th><th>Status</th><th>Accepted</th><th>Processed</th><th>Defaults</th><th>Remark</th><th /></tr></thead>
        <tbody>{d.rows.map(row)}{!d.rows.length && <EmptyRow span={9} title={KEYS.some((k) => f[k]) ? "Nothing found" : "No return is filed yet"}>{KEYS.some((k) => f[k]) ? "Take away a filter." : "A return comes here when its receipt is saved."}</EmptyRow>}</tbody></table></div>}
    </div>
  );
}

/** The list of TRACES: read, looked at, taken over. */
function Bring({ d, fy, onClose }: { d: StatusList; fy: string; onClose: () => void }) {
  const qc = useQueryClient(), [year, setYear] = useState(fy || d.years[0] || ""), [file, setFile] = useState<File | null>(null), [got, setGot] = useState<SaidList | null>(null), [error, setError] = useState(""), [busy, setBusy] = useState(false);
  const send = async (f: File, save: boolean, of = year) => {
    setBusy(true); setError("");
    try { setGot(await filing.statusList(f, of, save)); setFile(f); if (save) { qc.invalidateQueries({ queryKey: ["tds-status"] }); qc.invalidateQueries({ queryKey: ["tds-return"] }); } } catch (x) { setError(errorText(x)); setGot(null); } finally { setBusy(false); }
  };
  return (
    <section className="card stack" data-part="bring">
      <div className="row wrap"><h3>The list of TRACES</h3><span className="grow" /><button className="btn sm" onClick={onClose}>Close</button></div>
      <div className="row wrap ends"><label className="field"><span>Year, where the list does not say it</span><select className="select" aria-label="Year of the list" value={year} onChange={(e) => { setYear(e.target.value); if (file && !got?.saved) send(file, false, e.target.value); }}>{d.years.map((y) => <option key={y}>{y}</option>)}</select></label></div>
      <FileDrop label="Choose the list" hint="The statement status saved from TRACES as Excel or CSV: TAN, form, quarter and status." accept=".xlsx,.xls,.csv,.txt" busy={busy} onFiles={([f]) => send(f, false)} />
      {error && <div className="alert err" role="alert">{error}</div>}
      {got && <><div className={`alert ${got.saved ? "ok" : "info"}`} data-saved={got.saved}>{got.saved ? `Taken over: ${got.count.change} changed, ${got.count.same} were so already, ${got.count.none} left alone.` : `${got.total} lines: ${got.count.change} will change, ${got.count.same} are so already, ${got.count.none} are left alone.`}</div>
        <div className="grid-scroll"><table className="list tight"><thead><tr><th className="num">Line</th><th>TAN</th><th>Return</th><th>TRACES says</th><th>Here now</th><th>What happens</th></tr></thead><tbody>{got.lines.map((x) => <tr key={x.n} data-action={x.action}><td className="num">{x.n}</td><td>{x.tan}<div className="muted small">{x.name}</div></td>
          <td>Form {x.form}, {x.quarter}<div className="muted small">{x.called}</div></td><td>{x.said}{x.note && <div className="muted small">{x.note}</div>}</td><td>{x.now}</td><td><span className={`badge ${DOES[x.action][1]}`}>{got.saved && x.action === "change" ? "Changed" : DOES[x.action][0]}</span>{x.action === "change" && ` ${x.status_label}`}{x.why && <div className="small">{x.why}</div>}</td></tr>)}</tbody></table></div>
        {got.total > got.lines.length && <div className="muted small">The first {got.lines.length} of {got.total} lines are shown.</div>}
        {!got.saved && file && <div className="row"><button className="btn primary" disabled={busy || !got.count.change} onClick={() => send(file, true)}>Take over {got.count.change} {got.count.change === 1 ? "status" : "statuses"}</button></div>}</>}
    </section>
  );
}
