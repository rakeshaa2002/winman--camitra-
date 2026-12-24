// The two lists between a finished computation and the e-return.
//   Errors    the portal would refuse the file; they hold the e-return back until they are corrected.
//   Warnings  questions. Each is dismissed by itself, by a named person with a reason, and stays in the list struck through.
//             There is no way to dismiss them all at once.
// Every line leads to the place where the figure or the answer is entered. In the side panel the lists are short; `wide`
// shows every column.
import { useState } from "react";
import { api, openFile } from "../api";
import { errorText } from "../format";
import type { ErrorAction, Issue, Place, ReturnError, SheetPayload, User } from "../types";

/** Income on the AIS that is missing here: holds the e-return back until the reason is recorded. */
const HOLDS_BACK = "AIS001";
/** A figure typed over a computed one: only a reviewer clears it. */
const REVIEWER_CLEARS = "OVR001";

export const heldBackBy = (p: SheetPayload) => p.checks.errors.length + p.checks.warnings.filter((w) => w.code === HOLDS_BACK && !w.acknowledged).length;

type Tab = "errors" | "warnings";

/** What a button beside an error does. */
type Act = (a: ErrorAction) => Promise<void>;

export default function Checks({ payload, me, onSheet, onGo, onAct, tab, onTab, wide }: {
  payload: SheetPayload; me: User | undefined; onSheet: (p: SheetPayload) => void; onGo: (at: Place) => void; onAct: Act; tab: Tab; onTab: (t: Tab) => void; wide?: boolean;
}) {
  const comp = payload.computation;
  const { errors, warnings, notes } = payload.checks;
  const open = warnings.filter((w) => !w.acknowledged), dismissed = warnings.filter((w) => w.acknowledged);
  const [msg, setMsg] = useState("");
  const say = (e: unknown) => setMsg(errorText(e));
  const request = async (i: Issue) => {
    try {
      await api.requestDocument(comp.id, { validation_result_id: i.id });
      setMsg(`Request for ${i.document_type?.replace(/_/g, " ").toLowerCase()} recorded.`);
      onSheet(await api.sheet(comp.id));
    } catch (e) { say(e); }
  };
  const dismiss = async (i: Issue, reason: string) => onSheet(await api.acknowledge(comp.id, i.id, reason));
  const line = (i: Issue) => <Warning key={i.id} i={i} me={me} filed={comp.status === "filed"} onGo={onGo} onDismiss={(r) => dismiss(i, r)} onRequest={() => request(i)} />;

  return (
    <div className="stack checks" style={{ gap: 8 }}>
      <div className="row">
        <div className="tabs grow" role="tablist">
          {([["errors", `Errors (${errors.length})`], ["warnings", `Warnings (${open.length})`]] as const).map(([t, label]) => (
            <button key={t} role="tab" id={`tab-${t}${wide ? "-w" : ""}`} aria-selected={tab === t} className={`tab ${t}${tab === t ? " on" : ""}`} onClick={() => onTab(t)}>{label}</button>
          ))}
        </div>
        <button className="btn sm" title={`Save the ${tab} as a file for Excel`} disabled={!(tab === "errors" ? errors : warnings).length}
                onClick={() => openFile(`/computations/${comp.id}/checks.csv?list=${tab}`, `${tab}-${comp.client.pan}-${comp.ay}.csv`).catch(say)}>Export</button>
      </div>
      {msg && <div className="alert info" role="status">{msg}</div>}
      <div role="tabpanel" aria-labelledby={`tab-${tab}${wide ? "-w" : ""}`} className="stack" style={{ gap: 6 }}>
        {tab === "errors" ? <>
          {errors.length === 0 ? <div className="muted small">{comp.itr_form === "ITR-1" ? "Nothing the portal would refuse." : `No errors on the sheet. The e-return of ${comp.itr_form} is not made here, so it cannot be checked field by field.`}</div>
            : <div className="muted small">The portal would refuse the return. No e-return is made until these are corrected.</div>}
          {wide ? <ErrorTable errors={errors} onGo={onGo} onAct={onAct} /> : errors.map((e, n) => {
            const line = <>
              <span className="row"><b className="grow">{e.item}{e.serial && <span className="muted"> · no. {e.serial}</span>}</b></span>
              {e.description && <span className="muted small">{e.description}</span>}
              <span>{e.error}{e.value && <span className="muted"> ({e.value})</span>}</span>
            </>;
            return e.actions.length === 0 ? <button key={n} className="issue error go" title={e.path} disabled={!e.place} onClick={() => e.place && onGo(e.place)}>{line}</button> : (
              <div key={n} className="issue error">
                {e.place ? <button className="go-line stacked" title={e.path} onClick={() => onGo(e.place!)}>{line}</button> : <span className="go-line stacked" title={e.path}>{line}</span>}
                <ErrorButtons actions={e.actions} onAct={onAct} />
              </div>
            );
          })}
        </> : <>
          {warnings.length === 0 && <div className="muted small">No questions open.</div>}
          {open.map(line)}
          {dismissed.length > 0 && <div className="muted small" style={{ marginTop: 4 }}>Dismissed ({dismissed.length})</div>}
          {dismissed.map(line)}
        </>}
      </div>
      {notes.length > 0 && (
        <details>
          <summary className="small muted">For information ({notes.length})</summary>
          <div className="stack" style={{ gap: 6, marginTop: 6 }}>{notes.map(line)}</div>
        </details>
      )}
    </div>
  );
}

/** The ways to put an error right. */
function ErrorButtons({ actions, onAct }: { actions: ErrorAction[]; onAct: Act }) {
  const [busy, setBusy] = useState(false);
  const press = async (a: ErrorAction) => { setBusy(true); try { await onAct(a); } finally { setBusy(false); } };
  return <div className="fixes">{actions.map((a) => <button key={a.label} className="btn sm" disabled={busy} onClick={() => press(a)}>{a.label}</button>)}</div>;
}

function ErrorTable({ errors, onGo, onAct }: { errors: ReturnError[]; onGo: (at: Place) => void; onAct: Act }) {
  if (!errors.length) return null;
  return (
    <table className="list errors-table">
      <thead><tr><th>Path</th><th>Item</th><th>Description</th><th>Sl. No. of repetitive items</th><th>Error</th><th>Existing Value</th></tr></thead>
      <tbody>
        {errors.map((e, n) => (
          <tr key={n} className={e.place ? "clickable" : ""} tabIndex={e.place ? 0 : undefined} onClick={() => e.place && onGo(e.place)}
              onKeyDown={(k) => { if (k.key === "Enter" && e.place && k.target === k.currentTarget) { k.preventDefault(); onGo(e.place); } }}>
            <td className="path">{e.path.split(">").map((p, i) => <span key={i}>{i > 0 && ">"}<wbr />{p}</span>)}</td>
            <td>{e.item}</td><td>{e.description}</td><td>{e.serial}</td><td className="what">{e.error}{e.actions.length > 0 && <div onClick={(x) => x.stopPropagation()}><ErrorButtons actions={e.actions} onAct={onAct} /></div>}</td><td>{e.value}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Warning({ i, me, filed, onGo, onDismiss, onRequest }: {
  i: Issue; me: User | undefined; filed: boolean; onGo: (at: Place) => void; onDismiss: (reason: string) => Promise<void>; onRequest: () => void;
}) {
  const [asking, setAsking] = useState(false);
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const info = i.severity === "info";
  const mine = i.code !== REVIEWER_CLEARS || !!me?.can_approve;
  const send = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!reason.trim()) { setError("Write why this is acceptable. The reviewer reads it."); return; }
    try { await onDismiss(reason.trim()); setAsking(false); } catch (x) { setError(errorText(x)); }
  };
  return (
    <div className={`issue ${i.severity}${i.acknowledged ? " dismissed" : ""}`}>
      {i.affected.length ? <button className="go-line" title={`Go to ${i.affected[0].label.replace("{n}", "")}`} onClick={() => onGo(i.affected[0])}>{i.message}</button> : <span>{i.message}</span>}
      <div className="row small" style={{ flexWrap: "wrap", gap: 4 }}>
        <span className="code">{i.code}</span>
        {i.code === HOLDS_BACK && !i.acknowledged && <span className="badge err">holds the e-return back</span>}
        {i.pending_requests.length > 0 && <span className="badge">requested</span>}
        {i.affected.slice(1, 3).map((a, n) => <button key={n} className="btn sm ghost" onClick={() => onGo(a)}>{a.label.replace("{n}", "")}</button>)}
        {!info && !i.acknowledged && !filed && !asking && (mine
          ? <button className="btn sm" onClick={() => setAsking(true)}>{i.code === HOLDS_BACK ? "Record the reason" : "Dismiss…"}</button>
          : <span className="muted">a reviewer clears this</span>)}
        {i.document_type && !i.acknowledged && i.pending_requests.length === 0 && !filed && <button className="btn sm" onClick={onRequest}>Request document</button>}
      </div>
      {i.acknowledged && <div className="why small">Dismissed by <b>{i.acknowledged_by}</b>: {i.acknowledgement_note}</div>}
      {asking && (
        <form className="stack" style={{ gap: 4, marginTop: 6 }} onSubmit={send} onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); setAsking(false); } }}>
          <textarea className="input" rows={2} autoFocus aria-label="Reason" placeholder={i.code === HOLDS_BACK ? "Why is less declared than the AIS shows?" : "Why is this acceptable?"}
                    value={reason} onChange={(e) => setReason(e.target.value)} />
          {error && <div className="info-error small" role="alert">{error}</div>}
          <div className="row"><button className="btn sm primary">Dismiss with this reason</button><button type="button" className="btn sm" onClick={() => setAsking(false)}>Cancel</button></div>
        </form>
      )}
    </div>
  );
}
