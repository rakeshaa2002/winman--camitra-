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

/** Two questions, each from its own row of the return: which filed tables are amended, and which tables are shown. */
export function SchedulePicker({ form, part, onSave, onClose }: { form: FormLine; part: "amend" | "items"; onSave: (keys: string[]) => Promise<unknown>; onClose: () => void }) {
  const all = form.choice ?? [];
  const [on, setOn] = useState(() => new Set(all.filter((c) => c.on).map((c) => c.key)));
  const sending = useSending(() => onSave(all.filter((c) => on.has(c.key)).map((c) => c.key)));
  const flip = (key: string) => setOn((s) => { const n = new Set(s); if (!n.delete(key)) n.add(key); return n; });
  const plain = all.filter((c) => !c.group), groups = [...new Set(all.map((c) => c.group ?? "").filter(Boolean))];
  const tick = (c: (typeof all)[number]) => (
    <label key={c.key} className="group-switch"><input type="checkbox" name={c.key} checked={on.has(c.key)} disabled={c.has_data} onChange={() => flip(c.key)} /><span className="grow">{c.label}{c.has_data && <span className="muted small"> ({c.group ? "has amendments" : "has rows"}, so it stays)</span>}</span><span className="muted small">{c.ref}</span></label>
  );
  return (
    <Dialog title={part === "amend" ? `${form.name}, ${form.period}: amendments` : `Items of ${form.name}`} action={part === "amend" ? "Save" : "Show these"} wide onClose={onClose} {...sending}>
      {part === "amend" && groups.map((g) => <fieldset key={g} className="amend-ticks stack" style={{ gap: 6 }}>
        <legend><b>{g}</b></legend>
        <div className="muted small">Ticking a table shows two more columns at the end of it, for what is amended. A row with them filled in is an amendment.</div>
        <div className="schedule-choice">{all.filter((c) => c.group === g).map(tick)}</div>
      </fieldset>)}
      {part === "items" && <><div className="row"><button type="button" className="btn sm" autoFocus onClick={() => setOn((s) => new Set([...s, ...plain.map((c) => c.key)]))}>Select All</button><button type="button" className="btn sm" onClick={() => setOn((s) => new Set(all.filter((c) => c.has_data || (c.group && s.has(c.key))).map((c) => c.key)))}>Select None</button>
        <span className="muted small">The next return starts with the same ones.</span></div>
      <div className="schedule-choice">{plain.map(tick)}</div></>}
    </Dialog>
  );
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
