// The one drop-down used by every picker, on the sheet and inside schedules.
// Keyboard: typing filters, Up/Down moves, Enter selects, Esc closes. Nothing is highlighted until the user types or
// moves, so pressing Enter twice on a blank picker row can never add the first option by accident.
import { useEffect, useRef, useState } from "react";
import { sectionBeside } from "../format";
import type { PickerOption } from "../types";

/** A list with a count (`size`) is searched word by word, and hyphens do not matter: "80iac" finds 80-IAC. */
const plain = (text: string) => text.toLowerCase().replace(/-/g, "");
const matching = (options: PickerOption[], filter: string, size?: number) => {
  if (size !== undefined) {
    const words = plain(filter).split(/\s+/).filter(Boolean);
    return options.filter((o) => o.offered !== false && words.every((w) => plain(o.label).includes(w)));
  }
  const text = filter.trim().toLowerCase();
  return options.filter((o) => o.offered !== false && (!text || `${o.label} ${o.section ?? ""}`.toLowerCase().includes(text)));
};

/** The match to highlight while typing: one that starts with the text ("let-out" is not "Deemed let-out"), else the first. */
const best = (options: PickerOption[], filter: string, size?: number) => {
  if (size !== undefined) return 0;
  const text = filter.trim().toLowerCase();
  if (!text) return -1;
  return Math.max(0, matching(options, filter).findIndex((o) => o.label.toLowerCase().startsWith(text)));
};

export default function PickerMenu({ options, size, initial, onPick, onNew, onClose }: {
  options: PickerOption[]; /** the whole list in its own order, with the number of its items below it */ size?: number; initial: string; onPick: (o: PickerOption) => void; onClose: () => void;
  /** the last line offers to add what was typed to the list */ onNew?: (text: string) => void;
}) {
  const [filter, setFilter] = useState(initial);
  const [index, setIndex] = useState(() => best(options, initial, size));
  const [why, setWhy] = useState<PickerOption | null>(null);
  const popRef = useRef<HTMLDivElement>(null);
  const picked = useRef(false);
  const shown = matching(options, filter, size);
  const fresh = filter.trim().replace(/\s+/g, " ");
  const canAdd = !!onNew && fresh !== "" && !options.some((o) => o.label.toLowerCase() === fresh.toLowerCase());
  const last = shown.length - (canAdd ? 0 : 1);

  useEffect(() => { popRef.current?.scrollIntoView({ block: "nearest" }); }, []);
  useEffect(() => { popRef.current?.querySelector("li.active")?.scrollIntoView({ block: "nearest" }); }, [index]);

  const pick = (o: PickerOption | undefined) => {
    if (!o || picked.current) return;
    if (o.unavailable) { setWhy(o); return; }
    picked.current = true;
    onPick(o);
  };

  const onKeyDown = (e: React.KeyboardEvent) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") return;
    e.stopPropagation();
    if (e.key === "Escape" || e.key === "Tab") { e.preventDefault(); onClose(); }
    else if (e.key === "ArrowDown") { e.preventDefault(); setWhy(null); setIndex(Math.min(index + 1, last)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setWhy(null); setIndex(Math.max(index - 1, 0)); }
    else if (e.key === "Enter") { e.preventDefault(); if (e.repeat) return; if (canAdd && index === shown.length) onNew!(fresh); else pick(shown[index]); }
  };

  return (
    <div className={`picker-pop${size !== undefined ? " full-list" : ""}`} ref={popRef} onMouseDown={(e) => e.stopPropagation()} onDoubleClick={(e) => e.stopPropagation()}
         onKeyDown={onKeyDown}>
      <input className="input" style={{ width: "100%" }} autoFocus value={filter} placeholder="Type to filter, ↓ to choose"
             role="combobox" aria-expanded aria-label="Filter the options" onBlur={onClose}
             onChange={(e) => { setFilter(e.target.value); setIndex(best(options, e.target.value, size)); setWhy(null); }} />
      <ul role="listbox">
        {shown.map((o, i) => (
          <li key={o.key} role="option" aria-selected={i === index} className={`${i === index ? "active" : ""}${o.unavailable ? " na" : ""}`}
              onMouseDown={(e) => { e.preventDefault(); setIndex(i); pick(o); }}>
            <span className="grow">{o.label}{o.note && size === undefined && <span className="note">{o.note}</span>}</span>
            {size !== undefined && <span className="muted small beside">{o.note && `${o.note} `}…</span>}
            {size === undefined && sectionBeside(o.label, o.section) && <span className="muted small section">{o.section}</span>}
            {o.unavailable ? <span className="muted small">not in this version</span> : size === undefined && o.has_schedule && <span className="muted">…</span>}
          </li>
        ))}
        {canAdd && <li role="option" aria-selected={index === shown.length} className={`add-new${index === shown.length ? " active" : ""}`}
                       onMouseDown={(e) => { e.preventDefault(); onNew!(fresh); }}>Add "{fresh}" to the list…</li>}
        {shown.length === 0 && !canAdd && <li className="muted">{size === undefined ? "No match" : "Nothing found. Try another word or section."}</li>}
      </ul>
      {size !== undefined && <p className="muted small count">{shown.length} of {size} items</p>}
      {why && <div className="alert info" role="alert" style={{ marginTop: 6 }}><b>{why.label}</b>: {why.unavailable}</div>}
    </div>
  );
}
