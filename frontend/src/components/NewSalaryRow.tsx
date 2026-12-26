// "Add to list" of the salary form: a name that is not on the lists is kept for the whole firm. The group decides how
// the return shows it, so it is asked for and never guessed. Such a row is fully taxable.
import { useState } from "react";
import { api } from "../api";
import { errorText } from "../format";
import type { PickerOption } from "../types";

const GROUPS = [["17(1)", "Salary u/s 17(1)"], ["17(2)", "Perquisites u/s 17(2)"], ["17(3)", "Profit in lieu of salary u/s 17(3)"]];

export default function NewSalaryRow({ compId, name: typed, onAdded, onClose }: {
  compId: number; name: string; onAdded: (slot: string, option: PickerOption) => void; onClose: () => void;
}) {
  const [name, setName] = useState(typed);
  const [group, setGroup] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const add = async () => {
    if (busy) return;
    setBusy(true); setError("");
    try { const r = await api.addSalaryName(compId, name, group); onAdded(r.slot, r.option); }
    catch (e) { setError(errorText(e)); setBusy(false); }
  };
  return (
    <div className="overlay" onMouseDown={(e) => { e.stopPropagation(); onClose(); }}>
      <div className="modal stack new-row" role="dialog" aria-label="Add a row to the list" onMouseDown={(e) => e.stopPropagation()}
           onKeyDown={(e) => { e.stopPropagation(); if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); onClose(); } }}>
        <h2>Add a row to the list</h2>
        <p className="muted small">Your firm finds it on this list in every return from now on. The amount is fully taxable: nothing in it is exempt.</p>
        <form className="stack" onSubmit={(e) => { e.preventDefault(); add(); }}>
          <label className="field"><span>Name of the row</span><input className="input" autoFocus maxLength={80} value={name} onChange={(e) => setName(e.target.value)} /></label>
          <fieldset><legend>Group</legend>
            {GROUPS.map(([v, l]) => <label key={v} className="row small"><input type="radio" name="group" value={v} checked={group === v} onChange={() => setGroup(v)} />{l}</label>)}
          </fieldset>
          {error && <div className="alert err" role="alert">{error}</div>}
          <div className="row" style={{ justifyContent: "flex-end" }}>
            <button type="button" className="btn" onClick={onClose}>Cancel</button>
            <button type="submit" className="btn primary" disabled={busy}>Add to list</button>
          </div>
        </form>
      </div>
    </div>
  );
}
