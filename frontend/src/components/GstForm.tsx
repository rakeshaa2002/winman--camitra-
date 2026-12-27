// A schedule with fixed rows: the summary return, its credit and set-off, the statement of a composition taxpayer.
import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { dmy, errorText, inr } from "../format";
import { gst } from "../gstApi";
import type { FixedForm, FormExcel } from "../gstApi";
import FixedRows from "./FixedRows";
import { Adjustments } from "./GstAnnual";
import GstExcel from "./GstExcel";
import GstToolbar, { Help, asSaid, useBackKeys } from "./GstToolbar";
import type { Around } from "./GstToolbar";

const PAID_LATE = ["SET", "CMP"]; // where the day of payment decides the interest

const KEYS: [string, string][] = [["Enter", "save the figure, on to the next one"], ["↑ ↓", "the same column, another row"], ["Ctrl+Z", "undo what you did last in this table"], ["Ctrl+Y", "do it again"], ["Alt+Page Up / Page Down", "the table before, the table after"], ["F1", "this help"], ["F12 or Esc", "close"]];
const HOW = ["A blue figure is worked out. A figure can be typed over it; left blank it is worked out again.", "Where a row has 'Change…', its figures are worked out and are changed only with a reason. The reason is kept in the change log.", "Undo takes back what you did yourself in this table, step by step, for a day.", "Excel: grey cells are worked out or come from the portal and are not read back. A blank cell changes nothing; 0 enters a zero."];

export default function GstForm({ ret, formKey, around, onClose, onChanged, onGo }: { ret: number; formKey: string; /** the tables beside it */ around?: Around; onClose: () => void; onChanged: () => void; onGo?: (to: string) => void }) {
  const qc = useQueryClient();
  const key = ["gst-form", ret, formKey];
  const q = useQuery({ queryKey: key, queryFn: () => gst.form(ret, formKey), gcTime: 0, staleTime: 0, refetchOnWindowFocus: false });
  const f = q.data;
  const box = useRef<HTMLDivElement>(null);
  const [error, setError] = useState<{ key: string; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [adjusting, setAdjusting] = useState("");
  const [help, setHelp] = useState(false);
  const [told, setTold] = useState("");
  const [aim, setAim] = useState(""); // the figure the cursor was on last: the one the button Delete is about
  const [sheet, setSheet] = useState<{ file: File; found: FormExcel } | null>(null); // an Excel file that was read, before it goes in
  const line = useRef<Promise<boolean>>(Promise.resolve(true));
  useEffect(() => { const t = setTimeout(() => { if (!box.current?.contains(document.activeElement) || document.activeElement === box.current) (box.current?.querySelector<HTMLElement>("input[data-col]") ?? box.current)?.focus(); }, 0); return () => clearTimeout(t); }, [!f]);

  const run = (what: string, call: () => Promise<unknown>) => {
    const next = line.current.then(async () => {
      setBusy(true);
      try {
        const now = await call() as FixedForm | undefined;
        if (now?.blocks) qc.setQueryData(key, now); else await qc.refetchQueries({ queryKey: key });
        setError(null); onChanged();
        return true;
      } catch (e) { setError({ key: what, text: errorText(e) }); return false; } finally { setBusy(false); }
    });
    line.current = next;
    return next;
  };
  const settled = async () => { (document.activeElement as HTMLElement | null)?.blur?.(); await new Promise((done) => setTimeout(done, 0)); return line.current; }; // a field that is still open is saved first
  const back = async (redo: boolean) => {
    await settled();
    await run("", async () => { const x = await gst.undo(ret, formKey, redo); setTold(`${redo ? "Done again" : "Undone"}: ${asSaid(x.said)}.`); });
    box.current?.focus();
  };
  const keys = useBackKeys(back, () => busy);
  const own = f?.blocks.flatMap((b) => b.rows.flatMap((r) => Object.entries(r.cells).map(([name, c]) => ({ c, what: `${inr(c.value) || "0"} in "${r.label}", ${b.columns.find((x) => x.name === name)?.label ?? name}` })))).find((x) => x.c.key === aim && x.c.editable && (x.c.typed_over || (x.c.value !== null && !x.c.worked_out && !x.c.converted)));
  const take = async () => { const s = sheet!; if (await run("", async () => { const done = await gst.formFromExcel(ret, formKey, s.file, true); setTold(`Taken from Excel: ${done.changes.length} figure${done.changes.length === 1 ? "" : "s"}. Undo takes them all back.`); })) setSheet(null); };
  const close = async (then: () => void = onClose) => {
    (document.activeElement as HTMLElement | null)?.blur?.();
    await new Promise((done) => setTimeout(done, 0));
    if (!(await line.current)) { line.current = Promise.resolve(true); box.current?.focus(); return; }
    then();
  };
  const elsewhere = error && error.key !== "change" && !f?.blocks.some((b) => b.rows.some((r) => Object.values(r.cells).some((c) => c.key === error.key)));
  const beside = around && { ...around, go: (to: string) => { close(() => around.go(to)); } };
  return (
    <div className="overlay" onMouseDown={() => close()}>
      <div className="drawer wide-drawer" onFocusCapture={(e) => { keys.onFocusCapture(e); const k = (e.target as HTMLElement).dataset.key; if (k) setAim(k); }} ref={box} tabIndex={-1} role="dialog" aria-label={f?.label ?? "Schedule"} onMouseDown={(e) => e.stopPropagation()}
           onKeyDown={(e) => {
             if (keys.key(e)) return;
             if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); if (!e.repeat) { if (sheet) setSheet(null); else if (help && e.key === "Escape") setHelp(false); else close(); } }
             else if (e.key === "F1") { e.preventDefault(); setHelp((x) => !x); }
             else if (e.altKey && (e.key === "PageUp" || e.key === "PageDown")) { const to = e.key === "PageUp" ? around?.prev : around?.next; e.preventDefault(); if (to && !e.repeat) beside!.go(to.key); }
             else if (e.key === "F11") e.preventDefault(); }}>
        <div className="drawer-head">
          <h2 className="grow">{f?.label ?? "Schedule"} {f && <span className="muted small">Table {f.ref} · {f.period}</span>}</h2>
          <span className={`saving${busy ? " on" : ""}`} role="status">{busy ? "Saving…" : ""}</span>
          <button className="btn ghost" onClick={() => close()} aria-label="Close">✕</button>
        </div>
        {f && <GstToolbar steps={f.steps} busy={busy} onBack={back} around={beside} open={help} onHelp={() => setHelp(!help)}
                          excel={<GstExcel reg={0} form={f.form} on="" table={formKey} what={f.label} locked={!!f.lock} onError={(text) => setError(text ? { key: "", text } : null)} onExport={(data) => gst.formExcel(ret, formKey, data)}
                                           onImport={async (file) => { await settled(); setTold(""); setSheet({ file, found: await gst.formFromExcel(ret, formKey, file, false) }); }} />}
                          remove={own && !f.lock ? { what: own.what, go: async () => { await settled(); await run(own.c.key!, () => gst.figure(ret, formKey, own.c.key!, null)); } } : null}
                          help={<Help keys={KEYS} columns={f.blocks.flatMap((b) => b.columns)} notes={HOW} />} />}
        <div className="drawer-body stack" style={{ gap: 14 }}>
          {q.isLoading && <div className="muted">Loading…</div>}
          {q.error && !f && <div className="alert err">{errorText(q.error)}</div>}
          {f?.lock && <div className="alert info">{f.lock.reason}</div>}
          {told && <div className="alert info row" role="status"><span className="grow">{told}</span><button className="btn ghost sm" aria-label="Close this message" onClick={() => setTold("")}>✕</button></div>}
          {sheet && <FromExcel name={sheet.file.name} of={sheet.found} busy={busy} onTake={take} onClose={() => setSheet(null)} />}
          {f?.filled && <div className="muted small" data-filled>{f.filled}</div>}
          {f?.autofill && <YesNo label={f.autofill.label} on={f.autofill.on} disabled={!!f.lock || (!f.autofill.available && !f.autofill.on)} why={f.autofill.why} onChange={(on) => run("autofill", () => gst.options(ret, { autofill: on }))} />}
          {f && PAID_LATE.includes(formKey) && !f.nil && <div className="row pay-day">
            <label className="field"><span>Payment on</span><input className="input" type="date" name="pay_on" disabled={!!f.lock} key={f.pay_on ?? ""} defaultValue={f.pay_on ?? ""} onBlur={(e) => { if (e.target.value !== (f.pay_on ?? "")) run("pay_on", () => gst.options(ret, { pay_on: e.target.value || null })); }} /></label>
            <span className="muted small">{f.due_date ? `Due on ${dmy(f.due_date)}. ` : ""}Interest runs from the day after the due date to this day. Left blank: to today, once the due date is over.</span></div>}
          {elsewhere && <div className="alert err" role="alert">{error!.text}</div>}
          {f?.way && <div className="yes-no" data-way={f.way.value}><span>How the additions and deductions are entered</span>
            <select className="select" aria-label="How the additions and deductions are entered" value={f.way.value} disabled={!!f.lock} onChange={(e) => { const v = e.target.value; run("way", () => gst.turnoverWay(ret, v)); }}>{f.way.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select>
            <span className="muted small">Kept for the next GSTR-9C of the firm. A row that has a figure stays in sight.</span></div>}
          {f && <FixedRows blocks={f.blocks} error={error} onText={(k, text) => run(k, () => gst.putText(ret, k, text))} onGo={(to, row) => (to === "adjust" ? setAdjusting(adjusting === row ? "" : row) : onGo?.(to))} onPut={(k, v) => run(k, () => gst.figure(ret, formKey, k, v))} onChange={(values, reason) => run("change", () => gst.changeFigures(ret, formKey, values, reason))} onPortal={(k, what) => run(k, () => gst.cell(ret, k, what))} />}
          {adjusting && <Adjustments key={adjusting} ret={ret} group={adjusting} onClose={() => setAdjusting("")} onChanged={() => { qc.refetchQueries({ queryKey: key }); onChanged(); }} />}
          {f && f.hidden.length > 0 && <ul className="statement-notes">{f.hidden.map((h) => <li key={h.key}>{h.label} {h.value_label}, so its column is hidden ({h.scope_label}).</li>)}</ul>}
        </div>
        <div className="drawer-foot">
          <div className="help-keys grow"><span><span className="kbd">Enter</span> save, next</span><span><span className="kbd">↑ ↓</span> other row</span><span>blank or ↺: back to what is worked out</span><span><span className="kbd">F12</span> or <span className="kbd">Esc</span> close</span>
            {f?.blocks.some((b) => b.rows.some((r) => Object.values(r.cells).some((c) => c.portal))) && <span><i className="swatch portal" /> worked out by the portal</span>}</div>
          <button className="btn" onClick={() => close()}>Close</button>
        </div>
      </div>
    </div>
  );
}

/** What a file would change, figure by figure. Nothing is typed in before it is said so. */
function FromExcel({ name, of, busy, onTake, onClose }: { name: string; of: FormExcel; busy: boolean; onTake: () => void; onClose: () => void }) {
  const n = of.changes.length;
  return (
    <section className="card stack" data-from-excel aria-label="Figures of the Excel file" style={{ padding: 12 }}>
      <b>{name}: {n ? `${n} figure${n === 1 ? "" : "s"} would change` : "nothing in it differs from what is here"}</b>
      {of.left > 0 && <div className="muted small">{of.left} other figure{of.left === 1 ? "" : "s"} of the file cannot be typed here, because {of.left === 1 ? "it is" : "they are"} worked out or come from the portal. {of.left === 1 ? "It is" : "They are"} left out.</div>}
      {n > 0 && <table className="statement"><thead><tr><th>Row</th><th>Column</th><th className="num">Now</th><th className="num">From the file</th></tr></thead>
        <tbody>{of.changes.map((c) => <tr key={c.key}><td>{c.row}</td><td>{c.column}</td><td className="num">{inr(c.old)}</td><td className="num"><b>{inr(c.new) || "0"}</b></td></tr>)}</tbody></table>}
      <div className="row">{n > 0 && <button className="btn sm primary" autoFocus disabled={busy} onClick={onTake}>Enter these figures</button>}<button className="btn sm" autoFocus={!n} onClick={onClose}>{n ? "Cancel" : "Close"}</button></div>
    </section>
  );
}

export function YesNo({ label, on, disabled, why, onChange, children }: { label: string; on: boolean; disabled?: boolean; why?: string; onChange: (on: boolean) => void; children?: React.ReactNode }) {
  return (
    <div className="yes-no">
      <span>{label}</span>
      <select className="select" aria-label={label} value={on ? "yes" : "no"} disabled={disabled} onChange={(e) => onChange(e.target.value === "yes")}><option value="no">No</option><option value="yes">Yes</option></select>
      {children}{why && <span className="muted small">{why}</span>}
    </div>
  );
}
