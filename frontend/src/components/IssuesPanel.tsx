import { useState } from "react";
import { inr } from "../format";
import type { ErrorAction, Place, SheetPayload, User } from "../types";
import Checks, { heldBackBy } from "./Checks";

export default function IssuesPanel({ payload, me, onSheet, onGo, onAct, onAis }: {
  payload: SheetPayload; me: User | undefined; onSheet: (p: SheetPayload) => void; onGo: (at: Place) => void; onAct: (a: ErrorAction) => Promise<void>; onAis: () => void;
}) {
  const comp = payload.computation;
  const holding = heldBackBy(payload);
  const [tab, setTab] = useState<"errors" | "warnings">(payload.checks.errors.length ? "errors" : "warnings");
  const [wide, setWide] = useState(false);
  const rc = payload.regime_comparison;
  const regimeName = (code: string) => (comp.regimes.find((r) => r.code === code)?.label ?? code).replace(/ \(.*\)$/, "");
  const lists = (big: boolean) => <Checks payload={payload} me={me} onSheet={onSheet} tab={tab} onTab={setTab} wide={big} onGo={(at) => { setWide(false); onGo(at); }}
                                          onAct={(a) => { if (!a.fix) setWide(false); return onAct(a); }} />;
  const tax = (amount: string, closed: string) => (closed ? <span className="badge warn" title={closed}>not available now</span> : <>{inr(amount)}</>);

  return (
    <div className="side">
      {rc && (
        <div className="card" style={{ padding: "10px 12px" }}>
          <h3 style={{ marginBottom: 6 }}>Regime comparison (net tax liability)</h3>
          <div className="row"><span className="grow">{regimeName(rc.this)} (filing)</span><b className="num">{tax(rc.this_tax, rc.this_closed)}</b></div>
          <div className="row"><span className="grow">{regimeName(rc.other)}</span><span className="num">{tax(rc.other_tax, rc.other_closed)}</span></div>
          {(rc.this_closed || rc.other_closed) && <div className="small" style={{ marginTop: 4 }}>{rc.this_closed || rc.other_closed}</div>}
          <div className="muted small" style={{ marginTop: 4 }}>Both worked out by the server from the same figures; the CA chooses the regime.</div>
        </div>
      )}
      <div className="card stack" style={{ padding: "10px 12px", gap: 8 }}>
        <div className="row"><h3 className="grow">{comp.status === "filed" ? "As it was filed" : "Before filing"}</h3>
          {comp.status !== "filed" && (holding ? <span className="badge err">e-return held back by {holding}</span> 
            : comp.itr_form === "ITR-1" ? <span className="badge ok">nothing holds it back</span> : <span className="badge">{comp.itr_form} file is not made here</span>)}</div>
        <div className="row"><button className="btn sm" onClick={() => setWide(true)}>Open the lists in full</button><button className="btn sm" onClick={onAis}>Compare with the AIS</button></div>
        {lists(false)}
      </div>
      <div className="card stack" style={{ padding: "10px 12px", gap: 6 }}>
        <h3>List of documents</h3>
        {payload.documents.length === 0 && <div className="muted small">No document attached yet.</div>}
        {payload.documents.map((d) => (
          <div key={d.id} className="small">
            <b>{d.type_label}</b> · {d.name}
            <div className="muted">{d.rows.map((r) => r.label).join("; ")}</div>
          </div>
        ))}
      </div>
      {wide && (
        <div className="overlay" onMouseDown={() => setWide(false)}>
          <div className="drawer wide-drawer" role="dialog" aria-label="Errors and warnings" onMouseDown={(e) => e.stopPropagation()} onKeyDown={(e) => { if (e.key === "Escape") setWide(false); }}>
            <div className="drawer-head"><h2 className="grow">Errors and warnings</h2><button className="btn ghost" autoFocus aria-label="Close" onClick={() => setWide(false)}>✕</button></div>
            <div className="drawer-body">{lists(true)}</div>
            <div className="drawer-foot"><span className="grow muted small">Click a line, or press Enter on it, to go where it is entered.</span><button className="btn" onClick={() => setWide(false)}>Close</button></div>
          </div>
        </div>
      )}
    </div>
  );
}
