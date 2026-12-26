import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api } from "../api";
import ClientForm from "../components/ClientForm";
import GstCard from "../components/GstCard";
import PortalCard from "../components/PortalCard";
import SettingsTable from "../components/SettingsTable";
import { AGE_BAND, dmy, errorText, inr } from "../format";

const AY = "2026-27";

export default function ClientPage() {
  const id = Number(useParams().id);
  const qc = useQueryClient();
  const nav = useNavigate();
  const client = useQuery({ queryKey: ["client", id], queryFn: () => api.client(id) });
  const comps = useQuery({ queryKey: ["computations", id], queryFn: () => api.computations(id) });
  const [asked, setAsked] = useSearchParams(); // ?edit=pan: an error of the return led to this field
  const [editing, setEditing] = useState(asked.has("edit"));
  const [regime, setRegime] = useState("");
  const [error, setError] = useState("");
  const settings = useQuery({ queryKey: ["settings", "client", id], queryFn: () => api.settings("client", { client: id }) });
  const usual = settings.data?.rows.find((r) => r.key === "default_regime");

  const create = async () => {
    setError("");
    try {
      const p = await api.createComputation(id, AY, regime || undefined);
      qc.invalidateQueries({ queryKey: ["computations"] });
      nav(`/computations/${p.computation.id}`);
    } catch (e) { setError(errorText(e)); }
  };

  const stopEditing = () => { setEditing(false); if (asked.has("edit")) setAsked({}, { replace: true }); };

  if (!client.data) return <div className="muted">{client.error ? errorText(client.error) : "Loading…"}</div>;
  const c = client.data;
  const hasAY = comps.data?.some((x) => x.ay === AY);

  return (
    <div className="stack" style={{ gap: 14 }}>
      <div className="row">
        <Link to="/clients" className="muted">Clients</Link><span className="muted">/</span>
        <h1 className="grow">{c.name} <span className="muted" style={{ fontWeight: 400 }}>{c.pan}</span></h1>
        <span className="badge indigo">{c.assessee_status === "INDIVIDUAL" ? AGE_BAND[c.age_band] : c.status_label}</span>
        <button className="btn" onClick={() => setEditing(true)}>Edit</button>
      </div>

      <div className="card stack">
        <div className="row"><h2 className="grow">Computations</h2>
          {!hasAY && <>
            {c.regimes.length > 1
              ? <select className="select" aria-label="Regime" value={regime} onChange={(e) => setRegime(e.target.value)}>
                  <option value="">{(c.regimes.find((r) => r.code === usual?.value) ?? c.regimes[0]).label} ({usual?.value ? usual.scope_label : "default"})</option>
                  {c.regimes.map((r) => <option key={r.code} value={r.code}>{r.label}</option>)}
                </select>
              : <span className="muted small">{c.regimes[0]?.label}</span>}
            <button className="btn primary" onClick={create}>New computation AY {AY}</button>
          </>}
        </div>
        {error && <div className="alert err">{error}</div>}
        <table className="list">
          <thead><tr><th>AY</th><th>Return u/s</th><th>Filing regime</th><th>Status</th><th>Filed on</th><th>Acknowledgement no.</th><th>Prepared by</th><th>Approved by</th></tr></thead>
          <tbody>
            {comps.data?.map((x) => (
              <tr key={x.id} className="clickable" onClick={() => nav(`/computations/${x.id}`)}>
                <td style={{ whiteSpace: "nowrap" }}>{x.ay}</td><td>{x.filing_section_label}</td><td>{x.filing_regime_label}</td>
                <td><span className={`badge cap ${{ review: "warn", approved: "ok", filed: "indigo" }[x.status as string] ?? ""}`}>{x.status}</span>{x.superseded_by_id && <span className="muted small"> corrected later</span>}</td>
                <td style={{ whiteSpace: "nowrap" }}>{dmy(x.filed_on)}</td><td>{x.ack_no}</td>
                <td>{x.prepared_by}</td><td>{x.approved_by ?? "-"}</td>
              </tr>
            ))}
            {comps.data?.length === 0 && <tr><td colSpan={8} className="muted">No computation yet.</td></tr>}
          </tbody>
        </table>
      </div>

      <section className="card stack" id="settings"><h2>Settings of this client</h2><SettingsTable scope="client" client={id} /></section>
      <PortalCard clientId={id} ay={AY} />
      <TdsEntries clientId={id} />
      <GstCard client={c} />

      {editing && (
        <div className="overlay" onClick={stopEditing}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <h2 style={{ marginBottom: 12 }}>Edit client</h2>
            <ClientForm client={c} focus={asked.get("edit") ?? undefined} onCancel={stopEditing} onSaved={stopEditing} />
          </div>
        </div>
      )}
    </div>
  );
}

function TdsEntries({ clientId }: { clientId: number }) {
  const qc = useQueryClient();
  const key = ["26as", clientId, AY];
  const entries = useQuery({ queryKey: key, queryFn: () => api.entries26as(clientId, AY) });
  const [row, setRow] = useState({ tan: "", deductor_name: "", section: "192", amount_paid: "", tds_deducted: "" });
  const [error, setError] = useState("");
  const done = (data: unknown) => { qc.setQueryData(key, data); setError(""); };

  return (
    <div className="card stack">
      <div className="row"><h2 className="grow">Tax deducted, as per Form 26AS (AY {AY})</h2>
        <span className="muted small">Matched against each employer's TAN on the sheet.</span></div>
      <table className="list">
        <thead><tr><th>TAN</th><th>Deductor</th><th>Section</th><th className="num">Paid / credited</th>
          <th className="num">TDS deducted</th><th className="num">TDS deposited</th><th>Source</th><th /></tr></thead>
        <tbody>
          {entries.data?.map((e) => (
            <tr key={e.id}>
              <td>{e.tan}</td><td>{e.deductor_name}</td><td>{e.section}</td><td className="num">{inr(e.amount_paid)}</td>
              <td className="num">{inr(e.tds_deducted)}</td><td className="num">{inr(e.tds_deposited)}</td><td>{e.source}</td>
              <td><button className="btn sm danger" onClick={async () => {
                await api.delete26as(clientId, e.id); qc.invalidateQueries({ queryKey: key });
              }}>Remove</button></td>
            </tr>
          ))}
          <tr>
            <td><input className="input" style={{ width: 110 }} placeholder="TAN" value={row.tan} onChange={(e) => setRow({ ...row, tan: e.target.value.toUpperCase() })} /></td>
            <td><input className="input" placeholder="Name" value={row.deductor_name} onChange={(e) => setRow({ ...row, deductor_name: e.target.value })} /></td>
            <td><input className="input" style={{ width: 60 }} value={row.section} onChange={(e) => setRow({ ...row, section: e.target.value })} /></td>
            <td><input className="input num" style={{ width: 110 }} value={row.amount_paid} onChange={(e) => setRow({ ...row, amount_paid: e.target.value })} /></td>
            <td><input className="input num" style={{ width: 100 }} value={row.tds_deducted} onChange={(e) => setRow({ ...row, tds_deducted: e.target.value })} /></td>
            <td colSpan={3}><button className="btn sm" onClick={async () => {
              try { done(await api.add26as(clientId, AY, { ...row, amount_paid: row.amount_paid.replace(/,/g, ""), tds_deducted: row.tds_deducted.replace(/,/g, "") }));
                setRow({ tan: "", deductor_name: "", section: "192", amount_paid: "", tds_deducted: "" });
              } catch (e) { setError(errorText(e)); }
            }}>Add</button></td>
          </tr>
        </tbody>
      </table>
      {error && <div className="alert err">{error}</div>}
    </div>
  );
}
