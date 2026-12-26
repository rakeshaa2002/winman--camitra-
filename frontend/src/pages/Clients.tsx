import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import ClientForm from "../components/ClientForm";
import PageHead, { EmptyRow } from "../components/PageHead";
import { AGE_BAND, dmy, errorText, RESIDENCE } from "../format";

export default function Clients() {
  const [q, setQ] = useState("");
  const [adding, setAdding] = useState(false);
  const nav = useNavigate();
  const clients = useQuery({ queryKey: ["clients", q], queryFn: () => api.clients(q) });

  return (
    <div className="stack">
      <PageHead title="Clients" said="Click a client to open their returns, settings and documents.">
        <input className="input search" aria-label="Search" placeholder="Search name or PAN" value={q} onChange={(e) => setQ(e.target.value)} />
        <button className="btn primary" onClick={() => setAdding(true)}>Add client</button>
      </PageHead>
      {clients.error && <div className="alert err" role="alert">{errorText(clients.error)}</div>}
      <table className="list">
        <thead><tr><th>Name</th><th>PAN</th><th>Status</th><th>Born / formed</th><th>Age band (AY 2026-27)</th><th>Residence</th></tr></thead>
        <tbody>
          {clients.data?.map((c) => (
            <tr key={c.id} className="clickable" onClick={() => nav(`/clients/${c.id}`)}>
              <td className="lead">{c.name}</td><td>{c.pan}</td><td>{c.status_label}</td><td>{dmy(c.date_of_birth)}</td><td>{c.assessee_status === "INDIVIDUAL" ? AGE_BAND[c.age_band] : "-"}</td>
              <td>{RESIDENCE[c.residential_status]}</td>
            </tr>
          ))}
          {clients.data?.length === 0 && (q ? <EmptyRow span={6} title="No client found">Nothing matches "{q}". Try part of the name, or the PAN.</EmptyRow>
            : <EmptyRow span={6} title="No clients yet" action={<button className="btn primary" onClick={() => setAdding(true)}>Add client</button>}>Add your first client to begin a return.</EmptyRow>)}
        </tbody>
      </table>
      {adding && (
        <div className="overlay" onClick={() => setAdding(false)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <h2 style={{ marginBottom: 12 }}>Add client</h2>
            <ClientForm onCancel={() => setAdding(false)} onSaved={(c) => {
              setAdding(false);
              nav(`/clients/${c.id}`);
            }} />
          </div>
        </div>
      )}
    </div>
  );
}
