// The three masters of a client: goods and services, customers, suppliers. An invoice takes GSTIN, state, HSN, unit and rate
// from here, so each of them is typed and checked once.
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams, useSearchParams } from "react-router-dom";
import MasterForm, { MASTER_NAMES } from "../components/MasterForm";
import PageHead, { EmptyRow } from "../components/PageHead";
import useLostKeys from "../components/useLostKeys";
import { errorText } from "../format";
import { gst } from "../gstApi";
import type { Entry, MasterKind } from "../gstApi";

const KINDS = Object.keys(MASTER_NAMES) as MasterKind[];

export default function GstMasters() {
  const client = Number(useParams().clientId);
  useLostKeys("F12", "Escape");
  const [asked, setAsked] = useSearchParams();
  const kind = KINDS.find((k) => k === asked.get("kind")) ?? "items";
  const qc = useQueryClient();
  const key = ["gst-master", client, kind];
  const q = useQuery({ queryKey: key, queryFn: () => gst.master(client, kind) });
  const [text, setText] = useState("");
  const [form, setForm] = useState<{ entry?: Entry } | null>(null);
  const [error, setError] = useState("");
  const [warnings, setWarnings] = useState<string[]>([]);
  const m = q.data;
  const named = (list: string, v: unknown) => m?.lists[list]?.find((x) => x.value === v)?.label ?? String(v ?? "");
  const t = text.trim().toLowerCase();
  const found = m?.entries.filter((e) => !t || Object.values(e).join(" ").toLowerCase().includes(t)) ?? [];
  const items = kind === "items";
  const cess = (e: Entry) => [Number(e.cess_rate) ? `${e.cess_rate}%` : "", Number(e.cess_per_unit) ? `Rs ${e.cess_per_unit} each` : "", Number(e.state_cess_rate) ? `State ${e.state_cess_rate}%` : ""].filter(Boolean).join(", ");
  const remove = async (e: Entry) => {
    if (!confirm(`Delete ${String(e.description ?? e.name)}?`)) return;
    setError(""); setWarnings([]);
    try { await gst.removeEntry(client, kind, e.id); qc.invalidateQueries({ queryKey: key }); } catch (x) { setError(errorText(x)); }
  };
  if (q.error && !m) return <div className="alert err">{errorText(q.error)}</div>;
  return (
    <div className="stack">
      <PageHead title={MASTER_NAMES[kind].many} way={<><Link to="/gst" className="muted">GST</Link><span>/</span>{m && <Link to={`/clients/${client}`} className="muted">{m.client_name}</Link>}</>}>
        <input className="input search" aria-label="Search" placeholder="Search" value={text} onChange={(e) => setText(e.target.value)} />
        <button className="btn primary" onClick={() => setForm({})}>Add {MASTER_NAMES[kind].one}</button>
      </PageHead>
      <div className="tabs" role="tablist">{KINDS.map((k) => <button key={k} role="tab" aria-selected={k === kind} className={`tab${k === kind ? " on" : ""}`} onClick={() => { setAsked({ kind: k }, { replace: true }); setText(""); setError(""); setWarnings([]); }}>{MASTER_NAMES[k].many}</button>)}</div>
      {error && <div className="alert err" role="alert">{error}</div>}
      {warnings.map((w) => <div key={w} className="alert warn" role="status">{w}</div>)}
      <table className="list">
        <thead><tr>{items ? <><th>Description</th><th>HSN Code</th><th>Unit of measurement (for goods)</th><th className="num">Tax Rate (%)</th><th>Cess</th><th>Goods / service</th></> : <><th>Name</th><th>GSTIN</th><th>City</th><th>State</th></>}<th style={{ width: 130 }} /></tr></thead>
        <tbody>
          {found.map((e) => (
            <tr key={e.id} className="clickable" onClick={() => setForm({ entry: e })}>
              {items ? <><td className="lead">{String(e.description)}</td><td>{String(e.hsn_code)}</td><td>{e.is_service ? <span className="muted">not needed</span> : named("units", e.uqc)}</td><td className="num">{String(e.gst_rate)}</td><td>{cess(e)}</td><td>{e.is_service ? "Service" : "Goods"}</td></>
                : <><td className="lead">{String(e.name)}</td><td>{String(e.gstin)}{e.kind ? <span className="badge" style={{ marginLeft: 8 }}>{e.kind === "UIN" ? "UIN holder" : "Composition"}</span> : null}</td><td>{String(e.city)}</td><td>{named("states", e.state_code)}</td></>}
              <td className="nowrap" onClick={(x) => x.stopPropagation()}><button className="btn sm" onClick={() => setForm({ entry: e })}>Change</button> <button className="btn sm danger" onClick={() => remove(e)}>Delete</button></td>
            </tr>
          ))}
          {m && !found.length && (m.entries.length ? <EmptyRow span={7} title="Nothing found">Try another word.</EmptyRow>
            : <EmptyRow span={7} title={`No ${MASTER_NAMES[kind].many.toLowerCase()} yet`} action={<button className="btn primary" onClick={() => setForm({})}>Add {MASTER_NAMES[kind].one}</button>}>{items ? "Goods and services entered here bring their HSN, unit and rate into each invoice, and the HSN-wise summary adds up by itself." : `A ${MASTER_NAMES[kind].one} entered here brings GSTIN and state into each invoice.`}</EmptyRow>)}
        </tbody>
      </table>
      {form && <MasterForm key={form.entry?.id ?? "new"} client={client} kind={kind} entry={form.entry} onCancel={() => setForm(null)} onSaved={(e) => { setForm(null); setError(""); setWarnings(e.warnings ?? []); qc.invalidateQueries({ queryKey: key }); }} />}
    </div>
  );
}
