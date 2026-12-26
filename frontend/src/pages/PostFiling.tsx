// After filing: every filed return, what the department says about it, and where its figure differs from ours. Only the
// differences need work; the rest closes itself.
import { useState } from "react";
import PageHead, { EmptyRow } from "../components/PageHead";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { api, openFile } from "../api";
import AfterFilingDrawer, { differenceText, TaxOrRefund } from "../components/AfterFilingDrawer";
import { dmy, errorText } from "../format";
import type { QueueFilter } from "../types";

const FILTERS: [QueueFilter, string][] = [["all", "All"], ["open", "Still open"], ["difference", "Difference cases only"], ["demand", "Demand"], ["refund_reduced", "Refund reduced"], ["refund_increased", "Refund increased"]];

export default function PostFiling() {
  const qc = useQueryClient();
  const [asked, setAsked] = useSearchParams();
  const show = (asked.get("show") ?? "all") as QueueFilter, ay = asked.get("ay") ?? "", open = Number(asked.get("return")) || null;
  const set = (data: Record<string, string>) => setAsked((p) => { const n = new URLSearchParams(p); Object.entries(data).forEach(([k, v]) => (v ? n.set(k, v) : n.delete(k))); return n; }, { replace: true });
  const q = useQuery({ queryKey: ["post-filing", show, ay], queryFn: () => api.postFiling(show, ay) });
  const alerts = useQuery({ queryKey: ["alerts"], queryFn: api.alerts });
  const [error, setError] = useState("");
  const seen = async (id: number) => {
    try { await api.alertSeen(id); qc.invalidateQueries({ queryKey: ["alerts"] }); } catch (e) { setError(errorText(e)); }
  };
  return (
    <div className="stack" style={{ gap: 14 }}>
      <PageHead title="After filing" said="What the department answered: intimations, refunds and demands.">
        <select className="select" aria-label="Assessment year" value={ay} onChange={(e) => set({ ay: e.target.value })}>
          <option value="">All assessment years</option>{q.data?.years.map((y) => <option key={y} value={y}>A.Y. {y}</option>)}
        </select></PageHead>
      {alerts.data && alerts.data.length > 0 && (
        <section className="card stack" aria-label="Alerts">
          <h2>Needs attention ({alerts.data.length})</h2>
          {alerts.data.map((a) => (
            <div key={a.id} className="alert-line">
              <div className="grow"><b>{a.text}</b>
                <div className="muted small">{dmy(a.raised_on)}{a.act_by && !a.overdue && ` · act by ${dmy(a.act_by)}`}{a.overdue && <> · <b className="late">the last day, {dmy(a.act_by)}, has passed</b></>} · {a.emailed_at ? `e-mailed on ${dmy(a.emailed_at)}` : a.email_note || "e-mail waiting"}</div></div>
              <button className="btn sm primary" onClick={() => set({ return: String(a.computation_id) })}>Open</button>
              <button className="btn sm" title="Take it off this list. The return stays as it is." onClick={() => seen(a.id)}>Seen</button>
            </div>
          ))}
        </section>
      )}
      <div className="row filters" role="group" aria-label="Show">
        {FILTERS.map(([k, label]) => <button key={k} className={`btn sm${show === k ? " primary" : ""}`} aria-pressed={show === k} onClick={() => set({ show: k === "all" ? "" : k })}>{label} ({q.data?.counts[k] ?? 0})</button>)}
      </div>
      {(error || q.error) && <div className="alert err">{error || errorText(q.error)}</div>}
      <div className="table-wrap">
        <table className="list after">
          <thead><tr><th>Name</th><th>Latest status</th><th>Status date</th><th className="num">Tax/Refund as per Return</th><th className="num">Tax/Refund as per Intimation</th><th className="num">Difference</th><th>Intimation</th><th>Closed?</th><th>Remarks</th><th>PAN</th></tr></thead>
          <tbody>
            {q.data?.rows.map((r) => (
              <tr key={r.computation_id} className={`clickable${r.is_difference && !r.closed ? " differs" : ""}`} tabIndex={0} onClick={() => set({ return: String(r.computation_id) })}
                  onKeyDown={(e) => e.key === "Enter" && e.target === e.currentTarget && set({ return: String(r.computation_id) })}>
                <td><b>{r.name}</b><div className="muted small">A.Y. {r.ay} · u/s {r.filing_section}</div></td>
                <td>{r.state_label}{r.days !== null && !r.closed && <div className="muted small">for {r.days} day{r.days === 1 ? "" : "s"}</div>}</td>
                <td className="nowrap">{dmy(r.state_on)}</td><td className="num"><TaxOrRefund v={r.filed} /></td><td className="num"><TaxOrRefund v={r.assessed} /></td>
                <td className="num">{differenceText(r)}</td>
                <td>{r.intimation ? <button className="btn sm" onClick={(e) => { e.stopPropagation(); openFile(`/documents/${r.intimation!.document_id}/file`).catch((x) => setError(errorText(x))); }}>PDF</button> : r.intimation_on ? <span className="muted small">{dmy(r.intimation_on)}, no PDF</span> : <span className="muted">-</span>}</td>
                <td>{r.closed ? <span className="badge ok" title={[r.route_label, r.reason].filter(Boolean).join(". ")}>{r.by_itself ? "by itself" : `by ${r.closed_by}`}</span> : <span className="badge">open</span>}</td>
                <td className="small">{r.remarks}</td><td>{r.pan}</td>
              </tr>
            ))}
            {q.data?.rows.length === 0 && (q.data.counts.all ? <EmptyRow span={10} title="No return fits this filter" /> : <EmptyRow span={10} title="No return is filed yet">A return comes here when it is recorded as filed.</EmptyRow>)}
          </tbody>
        </table>
      </div>
      {open && <AfterFilingDrawer key={open} compId={open} onClose={() => set({ return: "" })} onChanged={() => { qc.invalidateQueries({ queryKey: ["post-filing"] }); qc.invalidateQueries({ queryKey: ["alerts"] }); }} />}
    </div>
  );
}
