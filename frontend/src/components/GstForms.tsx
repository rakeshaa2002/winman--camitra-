// The panel at the side that many screens use, and the instructions for the returns.
import { useQuery } from "@tanstack/react-query";
import { dmy, errorText } from "../format";
import { gst } from "../gstApi";
import { useEscape } from "./useEscape";

/** A panel at the side. Esc, F12 and a click beside it close it. */
export function SidePanel({ title, note, wide, onClose, foot, children }: { title: string; note?: string; wide?: boolean; onClose: () => void; foot?: React.ReactNode; children: React.ReactNode }) {
  useEscape(onClose);
  return (
    <div className="overlay" onMouseDown={onClose}>
      <div className={`drawer${wide ? " full-drawer" : ""}`} role="dialog" aria-label={title} onMouseDown={(e) => e.stopPropagation()} onKeyDown={(e) => { if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); if (!e.repeat) onClose(); } }}>
        <div className="drawer-head"><h2 className="grow">{title} {note && <span className="muted small">{note}</span>}</h2><button className="btn ghost" autoFocus aria-label="Close" onClick={onClose}>✕</button></div>
        <div className="drawer-body stack" style={{ gap: 14 }}>{children}</div>
        {foot && <div className="drawer-foot">{foot}</div>}
      </div>
    </div>
  );
}

/** Due dates, what cannot be undone, and what belongs into each table. */
export function GstGuide({ reg, on, type, onClose }: { reg: number; on: string; type: string; onClose: () => void }) {
  const q = useQuery({ queryKey: ["gst-guide", reg, on, type], queryFn: () => gst.guide(reg, on, type) });
  const d = q.data;
  return (
    <SidePanel title="GSTR instructions" note={d?.period} onClose={onClose}>
      {q.error && <div className="alert err">{errorText(q.error)}</div>}
      {!d && !q.error && <div className="muted">Loading…</div>}
      {d && <><ul className="plain-list">{d.general.map((g) => <li key={g}>{g}</li>)}</ul>
        {d.forms.map((f) => <section key={`${f.form}${f.period}`} className="card stack guide" data-guide={f.form} style={{ padding: "12px 14px", gap: 8 }}>
          <div className="row"><h3 className="grow">{f.name} <span className="muted small">{f.period}</span></h3>{f.optional && <span className="badge">Optional</span>}{f.due_date && <span className="badge indigo">Due on {dmy(f.due_date)}</span>}</div>
          {f.about.map((a) => <div key={a}>{a}</div>)}
          {f.no_return_at && <div className="alert warn">Cannot be undone from this step on: <b>{f.no_return_at}</b>.{f.words.map((w) => <div key={w} className="small">{w}</div>)}</div>}
          {f.replaces && <div className="muted small">An upload replaces everything the portal has saved for this return. It is not added to it.</div>}
          {f.tables.length > 0 && <table className="list"><thead><tr><th>Table</th><th>No.</th><th>Note</th></tr></thead><tbody>{f.tables.map((t) => <tr key={t.label}><td>{t.label}</td><td className="muted nowrap">{t.ref}</td><td>{t.notes.map((n) => <div key={n}>{n}</div>)}</td></tr>)}</tbody></table>}
        </section>)}</>}
    </SidePanel>
  );
}
