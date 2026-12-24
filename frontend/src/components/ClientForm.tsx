import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { AGE_BAND, errorText } from "../format";
import type { AssesseeStatus, Client } from "../types";

const RESIDENCE = { resident: "Resident", rnor: "Resident but not ordinarily resident", non_resident: "Non-resident" };
/** "F", or "T, A or C" */
const oneOf = (letters: string) => letters.length < 2 ? letters : `${[...letters.slice(0, -1)].join(", ")} or ${letters.slice(-1)}`;

const EMPTY: Partial<Client> = {
  name: "", pan: "", assessee_status: "INDIVIDUAL", date_of_birth: "", residential_status: "resident", address: "", email: "", mobile: "",
  bank_ifsc: "", bank_account: "", aadhaar: "",
};

export default function ClientForm({ client, focus, onSaved, onCancel }: {
  client?: Client; /** the field to start in, when an error of the return led here */ focus?: string; onSaved: (c: Client) => void; onCancel: () => void;
}) {
  const [data, setData] = useState<Partial<Client>>(client ? { ...client, aadhaar: "" } : EMPTY);
  const [error, setError] = useState("");
  const [warnings, setWarnings] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState<Client | null>(null);
  const formRef = useRef<HTMLFormElement>(null);
  const qc = useQueryClient();
  const statuses = useQuery({ queryKey: ["statuses"], queryFn: api.statuses, staleTime: 300_000 });
  const ready = !!statuses.data;
  useEffect(() => { if (focus && ready) formRef.current?.querySelector<HTMLElement>(`[name="${CSS.escape(focus)}"]`)?.focus(); }, [focus, ready]);
  const set = (k: keyof Client, v: unknown) => setData((d) => ({ ...d, [k]: v }));
  const status = statuses.data?.find((s) => s.code === data.assessee_status);
  const individual = status?.code === "INDIVIDUAL";
  const setStatus = (code: AssesseeStatus) => setData((d) => ({
    ...d, assessee_status: code, residential_status: statuses.data?.find((s) => s.code === code)?.residences[0], aadhaar: "",
  }));

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    const body: Partial<Client> = { ...data };
    if (!body.aadhaar) delete body.aadhaar;
    try {
      const result = client ? await api.updateClient(client.id, body) : await api.createClient(body);
      for (const key of ["clients", "client", "computations", "settings"]) qc.invalidateQueries({ queryKey: [key] });
      qc.removeQueries({ queryKey: ["sheet"] }); // its rows, rates and checks depend on the client
      if (result.warnings?.length) {
        // saved, but worth a second look (e.g. PAN's 5th letter does not match the surname): show before moving on
        setWarnings(result.warnings);
        setSaved(result);
      } else {
        onSaved(result);
      }
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  if (!statuses.data || !status) return <div className="muted">{statuses.error ? errorText(statuses.error) : "Loading…"}</div>;
  const closed = status.heads.filter((h) => h.closed);
  return (
    <form className="stack" ref={formRef} onSubmit={save}>
      <div className="grid-2">
        <label className="field"><span>Status</span>
          <select className="select" autoFocus={!client} value={status.code} onChange={(e) => setStatus(e.target.value as AssesseeStatus)}>
            {statuses.data.map((s) => <option key={s.code} value={s.code}>{s.label}</option>)}
          </select>
        </label>
        <label className="field"><span>{status.name_label} (as per PAN)</span>
          <input className="input" name="name" autoFocus={!!client && !focus} value={data.name ?? ""} onChange={(e) => set("name", e.target.value)} required />
        </label>
        <div className="status-heads" role="status">
          <div className="heads"><span className="muted">Heads of income</span>
            {status.heads.map((h) => <span key={h.code} className={`badge ${h.closed ? "shut" : "ok"}`} title={h.closed || undefined}>{h.name}</span>)}</div>
          {closed.map((h) => <div key={h.code} className="muted"><b>{h.name}</b>: {h.closed}</div>)}
          {status.hint && <div className="muted">{status.hint}</div>}
          {client && status.code !== client.assessee_status && <div className="alert info">Drafts of this client change with the status. Nothing you entered is deleted: what the new status has no row for is kept, but not counted. A filed return stays as it was filed.</div>}
        </div>
        <label className="field"><span>PAN <em className="muted">(4th letter {oneOf(status.pan_letters)})</em></span>
          <input className="input" name="pan" value={data.pan ?? ""} maxLength={10} style={{ textTransform: "uppercase" }}
                 onChange={(e) => set("pan", e.target.value.toUpperCase())} required />
        </label>
        <label className="field"><span>{status.date_label}</span>
          <input className="input" name="date_of_birth" type="date" value={data.date_of_birth ?? ""} onChange={(e) => set("date_of_birth", e.target.value)} required />
        </label>
        <label className="field"><span>Residential status (AY 2026-27)</span>
          <select className="select" name="residential_status" value={data.residential_status} onChange={(e) => set("residential_status", e.target.value)}>
            {(["resident", "rnor", "non_resident"] as const).filter((r) => status.residences.includes(r)).map((r) => (
              <option key={r} value={r}>{r === "resident" && status.residences.includes("rnor") ? "Resident (ordinarily resident)" : RESIDENCE[r]}</option>))}
          </select>
        </label>
        {individual && <label className="field"><span>Aadhaar {client?.aadhaar_masked && <em className="muted">(on file: {client.aadhaar_masked})</em>}</span>
          <input className="input" name="aadhaar" inputMode="numeric" placeholder={client ? "Leave blank to keep" : "12 digits"} value={data.aadhaar ?? ""}
                 onChange={(e) => set("aadhaar", e.target.value)} />
        </label>}
        <label className="field"><span>Mobile</span>
          <input className="input" value={data.mobile ?? ""} onChange={(e) => set("mobile", e.target.value)} />
        </label>
        <label className="field"><span>Email</span>
          <input className="input" type="email" value={data.email ?? ""} onChange={(e) => set("email", e.target.value)} />
        </label>
        <label className="field"><span>Address</span>
          <input className="input" value={data.address ?? ""} onChange={(e) => set("address", e.target.value)} />
        </label>
        <label className="field"><span>Bank IFSC (refund)</span>
          <input className="input" value={data.bank_ifsc ?? ""} maxLength={11} onChange={(e) => set("bank_ifsc", e.target.value.toUpperCase())} />
        </label>
        <label className="field"><span>Bank account number</span>
          <input className="input" value={data.bank_account ?? ""} onChange={(e) => set("bank_account", e.target.value)} />
        </label>
      </div>
      {client && individual && <div className="muted small">Age band for AY 2026-27: <b>{AGE_BAND[client.age_band]}</b></div>}
      <div className="muted small">What changes from year to year (director in a company, unlisted shares, foreign assets and the like) is asked on the ITR Info screen of each return.</div>
      {warnings.map((w) => <div key={w} className="alert warn">{w}</div>)}
      {error && <div className="alert err">{error}</div>}
      <div className="row">
        {saved ? (
          <button type="button" className="btn primary" autoFocus onClick={() => onSaved(saved)}>Saved - continue</button>
        ) : (
          <button className="btn primary" disabled={busy}>{busy ? "Saving…" : client ? "Save changes" : "Add client"}</button>
        )}
        <button type="button" className="btn ghost" onClick={onCancel}>{saved ? "Close" : "Cancel"}</button>
      </div>
    </form>
  );
}
