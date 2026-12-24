// The one drop-down used by every picker, on the sheet and inside schedules.
// Keyboard: typing filters, Up/Down moves, Enter selects, Esc closes. Nothing is highlighted until the user types or
// moves, so pressing Enter twice on a blank picker row can never add the first option by accident.
import { useEffect, useRef, useState } from "react";
import { sectionBeside } from "../format";
import type { PickerOption } from "../types";

const matching = (options: PickerOption[], filter: string) => {
  const text = filter.trim().toLowerCase();
  return options.filter((o) => o.offered !== false && (!text || `${o.label} ${o.section ?? ""}`.toLowerCase().includes(text)));
};

/** The match to highlight while typing: one that starts with the text ("let-out" is not "Deemed let-out"), else the first. */
const best = (options: PickerOption[], filter: string) => {
  const text = filter.trim().toLowerCase();
  if (!text) return -1;
  return Math.max(0, matching(options, filter).findIndex((o) => o.label.toLowerCase().startsWith(text)));
};

export default function PickerMenu({ options, initial, onPick, onClose }: {
  options: PickerOption[]; initial: string; onPick: (o: PickerOption) => void; onClose: () => void;
}) {
  const [filter, setFilter] = useState(initial);
  const [index, setIndex] = useState(() => best(options, initial));
  const [why, setWhy] = useState<PickerOption | null>(null);
  const popRef = useRef<HTMLDivElement>(null);
  const picked = useRef(false);
  const shown = matching(options, filter);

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
    else if (e.key === "ArrowDown") { e.preventDefault(); setWhy(null); setIndex(Math.min(index + 1, shown.length - 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setWhy(null); setIndex(Math.max(index - 1, 0)); }
    else if (e.key === "Enter") { e.preventDefault(); if (!e.repeat) pick(shown[index]); }
  };

  return (
    <div className="picker-pop" ref={popRef} onMouseDown={(e) => e.stopPropagation()} onDoubleClick={(e) => e.stopPropagation()}
         onKeyDown={onKeyDown}>
      <input className="input" style={{ width: "100%" }} autoFocus value={filter} placeholder="Type to filter, ↓ to choose"
             role="combobox" aria-expanded aria-label="Filter the options" onBlur={onClose}
             onChange={(e) => { setFilter(e.target.value); setIndex(best(options, e.target.value)); setWhy(null); }} />
      <ul role="listbox">
        {shown.map((o, i) => (
          <li key={o.key} role="option" aria-selected={i === index} className={`${i === index ? "active" : ""}${o.unavailable ? " na" : ""}`}
              onMouseDown={(e) => { e.preventDefault(); setIndex(i); pick(o); }}>
            <span className="grow">{o.label}{o.note && <span className="note">{o.note}</span>}</span>
            {sectionBeside(o.label, o.section) && <span className="muted small section">{o.section}</span>}
            {o.unavailable ? <span className="muted small">not in this version</span> : o.has_schedule && <span className="muted">…</span>}
          </li>
        ))}
        {shown.length === 0 && <li className="muted">No match</li>}
      </ul>
      {why && <div className="alert info" role="alert" style={{ marginTop: 6 }}><b>{why.label}</b>: {why.unavailable}</div>}
    </div>
  );
}
