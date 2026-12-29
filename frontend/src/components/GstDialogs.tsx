// The small windows of the GST return screen: which schedules to show, recording that a return was filed, and taking that back.
import { useState } from "react";
import { errorText, today } from "../format";
import type { FormLine } from "../gstApi";

function Dialog({ title, onClose, onSubmit, children, action, busy, error, wide }: {
  title: string; onClose: () => void; onSubmit: () => void; children: React.ReactNode; action: string; busy: boolean; error: string; wide?: boolean;
}) {
  return (
    <div className="overlay" onMouseDown={onClose}>
      <form className={`modal stack${wide ? "" : " small-modal"}`} style={{ gap: 12, ...(wide ? { width: "min(620px, 94vw)" } : {}) }} role="dialog" aria-label={title} onSubmit={(e) => { e.preventDefault(); onSubmit(); }} onMouseDown={(e) => e.stopPropagation()}
            onKeyDown={(e) => { e.stopPropagation(); if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); onClose(); } }}>
        <h2>{title}</h2>
        {children}
        {error && <div className="alert err" role="alert">{error}</div>}
        <div className="row"><span className="grow" /><button type="button" className="btn" onClick={onClose}>Cancel</button><button className="btn primary" disabled={busy}>{action}</button></div>
      </form>
    </div>
  );
}

/** Runs what the button does; the window stays open with the reason if it was refused. */
function useSending(call: () => Promise<unknown>) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const run = async () => {
    setBusy(true); setError("");
    try { await call(); } catch (e) { setError(errorText(e)); setBusy(false); }
  };
  return { busy, error, onSubmit: run };
}

export function FiledDialog({ form, onSave, onClose }: { form: FormLine; onSave: (day: string, arn: string) => Promise<unknown>; onClose: () => void }) {
  const [day, setDay] = useState(today());
  const [arn, setArn] = useState("");
  const sending = useSending(() => onSave(day, arn));
  return (
    <Dialog title={`${form.name} ${form.period}: record as filed`} action={form.compared?.length ? "Record as filed all the same" : "Record as filed"} onClose={onClose} {...sending}>
      {form.compared?.map((w) => <div key={w.notice} className={`alert ${w.level === "error" ? "err" : "warn"}`} role="alert">{w.text}</div>)}
      <div className="muted small">For a return that was filed on the portal. It is locked here from then on.</div>
      <div className="grid-2">
        <label className="field"><span>Filed on</span><input className="input" type="date" name="filed_on" required max={today()} value={day} onChange={(e) => setDay(e.target.value)} /></label>
        <label className="field"><span>Acknowledgement No. (ARN)</span><input className="input" name="arn" autoFocus maxLength={20} style={{ textTransform: "uppercase" }} value={arn} onChange={(e) => setArn(e.target.value)} /></label>
      </div>
    </Dialog>
  );
}

export function NotFiledDialog({ form, onSave, onClose }: { form: FormLine; onSave: (reason: string) => Promise<unknown>; onClose: () => void }) {
  const [reason, setReason] = useState("");
  const sending = useSending(() => onSave(reason));
  return (
    <Dialog title={`${form.name} ${form.period}: not filed after all`} action="Open it again" onClose={onClose} {...sending}>
      <label className="field"><span>Reason. It is kept in the history</span><input className="input" name="reason" autoFocus required value={reason} onChange={(e) => setReason(e.target.value)} /></label>
    </Dialog>
  );
}
