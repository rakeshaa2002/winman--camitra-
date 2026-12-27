// Entering a GSTIN, and what its taxpayer was from which day on: the type and the filing scheme decide which returns there are.
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { dmy, dmyTime, errorText } from "../format";
import { gst } from "../gstApi";
import type { PortalLoginState, Registration, Values } from "../gstApi";
import type { Choice2, Client } from "../types";

const useChoices = () => useQuery({ queryKey: ["gst-registrations"], queryFn: gst.registrations }).data;
const named = (list: Choice2[] | undefined, v?: string) => list?.find((x) => x.value === v)?.label ?? v ?? "";
const escape = (close: () => void) => (e: React.KeyboardEvent) => { e.stopPropagation(); if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); close(); } };

export function AddGstin({ client, onSaved, onCancel }: { client?: Client; onSaved: (r: Registration) => void; onCancel: () => void }) {
  const choices = useChoices();
  const clients = useQuery({ queryKey: ["clients", ""], queryFn: () => api.clients(), enabled: !client }).data;
  const [d, setD] = useState({ client: client ? String(client.id) : "", gstin: "", trade_name: "", valid_from: "", tax_payer_type: "REGULAR", composition_category: "", scheme: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (more: Partial<typeof d>) => setD((x) => ({ ...x, ...more }));
  const composition = d.tax_payer_type === "COMPOSITION";
  /** The PAN is inside the GSTIN, so the client follows from it. */
  const typed = (gstin: string) => {
    const owner = !client && gstin.length >= 12 ? clients?.find((c) => c.pan === gstin.slice(2, 12)) : undefined;
    set({ gstin, ...(owner ? { client: String(owner.id) } : {}) });
  };
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setError("");
    try {
      const { client: of, scheme, ...data } = d;
      const reg = await gst.register(Number(of), { ...data, composition_category: composition ? d.composition_category : "" });
      if (scheme && !composition) {
        try { await gst.setHeld(reg.id, { scheme, valid_from: d.valid_from }); } catch (x) { setError(`The GSTIN is entered. The filing scheme is not: ${errorText(x)} Set it under "GSTIN details".`); setBusy(false); setDone(reg); return; }
      }
      onSaved(reg);
    } catch (x) { setError(errorText(x)); setBusy(false); }
  };
  const [done, setDone] = useState<Registration | null>(null);
  return (
    <div className="overlay" onMouseDown={onCancel}>
      <form className="modal stack" style={{ gap: 12, width: "min(620px, 94vw)" }} role="dialog" aria-label="Add GSTIN" onSubmit={save} onMouseDown={(e) => e.stopPropagation()} onKeyDown={escape(done ? () => onSaved(done) : onCancel)}>
        <h2>Add GSTIN{client && <span className="muted"> of {client.name}</span>}</h2>
        <fieldset className="plain stack" style={{ gap: 12 }} disabled={!!done}>
          <div className="grid-2">
            <label className="field"><span>GSTIN</span><input className="input" name="gstin" autoFocus required maxLength={15} style={{ textTransform: "uppercase" }} value={d.gstin} onChange={(e) => typed(e.target.value.toUpperCase().replace(/\s/g, ""))} /></label>
            {client ? <div className="field-shown"><span>PAN of the client</span><b>{client.pan}</b></div>
              : <label className="field"><span>Client</span><select className="select" name="client" required value={d.client} onChange={(e) => set({ client: e.target.value })}><option value="">Follows from the PAN in the GSTIN</option>{clients?.map((c) => <option key={c.id} value={c.id}>{c.name} ({c.pan})</option>)}</select></label>}
            <label className="field"><span>Trade name</span><input className="input" name="trade_name" value={d.trade_name} onChange={(e) => set({ trade_name: e.target.value })} /></label>
            <label className="field"><span>Registered from</span><input className="input" type="date" name="valid_from" required value={d.valid_from} onChange={(e) => set({ valid_from: e.target.value })} /></label>
            <label className="field"><span>Type of taxpayer</span><select className="select" name="tax_payer_type" value={d.tax_payer_type} onChange={(e) => set({ tax_payer_type: e.target.value })}>{choices?.types.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select></label>
            {composition
              ? <label className="field"><span>Which kind</span><select className="select" name="composition_category" required value={d.composition_category} onChange={(e) => set({ composition_category: e.target.value })}><option value="">Decides the rate of tax</option>{choices?.categories.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select></label>
              : <label className="field"><span>Filing scheme</span><select className="select" name="scheme" value={d.scheme} onChange={(e) => set({ scheme: e.target.value })}>{choices?.schemes.map((o, i) => <option key={o.value} value={i ? o.value : ""}>{o.label}</option>)}</select></label>}
          </div>
        </fieldset>
        {error && <div className="alert err" role="alert">{error}</div>}
        <div className="row"><span className="grow" />{done ? <button type="button" className="btn primary" autoFocus onClick={() => onSaved(done)}>Continue</button> : <><button type="button" className="btn" onClick={onCancel}>Cancel</button><button className="btn primary" disabled={busy}>Add GSTIN</button></>}</div>
      </form>
    </div>
  );
}

const STATUSES: Record<string, string> = { ACTIVE: "Active", SUSPENDED: "Suspended", CANCELLED: "Cancelled" };

/** The spans of type and scheme. A change starts on a day; what was before stays, so that old returns stay what they were. */
function PortalLogin({ id }: { id: number }) {
  const qc = useQueryClient();
  const key = ["gst-portal-login", id];
  const q = useQuery({ queryKey: key, queryFn: () => gst.portalLogin(id) });
  const held = q.data;
  const [name, setName] = useState("");
  const [changing, setChanging] = useState(false);
  const [error, setError] = useState("");
  const run = async (fn: () => Promise<PortalLoginState>) => {
    setError("");
    try { qc.setQueryData(key, await fn()); setName(""); setChanging(false); } catch (e) { setError(errorText(e)); }
  };
  if (!held) return q.error ? <div className="alert err" role="alert">{errorText(q.error)}</div> : null;
  return (
    <section className="stack">
      <h3>GST portal login <span className={`badge${held.saved ? " teal" : ""}`}>{held.saved ? "Saved" : "Not saved"}</span></h3>
      {held.saved && !changing ? <div className="row change">
        <span><b>{held.username}</b> <span className="muted small">saved {held.saved_by && `by ${held.saved_by} `}on {dmy(held.saved_at)}</span></span>
        <button type="button" className="btn sm" onClick={() => { setName(held.username); setChanging(true); }}>Change</button>
        <button type="button" className="btn sm danger" onClick={() => run(() => gst.removePortalLogin(id))}>Remove</button>
      </div> : <form className="row change" onSubmit={(e) => { e.preventDefault(); run(() => gst.savePortalLogin(id, name)); }}>
        <input className="input" aria-label="GST portal user name" name="gst_username" placeholder="User name on gst.gov.in" autoComplete="off" spellCheck={false} required maxLength={60} value={name} onChange={(e) => setName(e.target.value)} />
        <button className="btn sm">Save</button>
        {held.saved && <button type="button" className="btn sm" onClick={() => setChanging(false)}>Cancel</button>}
      </form>}
      <div className="muted small">Used to sign in through a GST Suvidha Provider. No password is needed here: a one-time password is asked for when signing in. The taxpayer must first allow API access on gst.gov.in (My Profile, Manage API Access).</div>
      {held.uses.length > 0 && <details>
        <summary>Where it was used</summary>
        <table className="list spans"><tbody>{held.uses.map((u, n) => <tr key={n}><td>{dmyTime(u.at)}</td><td>{u.user}</td><td>{u.purpose}{u.period && `, ${u.period}`}</td><td>{u.outcome}</td></tr>)}</tbody></table>
      </details>}
      {error && <div className="alert err" role="alert">{error}</div>}
    </section>
  );
}

export function GstinDetails({ id, onClose }: { id: number; onClose: () => void }) {
  const qc = useQueryClient();
  const choices = useChoices();
  const key = ["gst-registration", id];
  const reg = useQuery({ queryKey: key, queryFn: () => gst.registration(id) }).data;
  const [error, setError] = useState("");
  const [type, setType] = useState({ tax_payer_type: "", composition_category: "", valid_from: "" });
  const [scheme, setScheme] = useState({ scheme: "", valid_from: "" });
  const [status, setStatus] = useState({ status: "", last_day: "" });
  const [einvoice, setEinvoice] = useState("");
  const setFrom = async (from: string) => {
    setError("");
    try { await gst.setEinvoicing(id, from); setEinvoice(""); [key, ["gst-screen"]].forEach((k) => qc.invalidateQueries({ queryKey: k })); } catch (e) { setError(errorText(e)); }
  };
  const send = async (data: Values, done: () => void) => {
    setError("");
    try {
      qc.setQueryData(key, await gst.setHeld(id, data));
      done();
      ["gst-screen", "gst-registrations", "gst-of-client"].forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
    } catch (e) { setError(errorText(e)); }
  };
  const form = (fn: () => void) => (e: React.FormEvent) => { e.preventDefault(); fn(); };
  const regular = reg?.types.at(-1)?.tax_payer_type === "REGULAR";
  return (
    <div className="overlay" onMouseDown={onClose}>
      <div className="modal stack" style={{ gap: 14 }} role="dialog" aria-label="GSTIN details" tabIndex={-1} ref={(el) => { if (el && !el.contains(document.activeElement)) el.focus(); }} onMouseDown={(e) => e.stopPropagation()} onKeyDown={escape(onClose)}>
        <div className="row"><h2 className="grow">GSTIN details {reg && <span className="muted">{reg.gstin}</span>}</h2><button className="btn ghost" aria-label="Close" onClick={onClose}>✕</button></div>
        {!reg ? <div className="muted">Loading…</div> : <>
          {reg.trade_name && <div className="muted">{reg.trade_name}</div>}
          <section className="stack">
            <h3>Type of taxpayer</h3>
            <table className="list spans"><tbody>{reg.types.map((s) => <tr key={s.valid_from}><td>{named(choices?.types, s.tax_payer_type)}{s.composition_category && <span className="muted">, {named(choices?.categories, s.composition_category)}</span>}</td><td>from {dmy(s.valid_from)}</td><td>{s.valid_to ? `until ${dmy(s.valid_to)}` : ""}</td></tr>)}</tbody></table>
            <form className="row change" onSubmit={form(() => send(type, () => setType({ tax_payer_type: "", composition_category: "", valid_from: "" })))}>
              <select className="select" aria-label="New type of taxpayer" name="tax_payer_type" required value={type.tax_payer_type} onChange={(e) => setType({ ...type, tax_payer_type: e.target.value, composition_category: "" })}><option value="">Change to…</option>{choices?.types.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select>
              {type.tax_payer_type === "COMPOSITION" && <select className="select" aria-label="Which kind" name="composition_category" required value={type.composition_category} onChange={(e) => setType({ ...type, composition_category: e.target.value })}><option value="">Which kind…</option>{choices?.categories.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select>}
              <label className="row">from <input className="input" type="date" name="type_from" required value={type.valid_from} onChange={(e) => setType({ ...type, valid_from: e.target.value })} /></label>
              <button className="btn sm">Save</button>
            </form>
          </section>
          <section className="stack">
            <h3>Filing scheme</h3>
            {!reg.schemes.length && <div className="muted small">{choices?.schemes[0]?.label ?? ""}: nothing else was chosen.</div>}
            {reg.schemes.length > 0 && <table className="list spans"><tbody>{reg.schemes.map((s) => <tr key={s.valid_from}><td>{named(choices?.schemes, s.scheme)}</td><td>from {dmy(s.valid_from)}</td><td>{s.valid_to ? `until ${dmy(s.valid_to)}` : ""}</td></tr>)}</tbody></table>}
            {regular && <form className="row change" onSubmit={form(() => send(scheme, () => setScheme({ scheme: "", valid_from: "" })))}>
              <select className="select" aria-label="New filing scheme" name="scheme" required value={scheme.scheme} onChange={(e) => setScheme({ ...scheme, scheme: e.target.value })}><option value="">Change to…</option>{choices?.schemes.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select>
              <label className="row">from <input className="input" type="date" name="scheme_from" required title="The first day of a quarter" value={scheme.valid_from} onChange={(e) => setScheme({ ...scheme, valid_from: e.target.value })} /></label>
              <button className="btn sm">Save</button>
            </form>}
            {regular && reg.quarterly?.why && <div className="muted small">{reg.quarterly.why}</div>}
          </section>
          {regular && <section className="stack">
            <h3>E-invoicing <span className={`badge${reg.einvoice_from ? " teal" : ""}`}>{reg.einvoice_from ? `from ${dmy(reg.einvoice_from)}` : "Does not apply"}</span></h3>
            <form className="row change" onSubmit={form(() => setFrom(einvoice))}>
              <label className="row">Applies from <input className="input" type="date" name="einvoice_from" required value={einvoice} onChange={(e) => setEinvoice(e.target.value)} /></label><button className="btn sm">Save</button>
              {reg.einvoice_from && <button type="button" className="btn sm" onClick={() => setFrom("")}>It does not apply</button>}
            </form>
            <div className="muted small">The portal enters e-invoices into GSTR-1 by itself. From this day on you are asked to fetch them before sales are entered.</div>
          </section>}
          <section className="stack">
            <h3>Registration <span className="badge">{STATUSES[reg.status] ?? reg.status}</span> <span className="muted small">from {dmy(reg.valid_from)}{reg.valid_to && ` until ${dmy(reg.valid_to)}`}</span></h3>
            <form className="row change" onSubmit={form(() => send({ status: status.status, last_day: status.status === "CANCELLED" ? status.last_day : null }, () => setStatus({ status: "", last_day: "" })))}>
              <select className="select" aria-label="New status" name="status" required value={status.status} onChange={(e) => setStatus({ ...status, status: e.target.value })}><option value="">Change to…</option>{Object.entries(STATUSES).filter(([v]) => v !== reg.status).map(([v, label]) => <option key={v} value={v}>{label}</option>)}</select>
              {status.status === "CANCELLED" && <label className="row">last day <input className="input" type="date" name="last_day" required value={status.last_day} onChange={(e) => setStatus({ ...status, last_day: e.target.value })} /></label>}
              <button className="btn sm">Save</button>
            </form>
          </section>
          <PortalLogin id={id} />
        </>}
        {error && <div className="alert err" role="alert">{error}</div>}
      </div>
    </div>
  );
}
