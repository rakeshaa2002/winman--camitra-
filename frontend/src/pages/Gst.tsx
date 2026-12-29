// Every GSTIN of the firm. From here to the returns of one.
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { AddGstin } from "../components/GstinDialogs";
import PageHead, { EmptyRow } from "../components/PageHead";
import { errorText } from "../format";
import { gst } from "../gstApi";

export default function Gst() {
  const qc = useQueryClient();
  const nav = useNavigate();
  const [text, setText] = useState("");
  const [at, setAt] = useSearchParams();
  const [adding, setAdding] = useState(at.has("add")); // "New" in the menu of a GSTIN leads here
  const q = useQuery({ queryKey: ["gst-registrations"], queryFn: gst.registrations });
  const t = text.trim().toLowerCase();
  const found = q.data?.registrations.filter((r) => !t || `${r.client_name} ${r.trade_name} ${r.gstin} ${r.state}`.toLowerCase().includes(t)) ?? [];
  return (
    <div className="stack">
      <PageHead title="GST" said="Every GSTIN of the firm. Click one to open its returns.">
        <input className="input search" aria-label="Search" placeholder="Search client, GSTIN or state" value={text} onChange={(e) => setText(e.target.value)} />
        <Link className="btn" to="/gst/annual">Annual returns</Link>
        <Link className="btn" to="/gst/tasks">Forms on the portal</Link>
        <button className="btn primary" onClick={() => setAdding(true)}>Add GSTIN</button>
      </PageHead>
      {q.error && <div className="alert err">{errorText(q.error)}</div>}
      <table className="list">
        <thead><tr><th>Client</th><th>GSTIN</th><th>State</th><th>Type of taxpayer</th><th>Returns</th><th>Status</th><th>Masters</th></tr></thead>
        <tbody>
          {found.map((r) => (
            <tr key={r.id} className="clickable" onClick={() => nav(`/gst/${r.id}`)}>
              <td className="lead">{r.client_name}{r.trade_name && <div className="muted small">{r.trade_name}</div>}</td><td className="nowrap"><Link to={`/gst/${r.id}`} onClick={(e) => e.stopPropagation()}>{r.gstin}</Link></td><td>{r.state}</td><td>{r.kind}</td><td>{r.scheme}</td>
              <td><span className="badge">{r.status}</span></td><td><Link className="btn sm" title="Goods and services, customers and suppliers" to={`/gst/masters/${r.client}`} onClick={(e) => e.stopPropagation()}>Open</Link></td>
            </tr>
          ))}
          {q.data && !found.length && (q.data.registrations.length ? <EmptyRow span={7} title="Nothing found">Try part of the name, the GSTIN or the state.</EmptyRow>
            : <EmptyRow span={7} title="No GSTIN entered yet" action={<button className="btn primary" onClick={() => setAdding(true)}>Add GSTIN</button>}>Add the GSTIN of a client to begin their GST returns.</EmptyRow>)}
        </tbody>
      </table>
      {adding && <AddGstin onCancel={() => { setAdding(false); setAt({}, { replace: true }); }} onSaved={(r) => { qc.invalidateQueries({ queryKey: ["gst-registrations"] }); setAdding(false); nav(`/gst/${r.id}`); }} />}
    </div>
  );
}
