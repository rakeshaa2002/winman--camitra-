// The menus of the TDS workspace. With one open, the mouse over the next name opens that one; a sub menu opens to the side where there is room.
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { MenuEntry } from "../tdsWorkApi";

export type OnAct = (act: string, entry: MenuEntry, trail: string[]) => void;

/** One menu at a place on the screen, with everything below it. */
export function Pop({ entries, x, y, besides, trail = [], onAct, onClose, depth = 0 }: {
  entries: MenuEntry[]; x: number; y: number; /** the width of the menu this one hangs on, to open to its left */ besides?: number; trail?: string[]; onAct: OnAct; onClose: () => void; depth?: number;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [place, setPlace] = useState<{ left: number; top: number } | null>(null);
  const [below, setBelow] = useState<{ at: number; x: number; y: number; w: number } | null>(null);
  useLayoutEffect(() => {
    const b = box.current;
    if (!b) return;
    const w = b.offsetWidth, h = b.offsetHeight, over = x + w > window.innerWidth - 4;
    setPlace({ left: over ? Math.max(4, besides !== undefined ? x - w - besides + 4 : window.innerWidth - w - 4) : x, top: Math.max(4, Math.min(y, window.innerHeight - h - 4)) });
  }, [x, y, besides, entries]);
  useEffect(() => { if (depth === 0) box.current?.focus({ preventScroll: true }); }, [depth, entries]);
  const show = (i: number, el: HTMLElement) => { const r = el.getBoundingClientRect(); setBelow({ at: i, x: r.right - 2, y: r.top - 4, w: box.current?.offsetWidth ?? 0 }); };
  const move = (by: number) => {
    const all = [...(box.current?.querySelectorAll<HTMLButtonElement>(":scope > button:not(:disabled)") ?? [])], i = all.indexOf(document.activeElement as HTMLButtonElement);
    all[(i + by + all.length) % all.length]?.focus();
  };
  const keys = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); e.stopPropagation(); move(e.key === "ArrowDown" ? 1 : -1); }
    else if (e.key === "ArrowRight" && document.activeElement?.getAttribute("aria-haspopup")) { e.stopPropagation(); (document.activeElement as HTMLElement).click(); }
    else if (e.key === "ArrowLeft" && depth) { e.stopPropagation(); onClose(); }
    else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); onClose(); }
  };
  const child = below && entries[below.at]?.below;
  return <>
    <div ref={box} className="tw-pop" role="menu" tabIndex={-1} style={place ?? { left: 0, top: 0, visibility: "hidden" }} onKeyDown={keys}>
      {entries.map((e, i) => e.line ? <hr key={i} /> : (
        <button key={i} type="button" role="menuitem" className={`${e.indent ? `tw-ind${e.indent}` : ""} ${below?.at === i ? "tw-on" : ""}`} disabled={!!e.off} title={e.off || undefined} aria-haspopup={e.below ? "menu" : undefined}
          onMouseEnter={(ev) => (e.below && !e.off ? show(i, ev.currentTarget) : setBelow(null))}
          onClick={(ev) => { if (e.below) show(i, ev.currentTarget); else { onAct(e.act ?? "", e, [...trail, e.label]); } }}>
          {e.label}{e.key ? <u>{e.key}</u> : e.below ? <u>▸</u> : null}</button>))}
    </div>
    {child && below && <Pop key={below.at} entries={child} x={below.x} y={below.y} besides={below.w} trail={[...trail, entries[below.at].label]} onAct={onAct} onClose={() => setBelow(null)} depth={depth + 1} />}
  </>;
}

const ICONS: Record<string, React.JSX.Element> = {
  new: <><path d="M3.5 1.5h6l3 3v10h-9z" /><path d="M9.5 1.5v3h3" /></>,
  open: <><path d="M1.5 13.5v-10h4l1.5 2h6v2" /><path d="M1.5 13.5l2.5-6h11l-2.5 6z" /></>,
  save: <><path d="M2 2h10l2 2v10H2z" /><path d="M5 2v4h6V2M4.5 14V9h7v5" /></>,
  excel: <><rect x="1.5" y="2.5" width="13" height="11" /><path d="M1.5 6h13M1.5 9.5h13M6 2.5v11" /></>,
  lockOpen: <><rect x="3" y="7" width="10" height="7" /><path d="M5 7V4.5a3 3 0 0 1 5.8-1" /></>,
  lockShut: <><rect x="3" y="7" width="10" height="7" fill="currentColor" /><path d="M5 7V4.500a3 3 0 0 1 6 0V7" /></>,
  ask: <><path d="M2 2.500h12v8H8l-3.500 3v-3H2z" /><path d="M6.500 5a1.500 1.500 0 1 1 1.500 1.700v.6M8 8.700v.2" /></>,
  video: <><rect x="1.500" y="3" width="13" height="10" /><path d="M6.500 5.500v5l4-2.500z" fill="currentColor" /></>,
};
export const WorkIcon = ({ name }: { name: keyof typeof ICONS }) => <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" aria-hidden>{ICONS[name]}</svg>;
export const Find = () => <svg viewBox="0 0 24 24" fill="none" stroke="#1E2A78" strokeWidth="2" aria-hidden><circle cx="14" cy="9" r="6" /><path d="M9.5 13.5L3 21" /></svg>;
export const Bulb = () => <svg viewBox="0 0 24 24" fill="none" stroke="#B9860B" strokeWidth="1.8" aria-hidden><path d="M8.5 16a6 6 0 1 1 7 0v2h-7z" fill="#FFE9A8" /><path d="M9.5 21h5" /></svg>;
export const Down = () => <svg viewBox="0 0 20 20" fill="none" stroke="#1E2A78" strokeWidth="2" aria-hidden><path d="M10 2v10M5.5 8L10 12.5 14.5 8M3 17h14" /></svg>;
export const Good = () => <svg viewBox="0 0 20 20" fill="none" stroke="#0F8A5F" strokeWidth="3" aria-hidden><path d="M3.5 10.500l4.500 4.500 8.500-10" /></svg>;
export const Bad = () => <svg viewBox="0 0 20 20" fill="none" stroke="#B3261E" strokeWidth="1.8" aria-hidden><path d="M10 2.500L18.500 17h-17z" /><path d="M10 7.500v5M10 14.300v.6" /></svg>;
