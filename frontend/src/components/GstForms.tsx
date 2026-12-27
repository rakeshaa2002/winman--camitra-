// The menu "Forms": everything that can be done with the returns of a GSTIN and a period, in the order it is done, and the
// forms that are filled in on the portal. Which items there are, and why one cannot be used now, comes from the server.
import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { dmy, errorText } from "../format";
import { gst, plainWhy } from "../gstApi";
import type { Go } from "../gstApi";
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

export default function GstForms({ reg, on, type, onGo, onClose }: { reg: number; on: string; type: string; onGo: (go: Go) => void; onClose: () => void }) {
  const q = useQuery({ queryKey: ["gst-menu", reg, on, type], queryFn: () => gst.menu(reg, on, type), staleTime: 0, gcTime: 0 });
  const [text, setText] = useState("");
  const box = useRef<HTMLInputElement>(null), list = useRef<HTMLDivElement>(null);
  const d = q.data, t = text.trim().toLowerCase().replace(/-/g, "");
  useEffect(() => { if (d) box.current?.focus(); }, [!d]); // eslint-disable-line react-hooks/exhaustive-deps
  const groups = (d?.groups ?? []).map((g) => ({ ...g, items: g.items.filter((i) => !t || `${g.label} ${i.label} ${i.hint}`.toLowerCase().replace(/-/g, "").includes(t)) })).filter((g) => g.items.length);
  /** Arrows go from item to item, over those that cannot be used too: their reason is read out. */
  const onKey = (e: React.KeyboardEvent) => {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    const all = [...(list.current?.querySelectorAll<HTMLElement>("button[data-item]") ?? [])], i = all.indexOf(document.activeElement as HTMLElement);
    (all[i + (e.key === "ArrowDown" ? 1 : -1)] ?? (e.key === "ArrowUp" ? box.current : null))?.focus();
  };
  return (
    <SidePanel title="Forms" note={d ? `${d.gstin}, ${d.period}` : ""} onClose={onClose}>
      {q.error && <div className="alert err">{errorText(q.error)}</div>}
      {!d && !q.error && <div className="muted">Loading…</div>}
      {d && <div onKeyDown={onKey} className="stack" style={{ gap: 14 }}>
        <input ref={box} className="input" aria-label="Find in the menu" placeholder="Find: upload, DRC-03, annual…" value={text} onChange={(e) => setText(e.target.value)}
               onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); list.current?.querySelector<HTMLElement>("button[data-item][aria-disabled=false]")?.click(); } }} />
        <div ref={list} className="forms-menu">
          {groups.map((g) => <section key={g.key} data-group={g.key}><h3>{g.label}</h3>{g.note && <div className="muted small">{g.note}</div>}
            {g.items.map((i) => <button key={i.key} type="button" data-item={i.key} aria-disabled={!i.enabled} onClick={() => i.enabled && onGo(i.go)}>
              <span className="row"><b className="grow">{i.label}</b>{i.badge && <span className={`badge${/open|pending|confirm/i.test(i.badge) ? " warn" : ""}`}>{i.badge}</span>}</span>
              {(i.why || i.hint) && <span className="muted small">{plainWhy(i.why) || i.hint}</span>}</button>)}</section>)}
          {!groups.length && <div className="muted">Nothing found.</div>}
        </div>
      </div>}
    </SidePanel>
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
