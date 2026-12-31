// The reports of a client for a year: to read, and as Excel, PDF or Word. The server makes them.
import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { Table } from "../components/GstPaper";
import PageHead from "../components/PageHead";
import TdsNav from "../components/TdsNav";
import { errorText } from "../format";
import { firm } from "../tdsFirmApi";
import type { FileKind } from "../tdsFirmApi";

const KEYS = ["client", "fy", "tan", "purpose", "quarter", "report", "full"] as const;

export default function TdsReports() {
  const [at, setAt] = useSearchParams(), [error, setError] = useState("");
  const list = useQuery({ queryKey: ["tds-reports"], queryFn: firm.reports }), d = list.data;
  const f = Object.fromEntries(KEYS.map((k) => [k, at.get(k) ?? ""])) as Record<(typeof KEYS)[number], string>;
  const client = d?.clients.find((c) => String(c.id) === f.client) ?? (d?.clients.length === 1 ? d.clients[0] : undefined), kind = f.report || "year", fy = f.fy || d?.years[0]?.fy || "";
  const report = d?.reports.find((r) => r.value === kind), full = !!(report?.pans && d?.can.PAN && f.full), what = { fy, tan: f.tan, purpose: f.purpose, quarter: f.quarter, full: full ? "1" : "" };
  const q = useQuery({ queryKey: ["tds-report", client?.id, kind, what], queryFn: () => firm.report(String(client!.id), kind, what), enabled: !!client && !!fy, placeholderData: keepPreviousData, staleTime: 0, gcTime: 0 }), p = client ? q.data : undefined;
  const set = (k: string, v: string) => { const n = new URLSearchParams(at); if (v) n.set(k, v); else n.delete(k); if (k === "client") n.delete("tan"); setAt(n, { replace: true }); setError(""); };
  const file = (as: FileKind) => { setError(""); firm.reportFile(String(client!.id), kind, what, as).catch((x) => setError(errorText(x))); };
  return (
    <div className="stack">
      <PageHead title="Reports" said="For one client and year, over all TANs, forms and quarters." way={<Link to="/tds/firm">TDS and TCS</Link>}>
        {(["xlsx", "pdf", "docx"] as const).map((as) => <button key={as} className="btn" disabled={!p} onClick={() => file(as)}>{{ xlsx: "Excel", pdf: "PDF", docx: "Word" }[as]}</button>)}
      </PageHead>
      <TdsNav />
      {(error || list.error) && <div className="alert err" role="alert">{error || errorText(list.error)}</div>}
      {d && <div className="row wrap ends two-up">
        <label className="field grow"><span>Client</span><select className="select" aria-label="Client" value={client?.id ?? ""} onChange={(e) => set("client", e.target.value)}><option value="">Pick a client</option>{d.clients.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
        <label className="field"><span>Year</span><select className="select" aria-label="Year" value={fy} onChange={(e) => set("fy", e.target.value)}>{d.years.map((y) => <option key={y.fy} value={y.fy}>{y.label}</option>)}</select></label>
        {client && client.tans.length > 1 && <label className="field"><span>TAN</span><select className="select" aria-label="TAN" value={f.tan} onChange={(e) => set("tan", e.target.value)}><option value="">All</option>{client.tans.map((t) => <option key={t.id} value={t.id}>{t.tan}</option>)}</select></label>}
        <label className="field"><span>Form</span><select className="select" aria-label="Form" value={f.purpose} onChange={(e) => set("purpose", e.target.value)}><option value="">All</option>{d.forms.map((x) => <option key={x.value} value={x.value}>{x.label}</option>)}</select></label>
        <label className="field"><span>Quarter</span><select className="select" aria-label="Quarter" value={f.quarter} onChange={(e) => set("quarter", e.target.value)}><option value="">All</option>{["1", "2", "3", "4"].map((n) => <option key={n}>{n}</option>)}</select></label>
        {report?.pans && d.can.PAN && <label className="check"><input type="checkbox" checked={full} onChange={(e) => set("full", e.target.checked ? "1" : "")} /> Show full PANs <span className="muted small">(it is noted who did)</span></label>}</div>}
      {d && <div className="row wrap filter-chips" role="group" aria-label="Report">{d.reports.map((r) => <button key={r.value} className={`chip-btn${r.value === kind ? " on" : ""}`} aria-pressed={r.value === kind} onClick={() => set("report", r.value)}>{r.label}</button>)}</div>}
      {d && !client && <div className="card muted">{d.clients.length ? "Pick a client." : "No client has a TAN yet."}</div>}
      {q.error && client && <div className="alert err" role="alert">{errorText(q.error)}</div>}
      {client && !p && !q.error && <div className="muted">Loading…</div>}
      {p && <section className="card stack report" data-report={kind} aria-busy={q.isFetching}><div className="row wrap"><h2 className="grow">{p.title}</h2>{p.flag && <span className="badge warn">{p.flag}</span>}</div>{p.sub.map((s) => <div key={s} className="muted small">{s}</div>)}
        {p.tables.map((t) => <div key={t.title}>{p.tables.length > 1 && <h3 className="grid-title">{t.title}</h3>}<div className="grid-scroll"><Table t={t} /></div>{t.more > 0 && <div className="muted small">{t.more} more lines are in the files.</div>}{t.note && <div className="muted small">{t.note}</div>}</div>)}
        {p.notes.map((n) => <div key={n} className="muted small">{n}</div>)}</section>}
    </div>
  );
}
