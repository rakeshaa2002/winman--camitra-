// What stands above every table of a return, always in the same order: back and again, Excel, delete, the table before and the
// one after, help. A table with customers or suppliers has a filter and the list of them as well.
import { useId, useRef } from "react";
import type { Column, Steps } from "../gstApi";

/** The name of a step as the server keeps it has the day as 2025-10-03. */
export const asSaid = (text: string) => text.replace(/\b(\d{4})-(\d\d)-(\d\d)\b/g, "$3-$2-$1");

/** The tables beside this one, as the return shows them. */
export interface Around { prev?: { key: string; label: string }; next?: { key: string; label: string }; go: (key: string) => void }

/** Ctrl+Z and Ctrl+Y belong to the field as long as something is half typed in it; after that they are Undo and Redo of the table. */
export function useBackKeys(back: (redo: boolean) => void, busy: () => boolean) {
  const was = useRef("");
  const text = (el: EventTarget) => (el instanceof HTMLInputElement && el.type !== "checkbox" || el instanceof HTMLTextAreaElement ? el.value : "");
  return {
    onFocusCapture: (e: React.FocusEvent) => { was.current = text(e.target); },
    /** true: it was one of the two, and it is done */
    key: (e: React.KeyboardEvent): boolean => {
      const k = e.key.toLowerCase();
      if (!(e.ctrlKey || e.metaKey) || e.altKey || (k !== "z" && k !== "y") || busy() || text(e.target) !== was.current) return false;
      e.preventDefault();
      if (!e.repeat) back(k === "y" || e.shiftKey);
      return true;
    },
  };
}

export default function GstToolbar({ steps, busy, onBack, excel, remove, around, help, open, onHelp, children }: {
  steps?: Steps; busy: boolean; onBack: (redo: boolean) => void; excel?: React.ReactNode; around?: Around;
  /** what the button Delete is about now, and what it does; nothing: no row is chosen */ remove?: { what: string; go: () => void } | null; help: React.ReactNode; open: boolean; onHelp: () => void; children?: React.ReactNode;
}) {
  const beside = (to: Around["prev"], text: string, key: string) => <button type="button" className="btn sm" disabled={!to} title={to ? `${to.label} (${key})` : "There is none"} onClick={() => around!.go(to!.key)}>{text}</button>;
  return (
    <div className="gst-tools" role="toolbar" aria-label="Table">
      <button type="button" className="btn sm" data-tool="undo" disabled={busy || !steps?.undo} title={steps?.undo ? `Undo: ${asSaid(steps.undo)} (Ctrl+Z)` : "Nothing to undo"} onClick={() => onBack(false)}>↶ Undo</button>
      <button type="button" className="btn sm" data-tool="redo" disabled={busy || !steps?.redo} title={steps?.redo ? `Do again: ${asSaid(steps.redo)} (Ctrl+Y)` : "Nothing to do again"} onClick={() => onBack(true)}>↷ Redo</button>
      {excel}
      {/* the row stays the one it is about: the button does not take the cursor away */}
      <button type="button" className="btn sm" data-tool="delete" disabled={busy || !remove} title={remove ? `Delete ${remove.what} (Ctrl+Del)` : "Click a row first, or tick several"} onMouseDown={(e) => e.preventDefault()} onClick={() => remove!.go()}>Delete</button>
      {children}
      <span className="grow" />
      {around && <>{beside(around.prev, "‹ Previous table", "Alt+Page Up")}{beside(around.next, "Next table ›", "Alt+Page Down")}</>}
      <button type="button" className="btn sm" data-tool="help" aria-expanded={open} title="What the columns mean, and the keys (F1)" onClick={onHelp}>Help</button>
      {open && <div className="gst-help" role="region" aria-label="Help">{help}</div>}
    </div>
  );
}

/** Which key does what, and what the columns mean that do not say it themselves. */
export function Help({ keys, columns = [], notes = [] }: { keys: [string, string][]; columns?: Column[]; notes?: string[] }) {
  const said = columns.filter((c, i) => c.hint && columns.findIndex((x) => x.label === c.label) === i);
  return <>
    <dl>{keys.map(([k, what]) => <div key={k}><dt><span className="kbd">{k}</span></dt><dd>{what}</dd></div>)}</dl>
    {said.length > 0 && <dl>{said.map((c) => <div key={c.name}><dt>{c.label}</dt><dd>{c.hint}</dd></div>)}</dl>}
    {notes.map((n) => <p key={n}>{n}</p>)}
  </>;
}

// ---------------------------------------------------------------- filter and party list

export interface Named { id: string; label: string; rows: number }
export interface Sought { text: string; party: string }
export const NOTHING: Sought = { text: "", party: "" };

/** Everybody a table has rows of, with how many: by GSTIN, or by name where there is none. */
export function partiesOf<R>(rows: R[], of: (row: R) => { gstin: string; name: string; doc: string | number }): Named[] {
  const found = new Map<string, { name: string; gstin: string; docs: Set<string | number> }>();
  for (const r of rows) {
    const p = of(r), id = p.gstin || p.name;
    if (!id) continue;
    const held = found.get(id) ?? { name: "", gstin: p.gstin, docs: new Set() };
    held.name ||= p.name;
    found.set(id, { ...held, docs: held.docs.add(p.doc) });
  }
  return [...found].map(([id, p]) => ({ id, label: [p.name, p.gstin].filter(Boolean).join(", "), rows: p.docs.size })).sort((a, b) => a.label.localeCompare(b.label));
}

/** "1,180" finds 1180.00, and a part of a name or a number is enough. */
export const matches = (values: unknown[], text: string) => {
  const t = text.trim().toLowerCase(), plain = t.replace(/,/g, "");
  return !t || values.some((v) => { const s = String(v ?? "").toLowerCase(); return s.includes(t) || (plain !== "" && s.includes(plain)); });
};

export function FilterBar({ sought, onSeek, parties, who, shown, all, children }: { sought: Sought; onSeek: (s: Sought) => void; parties: Named[]; who: string; shown: number; all: number; children?: React.ReactNode }) {
  const listed = useId();
  const on = sought.text.trim() !== "" || sought.party !== "";
  return (
    <div className="gst-filter" role="search">
      <input className="input" type="search" name="filter" aria-label="Filter the rows" placeholder="Filter: number, name, GSTIN, amount" value={sought.text} onChange={(e) => onSeek({ ...sought, text: e.target.value })}
             onKeyDown={(e) => { if (e.key === "Escape" && on) { e.preventDefault(); e.stopPropagation(); onSeek(NOTHING); } else if (e.key === "Enter") e.preventDefault(); }} />
      <select className="select" id={listed} name="party" aria-label={`${who} in this table`} value={parties.some((p) => p.id === sought.party) ? sought.party : ""} onChange={(e) => onSeek({ ...sought, party: e.target.value })}>
        <option value="">All {who.toLowerCase()} ({parties.length})</option>{parties.map((p) => <option key={p.id} value={p.id}>{p.label} ({p.rows})</option>)}</select>
      {children}
      {on && <><span className="muted small" role="status" data-shown>{shown} of {all} rows shown</span><button type="button" className="btn sm" onClick={() => onSeek(NOTHING)}>Show all</button></>}
    </div>
  );
}
