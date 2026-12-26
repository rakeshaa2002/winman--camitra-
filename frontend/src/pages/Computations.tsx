import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api";
import PageHead, { EmptyRow } from "../components/PageHead";
import { errorText } from "../format";

const STATUS_BADGE: Record<string, string> = { draft: "", review: "warn", approved: "ok", filed: "indigo" };

export default function Computations() {
  const nav = useNavigate();
  const comps = useQuery({ queryKey: ["computations", "all"], queryFn: () => api.computations() });
  return (
    <div className="stack">
      <PageHead title="Computations" said="Income tax returns in preparation and filed. Click a client to open the return.">
        <Link className="btn" to="/imports">Import documents</Link>
        <Link className="btn primary" to="/clients">New: pick a client</Link>
      </PageHead>
      {comps.error && <div className="alert err" role="alert">{errorText(comps.error)}</div>}
      <table className="list">
        <thead><tr><th>Client</th><th>PAN</th><th>Assessee</th><th>AY</th><th>Return u/s</th><th>Filing regime</th><th>Status</th><th>Prepared by</th><th>Approved by</th></tr></thead>
        <tbody>
          {comps.data?.map((c) => (
            <tr key={c.id} className="clickable" onClick={() => nav(`/computations/${c.id}`)}>
              <td className="lead">{c.client.name}</td><td>{c.client.pan}</td><td>{c.status_label}</td><td className="nowrap">{c.ay}</td><td>{c.filing_section_label}</td><td>{c.filing_regime_label}</td>
              <td><span className={`badge cap ${STATUS_BADGE[c.status]}`}>{c.status}</span></td>
              <td>{c.prepared_by}</td><td>{c.approved_by ?? "-"}</td>
            </tr>
          ))}
          {comps.data?.length === 0 && <EmptyRow span={9} title="No computations yet" action={<Link className="btn primary" to="/clients">Pick a client</Link>}>Open a client to start one, or import a Form 16.</EmptyRow>}
        </tbody>
      </table>
    </div>
  );
}
