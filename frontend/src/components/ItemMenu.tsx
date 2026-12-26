// "Select from the list…": opens with the rows that are not open in the sheet; a search looks through every row of the head.
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { MenuItem } from "../itemsApi";

const plain = (s: string) => s.toLowerCase().replace(/[-]/g, "");

export default function ItemMenu({ items, first, under, wrap, rowsOpen, onPick, onClose }: {
  items: MenuItem[]; first: string; /** id of the button it belongs to */ under: string; wrap: React.RefObject<HTMLDivElement | null>; /** the usual rows are shown in the sheet */ rowsOpen: boolean;
  onPick: (code: string) => void; onClose: (back: boolean) => void;
}) {
  const [q, setQ] = useState(first);
  const [on, setOn] = useState(0);
  const [top, setTop] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  const find = useRef<HTMLInputElement>(null);
  const words = plain(q).split(/\s+/).filter(Boolean);
  const pool = items.filter((d) => words.length || !(rowsOpen && d.open));
  const hits = pool.filter((d) => !d.gone && words.every((w) => plain(d.l).includes(w)));
  const at = Math.max(0, Math.min(on, hits.length - 1));

  useLayoutEffect(() => {
    const line = document.getElementById(under)?.closest<HTMLElement>(".r");
    if (line) setTop(line.offsetTop + line.offsetHeight + 2);
    find.current?.focus({ preventScroll: true });
  }, [under]);
  useLayoutEffect(() => { // the page grows for a list that opens at its foot
    const w = wrap.current, b = box.current;
    if (!w || !b || !top) return;
    w.style.minHeight = `${top + b.offsetHeight + 20}px`;
    b.scrollIntoView({ block: "nearest" });
    return () => { w.style.minHeight = ""; };
  }, [top, wrap]);
  useEffect(() => { box.current?.querySelector(".on")?.scrollIntoView({ block: "nearest" }); }, [at, q]);
  useEffect(() => {
    const away = (e: MouseEvent) => { const t = e.target as Element; if (!box.current?.contains(t) && !t.closest?.(`#${CSS.escape(under)}`)) onClose(false); };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  });

  const onKeyDown = (e: React.KeyboardEvent) => {
    e.stopPropagation();
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); setOn(at + (e.key === "ArrowDown" ? 1 : -1)); }
    else if (e.key === "Enter") { e.preventDefault(); if (hits[at]) onPick(hits[at].k); }
    else if (e.key === "Escape") { e.preventDefault(); onClose(true); }
    else if (e.key === "Tab") onClose(false);
  };
  return (
    <div className="menu" ref={box} style={{ top }} onKeyDown={onKeyDown}>
      <input ref={find} value={q} placeholder="Type to filter, ↓ to choose" aria-label="Type to filter" autoComplete="off" role="combobox" aria-expanded aria-controls="items-list"
        aria-activedescendant={hits[at] ? `o-${hits[at].k}` : undefined} onChange={(e) => { setQ(e.target.value); setOn(0); }} />
      <div className="items" id="items-list" role="listbox">
        {hits.map((d, i) => <button key={d.k} id={`o-${d.k}`} role="option" aria-selected={i === at} tabIndex={-1} className={i === at ? "on" : ""} onClick={() => onPick(d.k)}>{d.l}{d.tag && <span>{d.tag}</span>}</button>)}
        {!hits.length && <p>Nothing found. Try another word or section.</p>}
      </div>
      <p>{hits.length} of {pool.length} items{!words.length && pool.length < items.length && ". The usual rows are already open in the sheet"}</p>
    </div>
  );
}
