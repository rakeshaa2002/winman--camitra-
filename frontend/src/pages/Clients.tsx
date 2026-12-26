import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import ClientForm from "../components/ClientForm";
import { AGE_BAND, dmy, errorText, RESIDENCE } from "../format";

export default function Clients() {
  const [q, setQ] = useState("");
  const [adding, setAdding] = useState(false);
  const nav = useNavigate();
  const clients = useQuery({ queryKey: ["clients", q], queryFn: () => api.clients(q) });

  return (
    <div className="stack" style={{ maxWidth: 1100 }}>
      <div className="row">
        <h1 className="grow">Clients</h1>
        <input className="input" placeholder="Search name or PAN" value={q} onChange={(e) => setQ(e.target.value)} style={{ width: 240 }} />
        <button className="btn primary" onClick={() => setAdding(true)}>Add client</button>
      </div>
      {clients.error && <div className="alert err" role="alert">{errorText(clients.error)}</div>}
      <table className="list">
        <thead><tr><th>Name</th><th>PAN</th><th>Status</th><th>Born / formed</th><th>Age band (AY 2026-27)</th><th>Residence</th></tr></thead>
        <tbody>
          {clients.data?.map((c) => (
            <tr key={c.id} className="clickable" onClick={() => nav(`/clients/${c.id}`)}>
              <td>{c.name}</td><td>{c.pan}</td><td>{c.status_label}</td><td>{dmy(c.date_of_birth)}</td><td>{c.assessee_status === "INDIVIDUAL" ? AGE_BAND[c.age_band] : "-"}</td>
              <td>{RESIDENCE[c.residential_status]}</td>
            </tr>
          ))}
          {clients.data?.length === 0 && <tr><td colSpan={6} className="muted">No clients yet.</td></tr>}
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
