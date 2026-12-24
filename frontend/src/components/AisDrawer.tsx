// AIS against the computation. Every figure and remark comes from the server; the preparer reads, goes to the row, or
// records why less income is declared than the AIS shows. Without that reason the e-return is held back.
import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import { dmy, errorText, inr } from "../format";
import type { AisIncome, AisLine, SheetPayload } from "../types";
import UploadBox from "./UploadBox";

export default function AisDrawer({ payload, onClose, onSheet, onLocate }: {
  payload: SheetPayload; onClose: () => void; onSheet: (p: SheetPayload) => void; onLocate: (nodeKey: string) => void;
}) {
  const comp = payload.computation;
  const qc = useQueryClient();
  const nav = useNavigate();
  const key = ["ais", comp.id];
  const q = useQuery({ queryKey: key, queryFn: () => api.ais(comp.id), gcTime: 0, staleTime: 0 });
  const [open, setOpen] = useState<string | null>(null); // the category whose lines are shown
  const [again, setAgain] = useState(false);
  const [error, setError] = useState("");
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => { const t = setTimeout(() => ref.current?.focus(), 0); return () => clearTimeout(t); }, []);
  const found = q.data?.comparison;

  const record = async (x: AisIncome, reason: string) => {
    setError("");
    try {
      onSheet(await api.acknowledge(comp.id, x.issue_id!, reason));
      await qc.invalidateQueries({ queryKey: key });
      return true;
    } catch (e) { setError(errorText(e)); return false; }
  };
  const go = (x: AisIncome) => { onClose(); onLocate(x.node_key); };

  return (
    <div className="overlay" onMouseDown={onClose}>
      <div className="drawer" ref={ref} tabIndex={-1} role="dialog" aria-label="AIS comparison" onMouseDown={(e) => e.stopPropagation()}
           onKeyDown={(e) => { if (e.key === "Escape") { e.preventDefault(); onClose(); } }}>
        <div className="drawer-head">
          <h2 className="grow">AIS compared with the computation</h2>
          {found && <span className="badge indigo" title={`Imported on ${dmy(found.imported_at)} by ${found.imported_by || "-"}`}>AIS downloaded on {dmy(found.as_of)}</span>}
          {found && !comp.locked && <button className="btn sm" onClick={() => setAgain((v) => !v)}>Import a newer AIS</button>}
          <button className="btn ghost" onClick={onClose} aria-label="Close">✕</button>
        </div>
        <div className="drawer-body stack" style={{ gap: 14 }}>
          {q.isLoading && <div className="muted">Loading…</div>}
          {(error || q.error) && <div className="alert err">{error || errorText(q.error)}</div>}
          {q.data && (!found || again) && (
            <div className="stack">
              {!found && <div className="alert info">No AIS has been imported for {comp.client.name}, AY {comp.ay}.</div>}
              <UploadBox clientId={comp.client.id} ay={comp.ay} kind="AIS" label="Choose the AIS file (PDF, JSON or CSV)" onDone={(done) => { if (done.length === 1) nav(`/imports/${done[0].id}`); }} />
            </div>
          )}
          {found && <>
            {q.data!.held_back > 0 && <div className="alert warn">The e-return is held back: {q.data!.held_back} income {q.data!.held_back === 1 ? "category is" : "categories are"} lower here than on the AIS.
              Correct the computation, or record the reason below.</div>}
            <table className="list ais">
              <thead><tr><th>Income</th><th className="num">AIS</th><th className="num">Computation</th><th className="num">Shortfall</th><th>Remarks</th></tr></thead>
              {found.income.map((x) => (
                <tbody key={x.category} className={x.shortfall ? "short" : ""}>
                  <tr onDoubleClick={() => go(x)} title="Double-click to go to the row on the sheet">
                    <td><button className="crumb" aria-expanded={open === x.category} onClick={() => setOpen(open === x.category ? null : x.category)}>{open === x.category ? "▾" : "▸"} {x.label}</button>
                      <div className="muted small">Compared with: {x.compared_with}</div></td>
                    <td className="num">{inr(x.ais)}</td><td className="num">{inr(x.computation)}</td>
                    <td className="num shortfall">{inr(x.shortfall)}</td>
                    <td>{x.remarks.map((r) => <div key={r} className="small">{r}</div>)}
                      {x.reason && <div className="small"><span className="badge ok">reason recorded</span> {x.reason.text} <span className="muted">({x.reason.by})</span></div>}
                      {x.shortfall && <button className="btn sm ghost" onClick={() => go(x)}>Go to the row</button>}
                      {!x.shortfall && x.remarks.length === 0 && <span className="muted small">Nothing to do</span>}</td>
                  </tr>
                  {x.shortfall && x.issue_id && !x.reason && !comp.locked && <tr><td colSpan={5}><Reason onSave={(text) => record(x, text)} label={x.label} /></td></tr>}
                  {open === x.category && <Lines lines={x.lines} />}
                </tbody>
              ))}
              {found.income.length === 0 && <tbody><tr><td colSpan={5} className="muted">The AIS shows no income.</td></tr></tbody>}
            </table>
            {found.other.length > 0 && (
              <table className="list ais">
                <thead><tr><th>Other details (not income, shown for context)</th><th className="num">AIS</th><th>Remarks</th></tr></thead>
                {found.other.map((x) => (
                  <tbody key={x.category}>
                    <tr>
                      <td><button className="crumb" aria-expanded={open === x.category} onClick={() => setOpen(open === x.category ? null : x.category)}>{open === x.category ? "▾" : "▸"} {x.label}</button></td>
                      <td className="num">{inr(x.ais)}</td><td className="small">{x.remarks.join(" ")}</td>
                    </tr>
                    {open === x.category && <Lines lines={x.lines} />}
                  </tbody>
                ))}
              </table>
            )}
          </>}
          {q.data && (
            <details>
              <summary>Which AIS category is compared with which row</summary>
              <table className="list" style={{ marginTop: 8 }}>
                <thead><tr><th>AIS category</th><th>Information codes</th><th>Compared with</th></tr></thead>
                <tbody>{q.data.mapping.map((m) => <tr key={m.category}><td>{m.category}</td><td className="small">{m.codes}</td><td className={m.section === "other" ? "muted" : ""}>{m.compared_with}</td></tr>)}</tbody>
              </table>
            </details>
          )}
        </div>
        <div className="drawer-foot">
          <span className="grow muted small">Declaring more than the AIS is not a shortfall. Double-click a line to go to its row. <span className="kbd">Esc</span> close</span>
          <button className="btn" onClick={onClose}>Close</button>
        </div>
      </div>
    </div>
  );
}

function Lines({ lines }: { lines: AisLine[] }) {
  return <>{lines.map((l, i) => (
    <tr key={i} className="ais-line">
      <td colSpan={2}>{l.source || l.description}<div className="muted">{[l.code, l.source ? l.description : ""].filter(Boolean).join(" · ")}</div></td>
      <td className="num" colSpan={2}>{inr(l.amount)}</td><td className="muted">{l.counted ? "" : "same income reported twice: not counted again"}</td>
    </tr>
  ))}</>;
}

function Reason({ label, onSave }: { label: string; onSave: (text: string) => Promise<boolean> }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const save = async () => { setBusy(true); if (await onSave(text)) setText(""); setBusy(false); };
  return (
    <div className="row">
      <input className="input grow" value={text} aria-label={`Reason: ${label}`} placeholder="Why is less declared than the AIS shows? (e.g. joint account, the other holder declares it)"
             onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && text.trim() && !busy) save(); }} />
      <button className="btn sm" disabled={!text.trim() || busy} onClick={save}>Record the reason</button>
    </div>
  );
}
