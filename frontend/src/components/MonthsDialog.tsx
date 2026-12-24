// "These are different months": the salary of one employer stands in two places, and here somebody says which months each of
// them covers. A month belongs to one entry. Those of the monthly table are the months it has figures for: they are changed there.
import { useState } from "react";
import { errorText, inr } from "../format";
import type { MonthsAsked } from "../types";

const MONTHS = ["Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec", "Jan", "Feb", "Mar"];

export default function MonthsDialog({ asked, onSave, onClose }: {
  asked: MonthsAsked; onSave: (months: Record<string, number[]>) => Promise<void>; onClose: () => void;
}) {
  const [months, setMonths] = useState<Record<string, number[]>>(() => Object.fromEntries(asked.routes.map((r) => [r.row_id, r.months])));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const fixed = new Set(asked.routes.filter((r) => r.fixed).flatMap((r) => r.months));
  const table = asked.routes.find((r) => r.fixed);
  const tick = (row: number, m: number, on: boolean) => setMonths((all) => Object.fromEntries(asked.routes.map((r) => [r.row_id,
    r.fixed ? all[r.row_id] : r.row_id === row && on ? [...all[r.row_id], m] : all[r.row_id].filter((x) => x !== m)])));
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setError("");
    try { await onSave(months); } catch (x) { setError(errorText(x)); setBusy(false); }
  };
  return (
    <div className="overlay" onMouseDown={onClose}>
      <form className="modal" role="dialog" aria-label="Which months does each entry cover?" onSubmit={save} onMouseDown={(e) => e.stopPropagation()}
            onKeyDown={(e) => { if (e.key === "Escape") { e.preventDefault(); onClose(); } }}>
        <h2 style={{ marginBottom: 4 }}>Which months does each entry cover?</h2>
        <p className="muted small" style={{ margin: "0 0 10px" }}>{asked.employer}. Tick the months of each entry. A month can stand in one of them only.</p>
        <table className="sched-table months">
          <thead><tr><th>Entry</th>{MONTHS.map((m) => <th key={m}>{m}</th>)}</tr></thead>
          <tbody>
            {asked.routes.map((r, i) => (
              <tr key={r.row_id}>
                <td>{r.label}<div className="muted small">Rs {inr(r.amount)}{r.fixed && " · the months that have a figure in the table"}</div></td>
                {MONTHS.map((m, n) => (
                  <td key={m}><input type="checkbox" aria-label={`${r.label}: ${m}`} checked={months[r.row_id].includes(n)} disabled={r.fixed || fixed.has(n)} autoFocus={i === 0 && n === 0}
                                     onChange={(e) => tick(r.row_id, n, e.target.checked)} /></td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        {table && fixed.size === MONTHS.length && <div className="alert info" style={{ marginTop: 10 }}>'{table.label}' has a figure in all twelve months, so no month is left for the other entry. Clear the months that belong to it in the table first.</div>}
        {error && <div className="alert err" role="alert" style={{ marginTop: 10 }}>{error}</div>}
        <div className="row" style={{ marginTop: 12, justifyContent: "flex-end" }}>
          <button type="button" className="btn" onClick={onClose}>Cancel</button><button className="btn primary" disabled={busy}>Save the months</button>
        </div>
      </form>
    </div>
  );
}
