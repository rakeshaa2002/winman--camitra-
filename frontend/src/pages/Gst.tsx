// Every GSTIN of the firm. From here to the returns of one.
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import { AddGstin } from "../components/GstinDialogs";
import { errorText } from "../format";
import { gst } from "../gstApi";

export default function Gst() {
  const qc = useQueryClient();
  const nav = useNavigate();
  const [text, setText] = useState("");
  const [adding, setAdding] = useState(false);
  const q = useQuery({ queryKey: ["gst-registrations"], queryFn: gst.registrations });
  const t = text.trim().toLowerCase();
  const found = q.data?.registrations.filter((r) => !t || `${r.client_name} ${r.trade_name} ${r.gstin} ${r.state}`.toLowerCase().includes(t)) ?? [];
  return (
    <div className="stack" style={{ maxWidth: 1100 }}>
      <div className="row">
        <h1 className="grow">GST</h1>
        <input className="input" aria-label="Search" placeholder="Search client, GSTIN or state" value={text} onChange={(e) => setText(e.target.value)} style={{ width: 260 }} />
        <Link className="btn" to="/gst/annual">Annual returns</Link>
        <button className="btn primary" onClick={() => setAdding(true)}>Add GSTIN</button>
      </div>
      {q.error && <div className="alert err">{errorText(q.error)}</div>}
      <table className="list">
        <thead><tr><th>Client</th><th>GSTIN</th><th>State</th><th>Type of taxpayer</th><th>Returns</th><th>Status</th><th>Masters</th></tr></thead>
        <tbody>
          {found.map((r) => (
            <tr key={r.id} className="clickable" onClick={() => nav(`/gst/${r.id}`)}>
              <td>{r.client_name}{r.trade_name && <div className="muted small">{r.trade_name}</div>}</td><td className="nowrap"><Link to={`/gst/${r.id}`} onClick={(e) => e.stopPropagation()}>{r.gstin}</Link></td><td>{r.state}</td><td>{r.kind}</td><td>{r.scheme}</td>
              <td><span className="badge">{r.status}</span></td><td><Link to={`/gst/masters/${r.client}`} onClick={(e) => e.stopPropagation()}>Open</Link></td>
            </tr>
          ))}
          {q.data && !found.length && <tr><td colSpan={7} className="muted">{q.data.registrations.length ? "Nothing found." : "No GSTIN entered yet."}</td></tr>}
        </tbody>
      </table>
      {adding && <AddGstin onCancel={() => setAdding(false)} onSaved={(r) => { qc.invalidateQueries({ queryKey: ["gst-registrations"] }); setAdding(false); nav(`/gst/${r.id}`); }} />}
    </div>
  );
}
