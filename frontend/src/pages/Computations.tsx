import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api";
import { errorText } from "../format";

const STATUS_BADGE: Record<string, string> = { draft: "", review: "warn", approved: "ok", filed: "indigo" };

export default function Computations() {
  const nav = useNavigate();
  const comps = useQuery({ queryKey: ["computations", "all"], queryFn: () => api.computations() });
  return (
    <div className="stack" style={{ maxWidth: 1100 }}>
      <div className="row">
        <h1 className="grow">Computations</h1>
        <Link className="btn primary" to="/clients">New: pick a client</Link>
        <Link className="btn" to="/imports">Import documents</Link>
      </div>
      {comps.error && <div className="alert err" role="alert">{errorText(comps.error)}</div>}
      <table className="list">
        <thead><tr><th>Client</th><th>PAN</th><th>Assessee</th><th>AY</th><th>Return u/s</th><th>Filing regime</th><th>Status</th><th>Prepared by</th><th>Approved by</th></tr></thead>
        <tbody>
          {comps.data?.map((c) => (
            <tr key={c.id} className="clickable" onClick={() => nav(`/computations/${c.id}`)}>
              <td>{c.client.name}</td><td>{c.client.pan}</td><td>{c.status_label}</td><td>{c.ay}</td><td>{c.filing_section_label}</td><td>{c.filing_regime_label}</td>
              <td><span className={`badge ${STATUS_BADGE[c.status]}`}>{c.status}</span></td>
              <td>{c.prepared_by}</td><td>{c.approved_by ?? "-"}</td>
            </tr>
          ))}
          {comps.data?.length === 0 && <tr><td colSpan={9} className="muted">No computations yet. Open a client to start one, or import a Form 16.</td></tr>}
        </tbody>
      </table>
    </div>
  );
}
