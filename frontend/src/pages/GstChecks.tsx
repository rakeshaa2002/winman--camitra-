// Two looks beyond one return: what the department compares by itself (GSTR-1, 2B and 3B), seen before anything is filed; and
// invoices that suppliers declared too late for any GSTR-2B.
import { useQuery } from "@tanstack/react-query";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { dmy, errorText, inr } from "../format";
import { gst } from "../gstApi";
import type { Party } from "../gstApi";

const LEVEL = { ok: "ok", warning: "warn", error: "err" }, SAID = { ok: "The same", warning: "To look at", error: "Differs" };
const money = (v: string) => inr(v) || "0", nought = (v: string) => !/[1-9]/.test(v);

function Head({ r, on, title, badge, children }: { r: Party; on: string; title: string; badge: string; children?: React.ReactNode }) {
  const back = `/gst/${r.id}?on=${on}`;
  return <header className="gst-head"><Link to="/gst" className="muted">GST</Link><span className="muted">/</span><Link to={back} className="who">{r.client_name}</Link><b>{r.gstin}</b><span className="muted">/</span><h1>{title}</h1><span className="badge indigo">{badge}</span><span className="grow" />{children}<Link className="btn sm" to={back}>Back to the return</Link></header>;
}

export function GstComparison() {
  const id = Number(useParams().id), on = useSearchParams()[0].get("on") ?? "";
  const q = useQuery({ queryKey: ["gst-comparison", id, on], queryFn: () => gst.comparison(id, on), staleTime: 0, gcTime: 0 }), d = q.data;
  if (!d) return <div className={q.error ? "alert err" : "muted"}>{q.error ? errorText(q.error) : "Loading…"}</div>;
  return (
    <div className="gst-import checks">
      <Head r={d.registration} on={d.on} title="GSTR-1, 2B & 3B comparison" badge={d.period}><Link className="btn sm" to={`/gst/${id}/reconcile?on=${d.on}`}>GSTR-2B vs Books</Link></Head>
      <div className="import-body stack" style={{ gap: 22 }}>
        <div className="muted">The department makes both comparisons by itself and sends a notice where they do not agree. {d.filed_on ? `GSTR-3B was filed on ${dmy(d.filed_on)}.` : "GSTR-3B is not filed yet, so it can still be put right."} Differences up to Rs {money(d.ignored)} are ignored.</div>
        {d.tables.map((t) => (
          <section key={t.notice} data-notice={t.notice} data-level={t.level} className="stack">
            <div className="row"><h2>{t.title}: {t.first} against {t.second}</h2><span className="badge">{t.notice}</span><span className={`badge ${LEVEL[t.level]}`}>{SAID[t.level]}</span></div>
            <div className={`alert ${t.level === "error" ? "err" : t.level === "warning" ? "warn" : "info"}`} role={t.level === "error" ? "alert" : undefined}>{t.text}</div>
            <table className="fixed-form compared">
              <thead><tr><th>Particulars</th><th className="side-of" />{t.columns.map((c) => <th key={c.name} className="num amt">{c.label}</th>)}</tr></thead>
              {t.rows.map((r) => <tbody key={r.key} className={r.total ? "total" : ""} data-row={r.key}>{([[t.first, r.first], [t.second, r.second], ["Difference", r.difference]] as const).map(([name, of], i) => (
                <tr key={name} className={`${r.total ? "total" : ""}${i === 2 ? " difference" : ""}`}>{i === 0 && <th scope="rowgroup" rowSpan={3}>{r.label}{r.note && <div className="muted small">{r.note}</div>}</th>}<td className="side-of">{name}</td>{t.columns.map((c) => <td key={c.name} className={`num${i === 2 && !nought(of[c.name]) ? " broke" : ""}`}>{money(of[c.name])}</td>)}</tr>))}</tbody>)}
            </table>
            {t.notes.length > 0 && <ul className="statement-notes">{t.notes.map((n) => <li key={n}>{n}</li>)}</ul>}
          </section>
        ))}
      </div>
    </div>
  );
}

export function GstOnlyIn2a() {
  const id = Number(useParams().id), on = useSearchParams()[0].get("on") ?? "";
  const q = useQuery({ queryKey: ["gst-only-2a", id, on], queryFn: () => gst.onlyIn2a(id, on), staleTime: 0, gcTime: 0 }), d = q.data;
  if (!d) return <div className={q.error ? "alert err" : "muted"}>{q.error ? errorText(q.error) : "Loading…"}</div>;
  const value = (v: string | number | boolean | null, sign: number) => (sign < 0 && !nought(String(v)) ? `-${inr(String(v))}` : money(String(v)));
  const of: Record<string, string> = { value: "value" };
  return (
    <div className="gst-import checks">
      <Head r={d.registration} on={d.on} title="Invoices only in GSTR-2A (not in 2B)" badge={d.year}><Link className="btn sm" to={`/gst/${id}?on=${d.on}&type=YEAR`}>GSTR-2A of the year</Link></Head>
      <div className="import-body stack" style={{ gap: 12 }}>
        <div className="muted">GSTR-2B of a month never changes once it is made. GSTR-2A goes on: a supplier who files late appears there, and if that is in no GSTR-2B at all, no monthly reconciliation can show it. These are such invoices.</div>
        {d.missing.length > 0 && <div className="alert warn">GSTR-2B was not fetched for {d.missing.join(", ")}. An invoice can be listed here only because of that.</div>}
        {d.seen === 0 ? <div className="alert info">GSTR-2A of {d.year} has not been fetched yet. <Link to={`/gst/${id}?on=${d.on}&type=YEAR`}>Fetch it on the page of the year</Link></div>
          : !d.rows.length ? <div className="alert info">Each of the {d.seen} documents of GSTR-2A is in a GSTR-2B.</div>
            : <table className="list"><thead><tr><th>Supplier</th><th>Document</th><th>Date</th><th>Filed by the supplier on</th>{d.columns.map((c) => <th key={c.name} className="num">{c.label}</th>)}<th>In the books</th></tr></thead>
              <tbody>{d.rows.map((r) => <tr key={r.id}><td><b>{r.supplier || r.gstin}</b><div className="muted small">{r.gstin}</div></td><td>{r.no}<div className="muted small">{r.kind}{r.amended && ", amended"}{r.reverse_charge && ", reverse charge"}</div></td><td className="nowrap">{dmy(r.date)}</td><td className="nowrap">{dmy(r.filed_on)}</td>{d.columns.map((c) => <td key={c.name} className="num">{value(r[of[c.name] ?? c.name], r.sign)}</td>)}<td>{r.books || <span className="muted">No</span>}</td></tr>)}</tbody>
              <tfoot><tr><td colSpan={4}><b>Total</b> <span className="muted small">{d.rows.length} of {d.seen} documents. Credit notes are taken off.</span></td>{d.columns.map((c) => <td key={c.name} className="num"><b>{money(d.total[c.name])}</b></td>)}<td /></tr></tfoot></table>}
      </div>
    </div>
  );
}
