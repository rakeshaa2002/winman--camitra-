// The forms of every client that are filled in on the portal: what is open, until when, and what was filed.
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { SidePanel } from "../components/GstForms";
import { TaskForm, TaskStatus } from "../components/GstTasks";
import PageHead, { EmptyRow } from "../components/PageHead";
import { dmy, errorText } from "../format";
import { gst } from "../gstApi";

const VIEWS: [string, string][] = [["OPEN", "Open"], ["FILED", "Filed"], ["NOT_NEEDED", "Not needed"], ["", "All"]];

export default function GstTasks() {
  const [at, setAt] = useSearchParams();
  const status = at.get("status") ?? "OPEN", kind = at.get("kind") ?? "";
  const q = useQuery({ queryKey: ["gst-firm-tasks", status, kind], queryFn: () => gst.firmTasks(status === "ALL" ? "" : status, kind), staleTime: 0, placeholderData: (old) => old });
  const [open, setOpen] = useState<number | null>(null);
  const d = q.data, one = d?.rows.find((t) => t.id === open);
  const put = (changes: Record<string, string>) => { const next = new URLSearchParams(at); Object.entries(changes).forEach(([k, v]) => (v ? next.set(k, v) : next.delete(k))); setAt(next); };
  const count = (s: string) => (s ? d?.counts[s as "OPEN"] : d && Object.values(d.counts).reduce((a, b) => a + b, 0)) || "";
  return (
    <div className="stack">
      <PageHead title="Forms on the GST portal" said="ITC-04, ITC-01, GSTR-10, TDS & TCS credit, and answers to DRC-01B and DRC-01C, for every client. They are filled in on the portal; here they are followed." way={<Link to="/gst" className="muted">GST</Link>}>
        <select className="select" aria-label="Form" value={kind} onChange={(e) => put({ kind: e.target.value })}><option value="">Every form</option>{d?.kinds.map((k) => <option key={k.kind} value={k.kind}>{k.name}</option>)}</select>
      </PageHead>
      {q.error && <div className="alert err">{errorText(q.error)}</div>}
      {d && d.late > 0 && <div className="alert warn" data-late>{d.late} {d.late === 1 ? "is" : "are"} late.</div>}
      <div className="tabs" role="tablist">{VIEWS.map(([s, said]) => { const on = (s || "ALL") === status; return <button key={said} role="tab" className={`tab${on ? " on" : ""}`} aria-selected={on} onClick={() => put({ status: s || "ALL" })}>{said} <span className="muted small">{count(s)}</span></button>; })}</div>
      <table className="list">
        <thead><tr><th>Client</th><th>GSTIN</th><th>Form</th><th>Period</th><th>Due</th><th>Status</th><th>ARN</th><th>Documents</th></tr></thead>
        <tbody>
          {d?.rows.map((t) => <tr key={t.id} className="clickable" data-task={t.kind} onClick={() => setOpen(t.id)}>
            <td className="lead"><button className="go-line" onClick={(e) => { e.stopPropagation(); setOpen(t.id); }}>{t.client_name}</button></td><td className="nowrap"><Link to={`/gst/${t.registration}?on=${t.end}`} onClick={(e) => e.stopPropagation()}>{t.gstin}</Link></td><td>{t.name}</td><td className="nowrap">{t.label}</td>
            <td className="nowrap">{t.due_date ? dmy(t.due_date) : ""}</td><td><TaskStatus t={t} /></td><td>{t.arn}</td><td>{t.files.length || ""}</td></tr>)}
          {d && !d.rows.length && <EmptyRow span={8} title={status === "OPEN" ? "Nothing is open" : "None"}>Open a GSTIN, then Forms: there they are entered for a client.</EmptyRow>}
        </tbody>
      </table>
      {d && d.more > 0 && <div className="muted small">{d.more} more are not shown. Choose a form above.</div>}
      <div className="muted small">Due dates are worked out by the general rules and can be changed. {d?.flag}.</div>
      {one && <SidePanel title={one.name} note={one.label} onClose={() => setOpen(null)}><TaskForm key={one.id} t={one} onChanged={() => q.refetch()} onGone={() => { setOpen(null); q.refetch(); }} /></SidePanel>}
    </div>
  );
}
