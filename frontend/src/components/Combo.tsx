// A text field with a list under it: type to narrow it down, arrows and Enter to choose. The list floats above the page, so
// a table that scrolls does not cut it off.
import { useMemo, useRef, useState } from "react";
import type { ListEntry } from "../gstApi";

export default function Combo({ text, entries, onText, onPick, onLeave, onAdd, addLabel, name, label, placeholder, autoFocus, searched, className = "" }: {
  /** the server has searched already: everything in `entries` fits */ searched?: boolean; className?: string;
  text: string; entries: ListEntry[]; onText: (t: string) => void; onPick: (e: ListEntry) => void; onLeave?: () => void; onAdd?: (typed: string) => void; addLabel?: string; name: string; label: string; placeholder?: string; autoFocus?: boolean;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [at, setAt] = useState<{ left: number; top: number; up: boolean } | null>(null);
  const [index, setIndex] = useState(-1);
  const found = useMemo(() => {
    const t = text.trim().toLowerCase();
    return searched ? entries : entries.filter((e) => !t || `${e.label} ${e.value} ${e.hsn ?? ""}`.toLowerCase().includes(t)).slice(0, 60);
  }, [entries, text, searched]);
  const last = found.length + (onAdd ? 0 : -1);

  const open = () => {
    const r = input.current!.getBoundingClientRect();
    const up = r.bottom > window.innerHeight - 240;
    setAt({ left: Math.min(r.left, window.innerWidth - 380), top: up ? window.innerHeight - r.top + 2 : r.bottom + 2, up });
  };
  const close = () => { setAt(null); setIndex(-1); };
  const choose = (i: number) => {
    close();
    if (i < found.length) onPick(found[i]); else onAdd?.(text.trim());
  };
  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown" && (at || e.altKey)) { e.preventDefault(); e.stopPropagation(); if (!at) open(); setIndex(Math.min(index + 1, last)); }
    else if (e.key === "ArrowUp" && at) { e.preventDefault(); e.stopPropagation(); setIndex(Math.max(index - 1, -1)); }
    else if (e.key === "Enter" && at && index >= 0 && index <= last) { e.preventDefault(); e.stopPropagation(); choose(index); }
    else if (e.key === "Escape" && at) { e.preventDefault(); e.stopPropagation(); close(); }
  };
  return (
    <>
      <input ref={input} className={className} name={name} aria-label={label} role="combobox" aria-expanded={!!at} aria-autocomplete="list" autoComplete="off" placeholder={placeholder} autoFocus={autoFocus} value={text}
             onFocus={open} onClick={() => !at && open()} onChange={(e) => { onText(e.target.value); setIndex(e.target.value.trim() ? 0 : -1); if (!at) open(); }} onKeyDown={onKey} onBlur={() => { close(); onLeave?.(); }} />
      {at && (found.length > 0 || onAdd) && (
        <ul className="combo" role="listbox" style={{ left: at.left, ...(at.up ? { bottom: at.top } : { top: at.top }) }} onMouseDown={(e) => e.preventDefault()}>
          {found.map((e, i) => (
            <li key={e.value} role="option" aria-selected={i === index} className={i === index ? "active" : ""} ref={(el) => { if (i === index) el?.scrollIntoView({ block: "nearest" }); }} onClick={() => choose(i)}>
              <span>{e.label}</span><span className="muted small">{e.note ?? (e.hsn ? `HSN ${e.hsn}, ${e.rate}%` : e.value)}</span>
            </li>
          ))}
          {onAdd && <li role="option" aria-selected={index === found.length} className={`add${index === found.length ? " active" : ""}`} onClick={() => choose(found.length)}>{addLabel}</li>}
        </ul>
      )}
    </>
  );
}
