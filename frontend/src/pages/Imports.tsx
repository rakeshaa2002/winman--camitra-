import { useState } from "react";
import PageHead, { EmptyRow } from "../components/PageHead";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import UploadBox from "../components/UploadBox";
import { dmy, errorText } from "../format";
import type { PortalRequest, StagedImport } from "../types";

export const PASTE: [string, string][] = [["26AS", "Form 26AS"], ["AIS", "AIS"]];
const STATUS_BADGE: Record<string, string> = {
  parsed: "teal", needs_password: "warn", unmatched: "warn", scanned: "warn", refused: "err", failed: "err", posted: "ok", discarded: "",
};

export function ImportTable({ rows, showClient = true }: { rows: StagedImport[] | undefined; showClient?: boolean }) {
  const nav = useNavigate();
  return (
    <table className="list">
      <thead><tr><th>Document</th><th>File</th>{showClient && <th>Client</th>}<th>AY</th><th>As on</th><th>Status</th><th>Checked</th><th>Not used</th></tr></thead>
      <tbody>
        {rows?.map((i) => (
          <tr key={i.id} className="clickable" onClick={() => nav(`/imports/${i.id}`)}>
            <td style={{ whiteSpace: "nowrap" }}>{i.kind_label}</td><td>{i.original_name}</td>
            {showClient && <td>{i.client?.name ?? <span className="muted">{i.employee_pan || "-"}</span>}</td>}
            <td style={{ whiteSpace: "nowrap" }}>{i.ay}</td><td style={{ whiteSpace: "nowrap" }}>{dmy(i.as_of)}</td>
            <td><span className={`badge ${STATUS_BADGE[i.status] ?? ""}`} title={i.error}>{i.status_label}</span></td>
            <td>{i.every_item_ticked ? `${i.items_checked}/${i.items_total}` : i.items_total || ""}</td>
            <td>{i.status === "posted" ? i.exceptions.length || "" : ""}</td>
          </tr>
        ))}
        {rows?.length === 0 && <EmptyRow span={8} title="Nothing imported yet">Choose files above. What was read is listed here.</EmptyRow>}
      </tbody>
    </table>
  );
}

/** Documents that were waited for and have come in. Opening one takes it off the list. */
export function Arrived({ requests }: { requests: PortalRequest[] | undefined }) {
  const qc = useQueryClient();
  const nav = useNavigate();
  const fresh = requests?.filter((r) => r.status === "ready" && !r.seen) ?? [];
  return <>{fresh.map((r) => (
    <div key={r.id} className="alert info row" role="status">
      <span className="grow">{r.source_label} for <b>{r.client.name}</b>, AY {r.ay}, has arrived.</span>
      <button className="btn sm" onClick={async () => {
        await api.patchPortalRequest(r.id, { seen: true });
        qc.invalidateQueries({ queryKey: ["portal-requests"] });
        if (r.import_id) nav(`/imports/${r.import_id}`);
      }}>Review it</button>
    </div>
  ))}</>;
}

export default function Imports() {
  const nav = useNavigate();
  const list = useQuery({ queryKey: ["imports"], queryFn: () => api.imports() });
  const clients = useQuery({ queryKey: ["clients", ""], queryFn: () => api.clients() });
  const waiting = useQuery({ queryKey: ["portal-requests"], queryFn: () => api.portalRequests() });
  const [clientId, setClientId] = useState("");
  const [password, setPassword] = useState("");

  return (
    <div className="stack" style={{ gap: 14 }}>
      <PageHead title="Imports" said="Bring in Form 16, 26AS, AIS and TIS. You check every figure before it goes into a return." />
      {list.error && <div className="alert err" role="alert">{errorText(list.error)}</div>}
      <Arrived requests={waiting.data?.requests} />
      <div className="card stack">
        <UploadBox multiple label="Choose files" clientId={clientId ? Number(clientId) : undefined} ay="2026-27" password={password} paste={PASTE}
                   hint="Form 16, Form 26AS, AIS and TIS, one or a whole batch. Each file is recognised by its contents and matched to a client by the PAN printed on it. Protected files open with the client's PAN and date of birth."
                   onDone={(done) => { if (done.length === 1) nav(`/imports/${done[0].id}`); }} />
        <div className="row">
          <label className="field grow"><span>Client (when the PAN is not in the file or its name)</span>
            <select className="select" value={clientId} onChange={(e) => setClientId(e.target.value)}>
              <option value="">Match by PAN</option>
              {clients.data?.map((c) => <option key={c.id} value={c.id}>{c.name} ({c.pan})</option>)}
            </select>
          </label>
          <label className="field grow"><span>Password (only if it is a different one)</span>
            <input className="input" type="password" autoComplete="off" value={password} onChange={(e) => setPassword(e.target.value)} />
          </label>
        </div>
      </div>
      <ImportTable rows={list.data} />
    </div>
  );
}
