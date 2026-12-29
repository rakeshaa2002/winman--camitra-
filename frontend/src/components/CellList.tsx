// The dropdown in a cell of a GST table. The arrow shows because the cell is the active one; a click on it, F4 or Alt+Down
// opens the list right under the cell, or above it where there is no room below. Typing narrows it down, the arrows move,
// Enter or Tab takes the line, Esc closes it and leaves the cell as it was. The order is the order of the list: nothing is sorted.
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { ListEntry } from "../gstApi";

const LINE = 26, LINES = 16; // about sixteen lines are in sight, the rest scrolls

const low = (s: string | number) => String(s).toLowerCase();
/** What is left of a list after something was typed. A part of a word is enough; what stands beside the name counts too. */
export const narrowed = (entries: ListEntry[], typed: string) => { const t = typed.trim().toLowerCase(); return t ? entries.filter((e) => `${low(e.label)} ${low(e.note ?? "")}`.includes(t)) : entries; };
/** The line that is meant: the same text, else the first that begins with it, else the first. */
const meant = (found: ListEntry[], typed: string) => { const t = typed.trim().toLowerCase(); if (!t || !found.length) return -1; const same = found.findIndex((e) => low(e.label) === t); return same >= 0 ? same : Math.max(0, found.findIndex((e) => low(e.label).startsWith(t))); };

/** The same dropdown for one answer: what is typed and not in the list is gone when the cell is left. */
export function CellPick({ name, label, options, value, disabled, blank = "", onPick }: { name: string; label: string; options: { value: string; label: string }[]; value: string; disabled?: boolean; /** what stands there while nothing is chosen */ blank?: string; onPick: (v: string) => void }) {
  const [typed, setTyped] = useState<string | null>(null);
  return <span className="cell-pick" onBlur={() => setTyped(null)}><CellList name={name} label={label} text={options.find((o) => o.value === value)?.label ?? blank} typed={typed} entries={options} readOnly={disabled} onText={setTyped} onTake={(e) => { setTyped(null); if (String(e.value) !== value) onPick(String(e.value)); }} /></span>;
}

export default function CellList({ name, label, text, typed, entries, searched, bad, readOnly, addLabel, className = "", startOpen, onText, onTake, onAdd }: {
  name: string; label: string; /** what the cell holds */ text: string; /** what was typed over it, or nothing */ typed: string | null; entries: ListEntry[]; /** the server narrowed the list down already */ searched?: boolean;
  bad?: boolean; readOnly?: boolean; className?: string; /** the list is there as soon as the cell is */ startOpen?: boolean; onText: (t: string | null) => void; /** go: which way the cursor goes afterwards */ onTake: (e: ListEntry, go: -1 | 0 | 1) => void; onAdd?: () => void; addLabel?: string;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [open, setOpen] = useState(false);
  const [index, setIndex] = useState(-1);
  const [place, setPlace] = useState<{ left: number; top?: number; bottom?: number; width: number; max: number } | null>(null);
  const found = useMemo(() => (typed === null || searched ? entries : narrowed(entries, typed)), [entries, typed, searched]);
  const height = (found.length + (onAdd ? 1 : 0)) * LINE + 8;

  const look = () => {
    const cell = (input.current?.closest("td") ?? input.current)?.getBoundingClientRect();
    if (!cell) return;
    const want = Math.min(height, LINES * LINE + 8), below = window.innerHeight - cell.bottom - 6, above = cell.top - 6, up = below < want && above > below;
    setPlace({ left: Math.max(4, Math.min(cell.left, window.innerWidth - Math.max(cell.width, 180) - 8)), width: cell.width, max: Math.min(want, up ? above : below), ...(up ? { bottom: window.innerHeight - cell.top } : { top: cell.bottom }) });
  };
  useLayoutEffect(() => { if (open) look(); }, [open, height]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!open) return;
    const again = (e: Event) => { if (!(e.target instanceof Element && e.target.closest(".cell-list"))) look(); };
    document.addEventListener("scroll", again, true); window.addEventListener("resize", again);
    return () => { document.removeEventListener("scroll", again, true); window.removeEventListener("resize", again); };
  }, [open, height]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (open && typed !== null) setIndex(meant(found, typed)); }, [found]); // eslint-disable-line react-hooks/exhaustive-deps

  const show = () => { if (readOnly) return; setIndex(found.findIndex((e) => e.label === text)); setOpen(true); };
  useEffect(() => { if (startOpen && !readOnly) { setIndex(typed === null ? found.findIndex((e) => e.label === text) : meant(found, typed)); setOpen(true); } }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const close = () => { setOpen(false); setIndex(-1); };
  const take = (i: number, go: -1 | 0 | 1) => { close(); onTake(found[i], go); };
  const onKey = (e: React.KeyboardEvent) => {
    const mine = () => { e.preventDefault(); e.stopPropagation(); };
    if (e.key === "F4" || (e.key === "ArrowDown" && e.altKey)) { mine(); if (open) close(); else show(); }
    else if (!open) return;
    else if (e.key === "ArrowDown") { mine(); setIndex(Math.min(index + 1, found.length - 1)); }
    else if (e.key === "ArrowUp") { mine(); setIndex(Math.max(index - 1, 0)); }
    else if (e.key === "Escape") { mine(); close(); onText(null); }
    else if ((e.key === "Enter" || e.key === "Tab") && found[index]) { mine(); take(index, e.shiftKey ? -1 : 1); }
  };
  return (
    <span className="list-cell">
      <input ref={input} className={className} name={name} aria-label={label} role="combobox" aria-expanded={open} aria-autocomplete="list" aria-invalid={bad || undefined} autoComplete="off" spellCheck={false} readOnly={readOnly} value={typed ?? text}
             onChange={(e) => { onText(e.target.value); setIndex(meant(narrowed(entries, e.target.value), e.target.value)); setOpen(true); }} onKeyDown={onKey} onBlur={close} />
      {!readOnly && <button type="button" className="cell-arrow" tabIndex={-1} aria-label={`List of ${label}`} title="Open the list (F4)" onMouseDown={(e) => { e.preventDefault(); e.stopPropagation(); input.current?.focus(); if (open) close(); else show(); }}>▾</button>}
      {open && place && (found.length > 0 || onAdd) && (
        <ul className="cell-list" role="listbox" aria-label={label} style={{ left: place.left, top: place.top, bottom: place.bottom, minWidth: place.width, maxHeight: place.max }} onMouseDown={(e) => { e.preventDefault(); e.stopPropagation(); }}>
          {found.map((e, i) => (
            <li key={`${e.value}`} role="option" aria-selected={i === index} className={i === index ? "active" : ""} ref={(el) => { if (i === index) el?.scrollIntoView({ block: "nearest" }); }} onClick={() => take(i, 0)}>
              <span>{e.label}</span>{e.note && <span className="muted small">{e.note}</span>}
            </li>
          ))}
          {onAdd && <li role="option" aria-selected={false} className="add" onClick={() => { close(); onAdd(); }}><span>{addLabel}</span><span className="muted small">F3</span></li>}
        </ul>
      )}
    </span>
  );
}
