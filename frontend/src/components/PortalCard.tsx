// 26AS, AIS and TIS of one client: the download from the portal, the files when they are fetched by hand, documents the
// portal has queued, and the saved login. The password is sent to the server once and never comes back.
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { ApiError, api } from "../api";
import { dmy, errorText } from "../format";
import { Arrived, ImportTable, PASTE } from "../pages/Imports";
import UploadBox from "./UploadBox";

const SOURCES: [string, string][] = [["26AS", "Form 26AS"], ["AIS", "AIS"], ["TIS", "TIS"]];
const when = (iso: string) => `${dmy(iso)} ${new Date(iso).toTimeString().slice(0, 5)}`;

export default function PortalCard({ clientId, ay }: { clientId: number; ay: string }) {
  const qc = useQueryClient();
  const nav = useNavigate();
  const login = useQuery({ queryKey: ["portal-login", clientId], queryFn: () => api.portalLogin(clientId) });
  const requests = useQuery({ queryKey: ["portal-requests", clientId], queryFn: () => api.portalRequests(clientId) });
  const files = useQuery({ queryKey: ["imports", "client", clientId], queryFn: () => api.imports({ client: clientId }) });
  const [byHand, setByHand] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const refresh = () => ["portal-login", "portal-requests", "imports"].forEach((k) => qc.invalidateQueries({ queryKey: [k] }));

  const download = async (wanted: string[] = []) => {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const got = await api.portalDownload(clientId, ay, wanted);
      setMessage([...got.steps, got.queued.length ? `Queued by the portal: ${got.queued.join(", ")}.` : "", got.logged_out ? "Logged out of the portal." : "The portal did not confirm the logout."].filter(Boolean).join(" "));
    } catch (e) {
      setError(errorText(e));
      if (e instanceof ApiError && e.code === "not_connected") setByHand(true);
    } finally { setBusy(false); refresh(); }
  };

  return (
    <div className="card stack">
      <div className="row">
        <h2 className="grow">26AS, AIS and TIS (AY {ay})</h2>
        <button className="btn primary" disabled={busy} onClick={() => download()}>{busy ? "Working…" : "Download 26AS, AIS & TIS"}</button>
        <select className="select" aria-label="Download one document" value="" disabled={busy} onChange={(e) => download([e.target.value])}>
          <option value="">Only one…</option>{SOURCES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
        {!byHand && <button className="btn" onClick={() => setByHand(true)}>Upload files</button>}
      </div>
      {error && <div className="alert warn" role="alert">{error}</div>}
      {message && <div className="alert info" role="status">{message}</div>}
      <Arrived requests={requests.data?.requests} />
      {byHand && <UploadBox clientId={clientId} ay={ay} multiple paste={PASTE} label="Choose the downloaded files"
                            hint="All three together. 26AS: the text file or zip from TRACES. AIS: PDF, JSON or CSV. Protected files open with the client's PAN and date of birth."
                            onDone={(done) => { if (done.length === 1) nav(`/imports/${done[0].id}`); }} />}
      {!!files.data?.length && <ImportTable rows={files.data} showClient={false} />}
      <Waiting clientId={clientId} ay={ay} />
      {login.data && <Login clientId={clientId} />}
    </div>
  );
}

/** Documents asked for on the portal that have not come yet. TRACES queues large 26AS files for hours. */
function Waiting({ clientId, ay }: { clientId: number; ay: string }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["portal-requests", clientId], queryFn: () => api.portalRequests(clientId) });
  const [source, setSource] = useState("26AS");
  const [ref, setRef] = useState("");
  const [error, setError] = useState("");
  const rows = q.data?.requests.filter((r) => r.status !== "ready" || r.seen) ?? [];
  const act = async (fn: () => Promise<unknown>) => {
    setError("");
    try { await fn(); setRef(""); } catch (e) { setError(errorText(e)); }
    qc.invalidateQueries({ queryKey: ["portal-requests"] });
  };
  return (
    <details>
      <summary>Waiting for the portal ({rows.filter((r) => r.status === "waiting").length})</summary>
      <div className="stack" style={{ marginTop: 8 }}>
        {rows.length > 0 && (
          <table className="list">
            <thead><tr><th>Document</th><th>AY</th><th>Asked on</th><th>Request no.</th><th>Status</th><th /></tr></thead>
            <tbody>{rows.map((r) => (
              <tr key={r.id}><td>{r.source_label}</td><td>{r.ay}</td><td>{when(r.submitted_at)}</td><td>{r.reference}</td>
                <td><span className={`badge ${r.status === "ready" ? "ok" : "warn"}`}>{r.status_label}</span>{r.note && <div className="small muted">{r.note}</div>}</td>
                <td>{r.status === "waiting" && <button className="btn sm danger" onClick={() => act(() => api.patchPortalRequest(r.id, { status: "cancelled" }))}>Cancel</button>}</td></tr>
            ))}</tbody>
          </table>
        )}
        <div className="row">
          <span className="small muted">Asked for one on the portal yourself? Note it here; it is ticked off when the file is uploaded.</span>
          <select className="select" aria-label="Document asked for" value={source} onChange={(e) => setSource(e.target.value)}>{SOURCES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
          <input className="input" aria-label="Request number" placeholder="Request number" value={ref} onChange={(e) => setRef(e.target.value)} />
          <button className="btn sm" onClick={() => act(() => api.addPortalRequest(clientId, ay, source, ref))}>Note it</button>
        </div>
        {error && <div className="alert err">{error}</div>}
      </div>
    </details>
  );
}

function Login({ clientId }: { clientId: number }) {
  const qc = useQueryClient();
  const key = ["portal-login", clientId];
  const q = useQuery({ queryKey: key, queryFn: () => api.portalLogin(clientId) });
  const [edit, setEdit] = useState(false);
  const [user, setUser] = useState("");
  const [pw, setPw] = useState("");
  const [error, setError] = useState("");
  const l = q.data!;
  const act = async (fn: () => Promise<typeof l>) => {
    setError("");
    try { qc.setQueryData(key, await fn()); setPw(""); setEdit(false); } catch (e) { setError(errorText(e)); }
  };
  return (
    <details>
      <summary>E-filing portal login: {l.saved ? `saved for ${l.username}` : "not saved"}</summary>
      <div className="stack" style={{ marginTop: 8 }}>
        <div className="small muted">The password is kept encrypted on the server. It is never shown again, not even here, and every use is listed below.</div>
        {!l.can_store && <div className="alert warn">No key is set on the server, so a password cannot be saved yet. Run "manage.py credential_key" once.</div>}
        {l.saved && !edit && (
          <div className="row"><span className="grow">User <b>{l.username}</b>, saved on {dmy(l.saved_at)}{l.saved_by && ` by ${l.saved_by}`}</span>
            <button className="btn sm" onClick={() => { setUser(l.username); setEdit(true); }}>Change</button>
            <button className="btn sm danger" onClick={() => { if (confirm("Remove the saved login of this client?")) act(() => api.deletePortalLogin(clientId)); }}>Remove</button></div>
        )}
        {l.can_store && (!l.saved || edit) && (
          <form className="row" autoComplete="off" onSubmit={(e) => { e.preventDefault(); if (pw) act(() => api.savePortalLogin(clientId, user, pw)); }}>
            <input className="input" name="portal-user" autoComplete="off" aria-label="Portal user ID" placeholder="User ID (blank = the PAN)" value={user} onChange={(e) => setUser(e.target.value.toUpperCase())} />
            <input className="input" name="portal-secret" type="password" autoComplete="new-password" aria-label="Portal password" placeholder="Password" value={pw} onChange={(e) => setPw(e.target.value)} />
            <button className="btn sm" disabled={!pw}>Save</button>
          </form>
        )}
        {error && <div className="alert err">{error}</div>}
        {l.uses.length > 0 && (
          <table className="list">
            <thead><tr><th>Used on</th><th>By</th><th>For</th></tr></thead>
            <tbody>{l.uses.map((u, i) => <tr key={i}><td>{when(u.at)}</td><td>{u.user}</td><td>{u.purpose}</td></tr>)}</tbody>
          </table>
        )}
      </div>
    </details>
  );
}
