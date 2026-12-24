// The GST side of a client, on the client's page: the GSTINs, the masters, and which columns this client needs.
import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { gst } from "../gstApi";
import type { Client } from "../types";
import { AddGstin } from "./GstinDialogs";
import GstSettings from "./GstSettings";
import useLostKeys from "./useLostKeys";

export default function GstCard({ client }: { client: Client }) {
  const qc = useQueryClient();
  const nav = useNavigate();
  const [adding, setAdding] = useState(false);
  useLostKeys("F12");
  const all = useQuery({ queryKey: ["gst-registrations"], queryFn: gst.registrations });
  const mine = all.data?.registrations.filter((r) => r.client === client.id) ?? [];
  const wanted = useLocation().hash.slice(1); // the return screen leads here
  useEffect(() => { if (wanted.startsWith("gst") && all.data) document.getElementById(wanted)?.scrollIntoView({ block: "center" }); }, [wanted, !all.data]);
  return (
    <section className="card stack" id="gst">
      <div className="row"><h2 className="grow">GST</h2><Link className="btn sm" to={`/gst/masters/${client.id}`}>Goods, customers, suppliers</Link><button className="btn sm" onClick={() => setAdding(true)}>Add GSTIN</button></div>
      {mine.length > 0 ? (
        <table className="list">
          <thead><tr><th>GSTIN</th><th>State</th><th>Type of taxpayer</th><th>Returns</th><th>Status</th></tr></thead>
          <tbody>{mine.map((r) => <tr key={r.id} className="clickable" onClick={() => nav(`/gst/${r.id}`)}><td><Link to={`/gst/${r.id}`} onClick={(e) => e.stopPropagation()}>{r.gstin}</Link>{r.trade_name && <span className="muted"> {r.trade_name}</span>}</td><td>{r.state}</td><td>{r.kind}</td><td>{r.scheme}</td><td><span className="badge">{r.status}</span></td></tr>)}</tbody>
        </table>
      ) : <div className="muted">{all.isLoading ? "Loading…" : "No GSTIN entered."}</div>}
      {mine.length > 0 && <><h3 id="gst-settings" style={{ marginTop: 6 }}>Columns of the GST returns, for this client</h3><GstSettings scope="client" client={client.id} /></>}
      {adding && <AddGstin client={client} onCancel={() => setAdding(false)} onSaved={(r) => { qc.invalidateQueries({ queryKey: ["gst-registrations"] }); setAdding(false); nav(`/gst/${r.id}`); }} />}
    </section>
  );
}
