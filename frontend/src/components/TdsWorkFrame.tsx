// The windows of the TDS workspace: a title bar to move them by, over the greyed workspace, never off the screen. Esc closes the topmost one.
import { useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { errorText } from "../format";
import { tds } from "../tdsApi";
import type { Header } from "../tdsApi";
import type { Place, ReportLine, ReportTab, WorkColumn, WorkPage, WorkRow, WorkBody, MenuEntry } from "../tdsWorkApi";

/** The window that is open and what it is about. */
export interface Win { kind: string; trail?: string[]; entry?: MenuEntry; text?: string; column?: string; no?: number; field?: string; /** another return of the file */ ret?: number; /** Excel: which side to begin with */ side?: "in" | "out" }
/** What every window gets. */
export interface WinProps {
  win: Win; page: WorkPage; place: Place; field: WorkRow | null; column: WorkColumn | null; col: number;
  onClose: () => void; onOpen: (w: Win) => void; onSay: (text: string) => void; onGo: (to: Partial<Place>, also?: { challan?: number | string | null; spot?: { col: number; row: number }; aim?: string; /** the column of this record */ record?: number }) => void;
  /** with an answer it is put into the page; without one the page asks for everything again */ onChanged: (got?: WorkBody) => void; onErrors: () => void;
}

const OPEN: symbol[] = []; // the frames in the order they were opened
const CAN_FOCUS = "button:not(:disabled),input:not(:disabled):not([type=hidden]),select:not(:disabled),textarea:not(:disabled),a[href]";

export function Frame({ title, width = 520, onClose, children, foot, shade = true, name, side }: {
  title: string; width?: number; onClose: () => void; children: ReactNode; foot?: ReactNode; /** false: the workspace stays usable */ shade?: boolean; name?: string; /** begins at the right edge */ side?: boolean;
}) {
  const box = useRef<HTMLDivElement>(null), me = useRef(Symbol(title)), close = useRef(onClose);
  close.current = onClose;
  const [at, setAt] = useState<{ x: number; y: number } | null>(null), moved = useRef(false);
  const inside = useCallback((x: number, y: number) => {
    const b = box.current;
    return b ? { x: Math.max(4, Math.min(x, window.innerWidth - b.offsetWidth - 4)), y: Math.max(4, Math.min(y, window.innerHeight - b.offsetHeight - 4)) } : { x, y };
  }, []);
  useLayoutEffect(() => {
    const b = box.current;
    if (!b) return;
    const usual = () => inside(side ? window.innerWidth : (window.innerWidth - b.offsetWidth) / 2, side ? 110 : Math.max(20, (window.innerHeight - b.offsetHeight) / 3));
    setAt(usual());
    // its size changes when its content comes: it stays in the middle until somebody moves it, and never hangs over the edge
    const fit = () => setAt((p) => { const n = p && (moved.current ? inside(p.x, p.y) : usual()); return !n || (n.x === p!.x && n.y === p!.y) ? p : n; }), seen = new ResizeObserver(fit);
    seen.observe(b);
    window.addEventListener("resize", fit);
    const asked = (e: Event) => { const to = (e as CustomEvent<{ x: number; y: number }>).detail; moved.current = true; setAt(inside(to.x, to.y)); }; // another part of the page needs its place
    b.addEventListener("tw-move", asked);
    return () => { b.removeEventListener("tw-move", asked); seen.disconnect(); window.removeEventListener("resize", fit); };
  }, [inside, side]);
  useEffect(() => {
    const id = me.current, before = document.activeElement as HTMLElement | null, b = box.current;
    OPEN.push(id);
    const top = () => OPEN[OPEN.length - 1] === id && !document.querySelector(".overlay");
    const first = () => (b?.querySelector<HTMLElement>("[data-first]") ?? b?.querySelector<HTMLElement>(`.tw-body :is(${CAN_FOCUS})`) ?? b?.querySelector<HTMLElement>("footer button") ?? b)?.focus({ preventScroll: true });
    // what is typed belongs to the window: nothing behind it may take the cursor, and the first field gets it once the content is there
    const hold = () => { if (shade && b && top() && !b.contains(document.activeElement)) first(); }, filled = new MutationObserver(() => { if (shade && b && top() && (document.activeElement === b || !b.contains(document.activeElement))) first(); });
    hold();
    if (shade && b) { document.addEventListener("focusin", hold); filled.observe(b, { childList: true, subtree: true }); }
    const key = (e: KeyboardEvent) => {
      if (OPEN[OPEN.length - 1] !== id || document.querySelector(".overlay")) return; // a panel of the older pages is above
      if (e.key === "Escape" && !e.defaultPrevented) { e.preventDefault(); close.current(); }
      else if (e.key === "Tab" && shade && b) {
        const all = [...b.querySelectorAll<HTMLElement>(CAN_FOCUS)].filter((x) => x.offsetParent), i = all.indexOf(document.activeElement as HTMLElement);
        if (all.length && (i < 0 || (e.shiftKey ? i === 0 : i === all.length - 1))) { e.preventDefault(); all[e.shiftKey ? all.length - 1 : 0].focus(); }
      }
    };
    window.addEventListener("keydown", key);
    return () => { document.removeEventListener("focusin", hold); filled.disconnect(); window.removeEventListener("keydown", key); OPEN.splice(OPEN.indexOf(id), 1); if (shade && before?.isConnected) before.focus({ preventScroll: true }); };
  }, [shade]);
  const drag = (e: React.PointerEvent<HTMLElement>) => {
    if ((e.target as HTMLElement).closest("button") || !at) return;
    e.preventDefault();
    const dx = e.clientX - at.x, dy = e.clientY - at.y, bar = e.currentTarget;
    bar.setPointerCapture(e.pointerId);
    const move = (m: PointerEvent) => { moved.current = true; setAt(inside(m.clientX - dx, m.clientY - dy)); }, up = () => { bar.removeEventListener("pointermove", move); bar.removeEventListener("pointerup", up); };
    bar.addEventListener("pointermove", move);
    bar.addEventListener("pointerup", up);
  };
  return <>
    {shade && <div className="tw-shade" onMouseDown={(e) => e.preventDefault()} />}
    <div ref={box} className="tw-win" role="dialog" aria-modal={shade} aria-label={title} data-win={name} tabIndex={-1} style={{ width, left: at?.x ?? 0, top: at?.y ?? 0, visibility: at ? undefined : "hidden" }}>
      <header onPointerDown={drag}><span>{title}</span><button type="button" aria-label="Close" title="Close (Esc)" onClick={onClose}>×</button></header>
      <div className="tw-body">{children}</div>
      {foot && <footer>{foot}</footer>}
    </div>
  </>;
}

export const Btn = ({ main, children, ...rest }: React.ButtonHTMLAttributes<HTMLButtonElement> & { main?: boolean }) => <button type="button" {...rest} className={`tw-btn${main ? " tw-main" : ""}`}>{children}</button>;
export const Wrong = ({ text }: { text: string }) => (text ? <div className="tw-note tw-red" role="alert">{text}</div> : null);
export const Said = ({ text }: { text: string }) => (text ? <div className="tw-note tw-green" role="status">{text}</div> : null);

/** Something that takes a moment and can fail. */
export function useTry() {
  const [busy, setBusy] = useState(false), [error, setError] = useState("");
  const run = async <T,>(call: () => Promise<T>): Promise<T | undefined> => { setBusy(true); setError(""); try { return await call(); } catch (x) { setError(errorText(x)); return undefined; } finally { setBusy(false); } };
  return { busy, error, setError, run };
}

/** A table of the server: grouped headings, figures at the right, a Copy button where a figure is to be typed elsewhere. */
export function Lines({ tab, onRow, onCopied, wide }: { tab: ReportTab; onRow?: (row: ReportLine) => void; onCopied?: (text: string) => void; wide?: boolean }) {
  const groups = tab.columns.reduce<{ text: string; n: number }[]>((all, c) => { const last = all[all.length - 1]; if (last && last.text === (c.group ?? "")) last.n++; else all.push({ text: c.group ?? "", n: 1 }); return all; }, []);
  const named = tab.columns.some((c) => c.label), copy = (text: string) => { navigator.clipboard?.writeText(text.replace(/,(?=\d)/g, "")).catch(() => undefined); onCopied?.(text); };
  return (
    <table className="tw-tb" style={{ width: wide === false ? undefined : "100%" }}>
      {named && <thead>{groups.some((g) => g.text) && <tr>{groups.map((g, i) => <th key={i} colSpan={g.n} style={{ textAlign: "center" }}>{g.text}</th>)}</tr>}<tr>{tab.columns.map((c, i) => <th key={i} className={c.kind === "n" ? "tw-n" : ""}>{c.label}</th>)}</tr></thead>}
      <tbody>{tab.rows.map((r, i) => {
        const can = onRow && (r.id !== undefined || r.file !== undefined);
        return <tr key={i} className={`${r.tone ? `tw-${r.tone}` : ""}${can ? " tw-go" : ""}`} onClick={can ? () => onRow(r) : undefined}>
          {r.cells.length === 1 && tab.columns.length > 1 ? <td colSpan={tab.columns.length}>{r.cells[0]}</td> : r.cells.map((v, j) => <td key={j} className={tab.columns[j]?.kind === "n" ? "tw-n" : tab.columns[j]?.kind === "w" ? "tw-w" : ""}>{v}{r.copy?.includes(j) && v && <button type="button" className="tw-cp" title={`Copy ${v}`} onClick={() => copy(v)}>Copy</button>}</td>)}</tr>; })}</tbody>
    </table>
  );
}

/** The older panels of a return want its header. */
export function OfReturn({ ret, children }: { ret: number; children: (head: Header) => ReactNode }) {
  const q = useQuery({ queryKey: ["tds-return", ret], queryFn: () => tds.header(ret), staleTime: 0 });
  return q.error ? <Wrong text={errorText(q.error)} /> : q.data?.id === ret ? <div className="tw-old">{children(q.data)}</div> : <p>Looking at the return…</p>;
}
