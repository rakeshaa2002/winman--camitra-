// The list that opens under a cell (or over it, where there is no room). Typing filters, the arrows move, Enter or Tab takes.
import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type RefObject } from "react";

export const same = (a: string, b: string) => a.trim().replace(/\s+/g, " ").toLowerCase() === b.trim().replace(/\s+/g, " ").toLowerCase();

export interface Drop { open: boolean; /** the entry that stands out, or "" */ chosen: () => string; show: () => void; hide: () => void; typed: (text: string) => void; /** true: the key was for the list */ key: (e: KeyboardEvent) => boolean; box: React.JSX.Element | null }

export function useDrop(anchor: RefObject<HTMLElement | null>, items: string[], value: string, onTake: (text: string) => void): Drop {
  const [open, setOpen] = useState(false);
  const [filter, setFilter] = useState("");
  const [at, setAt] = useState(0);
  const now = filter ? items.filter((x) => x.toLowerCase().includes(filter.toLowerCase())) : items;
  const hide = () => { setOpen(false); setFilter(""); };
  const show = () => { setFilter(""); setAt(Math.max(0, items.findIndex((x) => same(x, value)))); setOpen(true); };
  return {
    open, hide, show,
    chosen: () => (open ? now[at] ?? "" : ""),
    typed: (text) => { setFilter(text); setAt(0); setOpen(true); },
    key: (e) => {
      if (e.key === "F4" || (e.altKey && e.key === "ArrowDown")) { e.preventDefault(); if (open) hide(); else show(); return true; }
      if (!open) return false;
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); setAt((i) => Math.min(Math.max(i + (e.key === "ArrowDown" ? 1 : -1), 0), now.length - 1)); return true; }
      if (e.key === "PageDown" || e.key === "PageUp") { e.preventDefault(); setAt((i) => Math.min(Math.max(i + (e.key === "PageDown" ? 15 : -15), 0), now.length - 1)); return true; }
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); hide(); return true; }
      return false;
    },
    box: open ? <DropBox anchor={anchor} items={now} at={at} onTake={(x) => { hide(); onTake(x); }} onAway={hide} /> : null,
  };
}

function DropBox({ anchor, items, at, onTake, onAway }: { anchor: RefObject<HTMLElement | null>; items: string[]; at: number; onTake: (x: string) => void; onAway: () => void }) {
  const box = useRef<HTMLDivElement>(null);
  const [place, setPlace] = useState<{ left: number; top: number; minWidth: number } | null>(null);
  useLayoutEffect(() => {
    const a = anchor.current?.getBoundingClientRect(), b = box.current;
    if (!a || !b) return;
    const h = Math.min(b.scrollHeight + 2, 266), w = Math.max(b.offsetWidth, a.width);
    setPlace({ minWidth: a.width, left: Math.max(4, Math.min(a.left, window.innerWidth - w - 6)), top: a.bottom + h > window.innerHeight - 6 ? Math.max(4, a.top - h) : a.bottom });
  }, [items.length]); // eslint-disable-line react-hooks/exhaustive-deps
  useLayoutEffect(() => { box.current?.querySelector(".tw-on")?.scrollIntoView({ block: "nearest" }); }, [at, items.length]);
  useEffect(() => {
    const away = (e: MouseEvent) => { const t = e.target as Node; if (!box.current?.contains(t) && !anchor.current?.contains(t)) onAway(); };
    window.addEventListener("mousedown", away);
    return () => window.removeEventListener("mousedown", away);
  });
  return (
    <div ref={box} className="tw-dd" role="listbox" style={place ?? { left: 0, top: 0, visibility: "hidden" }} onMouseDown={(e) => e.preventDefault()}>
      {items.length ? items.map((x, i) => <div key={`${i}${x}`} role="option" aria-selected={i === at} className={i === at ? "tw-on" : ""} onMouseDown={(e) => { e.preventDefault(); onTake(x); }}>{x}</div>) : <p>Not in the list</p>}
    </div>
  );
}

/** A box with a list, for the selection line and for windows. */
export function Combo({ value, items, width, label, placeholder, onPick, inputRef, disabled }: { value: string; items: string[]; width?: number; label: string; placeholder?: string; onPick: (text: string, index: number) => void; inputRef?: RefObject<HTMLInputElement | null>; disabled?: boolean }) {
  const own = useRef<HTMLInputElement>(null), input = inputRef ?? own, box = useRef<HTMLSpanElement>(null);
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  const take = (x: string) => { setText(x); onPick(x, items.indexOf(x)); };
  const drop = useDrop(box, items, value, take);
  return (
    <span className="tw-combo" ref={box} style={width ? { width } : undefined}>
      <input ref={input} aria-label={label} placeholder={placeholder} value={text} autoComplete="off" disabled={disabled} title={text}
        onFocus={(e) => e.currentTarget.select()} onChange={(e) => { setText(e.target.value); drop.typed(e.target.value); }}
        onBlur={() => { drop.hide(); setText(value); }}
        onKeyDown={(e) => { if (drop.key(e)) return; if (e.key === "Enter") { e.preventDefault(); const x = drop.chosen() || items.find((i) => same(i, text)); if (x) { drop.hide(); take(x); } } }} />
      <button type="button" tabIndex={-1} aria-label={`${label}: open the list`} disabled={disabled} onMouseDown={(e) => { e.preventDefault(); input.current?.focus(); if (drop.open) drop.hide(); else drop.show(); }}>▼</button>
      {drop.box}
    </span>
  );
}
