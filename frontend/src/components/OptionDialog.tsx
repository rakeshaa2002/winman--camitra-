// The form a regime rests on (10-IC, 10-IEA): recorded once, carried from year to year, because an option that cannot be
// withdrawn decides the rate of every later year.
import { useState } from "react";
import { api } from "../api";
import { errorText, today } from "../format";
import type { SheetPayload } from "../types";

export default function OptionDialog({ payload, onSheet, onClose }: { payload: SheetPayload; onSheet: (p: SheetPayload) => void; onClose: () => void }) {
  const c = payload.computation, { choices, option } = c.regime_option!;
  const [d, setD] = useState({
    regime: option?.regime ?? choices.find((x) => x.regime === c.filing_regime)?.regime ?? choices[0].regime, state: option?.state ?? "in_force", exercised_on: option?.exercised_on ?? "",
    ack_no: option?.ack_no ?? "", from_ay: option?.from_ay || c.ay, withdrawn_ay: option?.withdrawn_ay || c.ay,
  });
  const [error, setError] = useState("");
  const chosen = choices.find((x) => x.regime === d.regime)!;
  const run = async (fn: () => Promise<SheetPayload>) => {
    setError("");
    try { onSheet(await fn()); onClose(); } catch (e) { setError(errorText(e)); }
  };
  const save = (e: React.FormEvent) => {
    e.preventDefault();
    run(() => api.putRegimeOption(c.id, { ...d, exercised_on: d.exercised_on || null, withdrawn_ay: d.state === "withdrawn" ? d.withdrawn_ay : "" }));
  };
  return (
    <div className="overlay" onMouseDown={onClose}>
      <form className="modal" role="dialog" aria-label="Option on the regime" onSubmit={save} onMouseDown={(e) => e.stopPropagation()} onKeyDown={(e) => { if (e.key === "Escape") { e.preventDefault(); onClose(); } }}>
        <h2>Option on the regime</h2>
        <p className="muted small">{chosen.label} holds through Form {chosen.form}{chosen.business_only && ", with income from business or profession"}. {chosen.final ? "Once exercised it cannot be withdrawn, and it decides the rate of every later year." : "It holds for later years until it is withdrawn."} It goes along when the return is carried forward.</p>
        <fieldset className="plain grid-2" disabled={c.locked}>
          <label className="field"><span>Option for</span>
            <select className="select" name="regime" autoFocus value={d.regime} onChange={(e) => setD({ ...d, regime: e.target.value, state: "in_force" })}>{choices.map((x) => <option key={x.regime} value={x.regime}>{x.label} (Form {x.form})</option>)}</select></label>
          <label className="field"><span>First assessment year it holds for</span><input className="input" name="from_ay" required pattern="\d{4}-\d{2}" title="Like 2026-27" value={d.from_ay} onChange={(e) => setD({ ...d, from_ay: e.target.value })} /></label>
          <label className="field"><span>Form {chosen.form} filed on</span><input className="input" type="date" name="exercised_on" max={today()} value={d.exercised_on} onChange={(e) => setD({ ...d, exercised_on: e.target.value })} /></label>
          <label className="field"><span>Acknowledgement no. of the form</span><input className="input" name="ack_no" inputMode="numeric" value={d.ack_no} onChange={(e) => setD({ ...d, ack_no: e.target.value })} /></label>
          {!chosen.final && <label className="field"><span>Now</span>
            <select className="select" name="state" value={d.state} onChange={(e) => setD({ ...d, state: e.target.value as "in_force" | "withdrawn" })}><option value="in_force">In force</option><option value="withdrawn">Withdrawn</option></select></label>}
          {d.state === "withdrawn" && <label className="field"><span>Withdrawn for assessment year</span><input className="input" name="withdrawn_ay" required pattern="\d{4}-\d{2}" title="Like 2026-27" value={d.withdrawn_ay} onChange={(e) => setD({ ...d, withdrawn_ay: e.target.value })} /></label>}
        </fieldset>
        {error && <div className="alert err" role="alert" style={{ marginTop: 10 }}>{error}</div>}
        <div className="row" style={{ marginTop: 14 }}>
          {option && !c.locked && <button type="button" className="btn danger" onClick={() => { if (confirm("Take this option off the return?")) run(() => api.deleteRegimeOption(c.id)); }}>Remove</button>}
          <span className="grow" /><button type="button" className="btn" onClick={onClose}>Close</button>
          {!c.locked && <button className="btn primary">Save</button>}
        </div>
      </form>
    </div>
  );
}
