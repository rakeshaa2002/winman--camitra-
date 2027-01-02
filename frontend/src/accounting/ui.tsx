// The controls every accounting page is made of: list with its own search box, calendar, menu, window, message.
import { Fragment, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore, type KeyboardEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { ApiError } from "../api";
import { useHere, type Cell, type Picks } from "./api";
import { ICON } from "./icons";

export const Ic = ({ n, s }: { n: string; s?: number }) => <svg className="ic" viewBox="0 0 24 24" aria-hidden="true" style={s ? { width: s, height: s } : undefined} dangerouslySetInnerHTML={{ __html: ICON[n]?.startsWith("<") ? ICON[n] : `<path d="${ICON[n] ?? ""}"/>` }} />;
export const St = ({ t }: { t: string }) => (t ? <span className={`st ${t.split(" ")[0]}`}>{t}</span> : null);
export const why = (e: unknown) => (e instanceof ApiError || e instanceof Error ? e.message : String(e));

/** What is drawn above everything stands in a layer of its own, with the same styles. */
let node: HTMLElement | null = null;
export function Layer({ children }: { children: ReactNode }) {
  if (!node) { node = document.createElement("div"); node.className = "ac"; document.body.append(node); }
  return createPortal(children, node);
}

// ------------------------------------------------ one menu, the windows and one message at a time
export type Entry = "--" | { h: string } | { text: string; do?: () => void; k?: string; on?: boolean; ic?: string; off?: string };
interface PopState { el: HTMLElement; items: Entry[]; right?: boolean; body?: (close: () => void) => ReactNode; cls?: string }
interface WinState { id: number; title: string; body: ReactNode; foot?: ReactNode; w: number; big?: boolean; back: Element | null; onClose?: () => void }
interface Up { pop: PopState | null; wins: WinState[]; toast: { text: string; bad?: boolean; n: number } | null }
let up: Up = { pop: null, wins: [], toast: null }, count = 0;
const heard = new Set<() => void>();
const put = (x: Partial<Up>) => { up = { ...up, ...x }; heard.forEach((f) => f()); };
export function pop(el: HTMLElement, items: Entry[], o: { right?: boolean; body?: PopState["body"]; cls?: string } = {}) { put({ pop: up.pop?.el === el ? null : { el, items, ...o } }); }
export const closePop = () => up.pop && put({ pop: null });
export function openWin(title: string, body: ReactNode, o: { foot?: ReactNode; w?: number; big?: boolean; onClose?: () => void } = {}) {
  const id = ++count;
  put({ pop: null, wins: [...up.wins, { id, title, body, w: o.w ?? 480, foot: o.foot, big: o.big, back: document.activeElement, onClose: o.onClose }] });
  return id;
}
export function closeWin(id?: number) {
  const w = id ? up.wins.find((x) => x.id === id) : up.wins[up.wins.length - 1];
  if (!w) return;
  put({ wins: up.wins.filter((x) => x !== w) });
  w.onClose?.();
  (w.back as HTMLElement | null)?.focus?.();
}
export const closeAll = () => put({ pop: null, wins: [] });
export const anyWin = () => up.wins.length > 0;
export function toast(text: string, bad?: boolean) {
  const n = ++count;
  put({ toast: { text, bad, n } });
  setTimeout(() => up.toast?.n === n && put({ toast: null }), bad ? 5200 : 3000);
}
export const say = (title: string, text: ReactNode, w = 460) => { const id: number = openWin(title, <p style={{ margin: 0, whiteSpace: "pre-line" }}>{text}</p>, { w, foot: <button className="btn main" autoFocus onClick={() => closeWin(id)}>OK</button> }); };
export const sure = (title: string, text: ReactNode, yes: string, fn: () => void) => {
  const id: number = openWin(title, <p style={{ margin: 0, whiteSpace: "pre-line" }}>{text}</p>, { w: 460, foot: <><button className="btn main" autoFocus onClick={() => { closeWin(id); fn(); }}>{yes}</button><button className="btn" onClick={() => closeWin(id)}>Cancel</button></> });
};

export function Overlays() {
  const x = useSyncExternalStore((f) => { heard.add(f); return () => heard.delete(f); }, () => up);
  useEffect(() => {
    const key = (e: globalThis.KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented) return;
      if (up.pop) { const el = up.pop.el; closePop(); el.focus?.(); e.preventDefault(); } else if (up.wins.length) { closeWin(); e.preventDefault(); }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);
  return (
    <Layer>
      {x.wins.map((w, i) => <Fragment key={w.id}><div className="shade" style={{ zIndex: 70 + i * 3 }} /><Window w={w} z={71 + i * 3} /></Fragment>)}
      {x.pop && <Popup p={x.pop} />}
      <Progress />
      {x.toast && <div className={`toast${x.toast.bad ? " bad" : ""}`} role="status">{x.toast.text}</div>}
    </Layer>
  );
}

/** How far a long import is. */
function Progress() {
  const [j, setJ] = useState<{ doing?: string; done?: number; total?: number } | null>(null);
  useEffect(() => { const f = (e: Event) => setJ((e as CustomEvent).detail); window.addEventListener("ac-progress", f); return () => window.removeEventListener("ac-progress", f); }, []);
  if (!j) return null;
  const part = j.total ? Math.min(100, Math.round((100 * (j.done ?? 0)) / j.total)) : 0;
  return <div className="progress" role="progressbar" aria-valuenow={part} aria-valuemin={0} aria-valuemax={100} aria-label={j.doing}><b>{j.doing}</b><span>{j.total ? `${(j.done ?? 0).toLocaleString("en-IN")} of ${j.total.toLocaleString("en-IN")}` : ""}</span><i><u style={{ width: `${part}%` }} /></i></div>;
}

function Window({ w, z }: { w: WinState; z: number }) {
  const ref = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const el = ref.current!;
    const at = () => { el.style.left = `${Math.max(12, (innerWidth - el.offsetWidth) / 2)}px`; el.style.top = `${Math.max(16, (innerHeight - el.offsetHeight) / 2.6)}px`; };
    at();
    const seen = new ResizeObserver(at);
    seen.observe(el);
    window.addEventListener("resize", at);
    if (!el.contains(document.activeElement)) el.querySelector<HTMLElement>(".b input:not([type=checkbox]):not([type=radio]),.b textarea,.b .in,footer .btn")?.focus();
    return () => { seen.disconnect(); window.removeEventListener("resize", at); };
  }, []);
  // Tab stays inside the window
  const tab = (e: KeyboardEvent) => {
    if (e.key !== "Tab") return;
    const all = [...ref.current!.querySelectorAll<HTMLElement>("button,input,textarea,a[href],[tabindex]")].filter((x) => !(x as HTMLButtonElement).disabled && x.offsetParent);
    const first = all[0], last = all[all.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last?.focus(); } else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first?.focus(); }
  };
  return (
    <div className={`win${w.big ? " big" : ""}`} role="dialog" aria-modal="true" aria-label={w.title} style={{ zIndex: z, ...(w.big ? {} : { width: w.w }) }} ref={ref} onKeyDown={tab}>
      <header><span>{w.title}</span><button type="button" className="ib" aria-label="Close" onClick={() => closeWin(w.id)}><Ic n="x" /></button></header>
      <div className="b">{w.body}</div>
      {w.foot && <footer>{w.foot}</footer>}
    </div>
  );
}

/** Puts a box under an element, or over it when there is no room below. */
function useUnder(ref: React.RefObject<HTMLElement | null>, el: HTMLElement, right = false, dep: unknown = null) {
  useLayoutEffect(() => {
    const box = ref.current;
    if (!box) return;
    const r = el.getBoundingClientRect(), w = box.offsetWidth, h = box.offsetHeight;
    box.style.left = `${Math.max(6, Math.min(right ? r.right - w : r.left, innerWidth - w - 8))}px`;
    box.style.top = `${r.bottom + h + 4 > innerHeight && r.top > h ? r.top - h - 3 : Math.max(6, Math.min(r.bottom + 3, innerHeight - h - 6))}px`;
  }, [el, right, dep]); // eslint-disable-line react-hooks/exhaustive-deps
}
/** Closes when the mouse goes down outside. */
function useOutside(ref: React.RefObject<HTMLElement | null>, el: HTMLElement, close: () => void) {
  const now = useRef(close);
  now.current = close;
  useEffect(() => {
    const f = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node) && !el.contains(e.target as Node)) now.current(); };
    document.addEventListener("mousedown", f, true);
    return () => document.removeEventListener("mousedown", f, true);
  }, [el, ref]);
}

function Popup({ p }: { p: PopState }) {
  const ref = useRef<HTMLDivElement>(null);
  useUnder(ref, p.el, p.right, p);
  useOutside(ref, p.el, closePop);
  useEffect(() => { ref.current?.querySelector<HTMLElement>("button:not([disabled]),input")?.focus({ preventScroll: true }); }, [p]);
  const keys = (e: KeyboardEvent) => {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    const all = [...ref.current!.querySelectorAll<HTMLElement>("button:not([disabled])")], i = all.indexOf(document.activeElement as HTMLElement);
    all[(i + (e.key === "ArrowDown" ? 1 : -1) + all.length) % all.length]?.focus();
    e.preventDefault();
  };
  return (
    <div className={`pop ${p.cls ?? ""}`} role="menu" ref={ref} onKeyDown={keys}>
      {p.body ? p.body(closePop) : p.items.map((it, n) => it === "--" ? <hr key={n} /> : "h" in it ? <h4 key={n}>{it.h}</h4> : (
        <button key={n} type="button" role="menuitem" disabled={!!it.off || !it.do} title={it.off} onClick={() => { closePop(); it.do?.(); }} style={it.off ? { opacity: .5, cursor: "not-allowed" } : undefined}>
          {it.ic && <Ic n={it.ic} />}<span>{it.text}</span>{it.on ? <u><Ic n="check" /></u> : it.k ? <u>{it.k}</u> : null}
        </button>
      ))}
    </div>
  );
}

// ------------------------------------------------ list with a search box
export type Opt = [string, string, string?, string?];
export function Drop({ el, items, now, take, close, add, onAdd, start = "", w = 230 }: { el: HTMLElement; items: Opt[] | null; now: string; take: (o: Opt) => void; close: () => void; add?: string; onAdd?: (typed: string) => void; start?: string; w?: number }) {
  const ref = useRef<HTMLDivElement>(null), list = useRef<HTMLDivElement>(null), [t, setT] = useState(start), [i, setI] = useState(-1);
  const all = items ?? [];
  const seen = useMemo(() => { const x = t.toLowerCase().trim(); return x ? all.filter((o) => `${o[1]} ${o[2] ?? ""}`.toLowerCase().includes(x)) : all; }, [all, t]); // eslint-disable-line react-hooks/exhaustive-deps
  const at = i < 0 ? Math.max(0, t ? 0 : seen.findIndex((o) => o[0] === now)) : Math.min(i, seen.length - 1);
  useUnder(ref, el, false, items);
  useOutside(ref, el, close);
  useEffect(() => { list.current?.querySelector(".on")?.scrollIntoView({ block: "nearest" }); }, [at, seen]);
  const key = (e: KeyboardEvent) => {
    if (e.key === "ArrowDown") setI(Math.min(at + 1, seen.length - 1));
    else if (e.key === "ArrowUp") setI(Math.max(at - 1, 0));
    else if (e.key === "Enter" || e.key === "Tab") { if (e.key === "Enter") e.preventDefault(); if (!items && e.key === "Enter") quick.current = true; else if (items && seen[at]) take(seen[at]); else close(); return; }
    else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); el.focus(); return; }
    else if (e.altKey && e.key.toLowerCase() === "c" && onAdd) { e.preventDefault(); onAdd(t); return; }
    else return;
    e.preventDefault();
  };
  const quick = useRef(false); // Enter was pressed before the list had come
  useEffect(() => { if (items && quick.current) { quick.current = false; if (seen[at]) take(seen[at]); } }, [items]); // eslint-disable-line react-hooks/exhaustive-deps
  let head: string | undefined;
  return (
    <Layer>
      <div className="dd" ref={ref} style={{ width: Math.min(Math.max(el.getBoundingClientRect().width, w), innerWidth - 16) }}>
        <div className="q"><Ic n="search" /><input autoFocus aria-label="Search" placeholder="Search" value={t} onChange={(e) => { setT(e.target.value); setI(-1); }} onKeyDown={key} /></div>
        <div className="l" role="listbox" ref={list}>
          {!items ? <p>Loading</p> : !seen.length ? <p>No results found</p> : seen.slice(0, 400).map((o, n) => {
            const h = o[3] && o[3] !== head ? (head = o[3]) : null;
            return <Fragment key={`${o[0]}|${n}`}>{h && <h5>{h}</h5>}<div role="option" aria-selected={n === at} className={`${n === at ? "on" : ""} ${o[0] === now ? "now" : ""}`} onMouseDown={(e) => { e.preventDefault(); take(o); }} onMouseMove={() => n !== at && setI(n)}>{o[1]}{o[2] && <small>{o[2]}</small>}</div></Fragment>;
          })}
        </div>
        {onAdd && add && <button type="button" onMouseDown={(e) => { e.preventDefault(); onAdd(t); }}>+ {add}</button>}
      </div>
    </Layer>
  );
}

/** A field whose value comes from a list. `load` is asked when it opens. */
export function Pick({ text, v, ph = "Select", load, opts, take, make, icon = "down", label, free, cls = "", w }: {
  text: string; v: string; ph?: string; load?: () => Promise<Picks>; opts?: Opt[]; take: (v: string, o: Opt) => void; make?: (kind: string, typed: string, take: (v: string, text: string) => void) => void; icon?: string; label: string; free?: (typed: string) => void; cls?: string; w?: number;
}) {
  const [el, setEl] = useState<HTMLElement | null>(null), [got, setGot] = useState<Picks | null>(null), [start, setStart] = useState("");
  const ref = useRef<HTMLButtonElement>(null);
  const open = (typed = "") => {
    setStart(typed); setEl(ref.current);
    if (load) { setGot(null); load().then(setGot, (e) => { toast(why(e), true); setEl(null); }); }
  };
  const done = (o: Opt) => { setEl(null); ref.current?.focus(); take(o[0], o); };
  const items = opts ?? (got?.items as Opt[] | undefined) ?? null;
  const add = free ? (typed: string) => { setEl(null); ref.current?.focus(); free(typed); } : got?.new && make ? (typed: string) => { setEl(null); make(got.new, typed, (x, t) => { ref.current?.focus(); take(x, [x, t]); }); } : undefined;
  return (
    <>
      <button type="button" ref={ref} className={`in cb ${cls}`} aria-haspopup="listbox" aria-label={`${label}: ${text || ph}`} onClick={() => (el ? setEl(null) : open())}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown" && !el) { e.preventDefault(); open(); } else if (e.key.length === 1 && e.key !== " " && !e.ctrlKey && !e.altKey && !e.metaKey && !el) { e.preventDefault(); open(e.key); } else if ((e.key === "Delete" || e.key === "Backspace") && !el) { e.preventDefault(); take("", ["", ""]); }
        }}>
        <span className={text ? "" : "ph0"}>{text || ph}</span><Ic n={icon} />
      </button>
      {el && <Drop el={el} items={items} now={v} start={start} take={done} close={() => setEl(null)} add={free ? "Use what I typed, without an item" : got?.newText} onAdd={add} w={w} />}
    </>
  );
}

// ------------------------------------------------ dates
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const iso = (d: Date) => d.toISOString().slice(0, 10);
export const dmy = (v: string) => (/^\d{4}-\d\d-\d\d/.test(v) ? `${v.slice(8, 10)}-${MON[+v.slice(5, 7) - 1]}-${v.slice(0, 4)}` : v);
/** 16-9, 1609, 16092026 and 16-Sep are read; without a year the financial year of `on` is meant. */
export function readDate(text: string, on: string): string | null {
  const t = text.trim(), y0 = +on.slice(0, 4), m0 = +on.slice(5, 7);
  const m = /^(\d{1,2})\D(\d{1,2}|[a-z]{3})\D?(\d{2,4})?$/i.exec(t) ?? /^(\d{2})(\d{2})(\d{2}|\d{4})?$/.exec(t);
  if (!m) return null;
  const mo = /\d/.test(m[2]) ? +m[2] : MON.findIndex((x) => x.toLowerCase() === m[2].toLowerCase()) + 1;
  const y = m[3] ? (m[3].length === 2 ? 2000 + +m[3] : +m[3]) : mo >= 4 ? (m0 >= 4 ? y0 : y0 - 1) : m0 >= 4 ? y0 + 1 : y0;
  const d = new Date(Date.UTC(y, mo - 1, +m[1]));
  return mo && d.getUTCMonth() === mo - 1 ? iso(d) : null;
}
function Calendar({ el, now, take, close, today }: { el: HTMLElement; now: string; take: (d: string) => void; close: () => void; today: string }) {
  const ref = useRef<HTMLDivElement>(null), [m, setM] = useState((now || today).slice(0, 7));
  useUnder(ref, el);
  useOutside(ref, el, close);
  const move = (n: number) => setM(iso(new Date(Date.UTC(+m.slice(0, 4), +m.slice(5, 7) - 1 + n, 1))).slice(0, 7));
  const first = new Date(`${m}-01T00:00:00Z`), from = new Date(first.getTime() - first.getUTCDay() * 864e5);
  return (
    <Layer>
      <div className="dd cal" ref={ref} onMouseDown={(e) => e.preventDefault()}>
        <div className="m"><button type="button" tabIndex={-1} className="ib" aria-label="Month before" onClick={() => move(-1)}><span style={{ transform: "rotate(180deg)", display: "flex" }}><Ic n="right" /></span></button><b>{MON[+m.slice(5, 7) - 1]} {m.slice(0, 4)}</b><button type="button" tabIndex={-1} className="ib" aria-label="Next month" onClick={() => move(1)}><Ic n="right" /></button></div>
        <div className="g">{["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].map((x) => <small key={x}>{x}</small>)}
          {Array.from({ length: 42 }, (_, i) => iso(new Date(from.getTime() + i * 864e5))).map((d) => <button type="button" tabIndex={-1} key={d} className={`${d === now ? "on" : ""} ${d.slice(0, 7) !== m ? "o" : ""}`} onClick={() => take(d)}>{+d.slice(8)}</button>)}</div>
      </div>
    </Layer>
  );
}
export function DateIn({ v, take, label, today, ph = "dd-mm-yyyy", cls = "" }: { v: string; take: (d: string) => void; label: string; today: string; ph?: string; cls?: string }) {
  const [t, setT] = useState(dmy(v)), [el, setEl] = useState<HTMLElement | null>(null), [bad, setBad] = useState(false), ref = useRef<HTMLInputElement>(null);
  useEffect(() => { setT(dmy(v)); setBad(false); }, [v]);
  const leave = () => {
    setEl(null);
    if (!t.trim()) { setBad(false); if (v) take(""); return; }
    const d = readDate(t, v || today);
    if (!d) { setBad(true); return; }
    setBad(false); setT(dmy(d)); if (d !== v) take(d);
  };
  const shift = (n: number) => { const d = readDate(t, v || today) ?? today; take(iso(new Date(Date.parse(`${d}T00:00:00Z`) + n * 864e5))); };
  return (
    <>
      <input ref={ref} className={`in ${bad ? "bad" : ""} ${cls}`} data-date value={t} placeholder={ph} aria-label={label} aria-invalid={bad} onClick={() => setEl(ref.current)} onChange={(e) => { setT(e.target.value); setEl(null); }} onBlur={leave}
        onKeyDown={(e) => { if (e.key === "F2" || (e.key === "ArrowDown" && !el)) { e.preventDefault(); e.stopPropagation(); setEl(ref.current); } else if (e.key === "Escape" && el) { e.preventDefault(); e.stopPropagation(); setEl(null); } else if (e.key === "+" && v) { e.preventDefault(); shift(1); } else if (e.key === "-" && v && ref.current?.selectionStart === 0 && ref.current.selectionEnd === t.length) { e.preventDefault(); shift(-1); } else if (e.key === "Enter") leave(); }} onFocus={(e) => e.target.select()} />
      {el && <Calendar el={el} now={v} today={today} close={() => setEl(null)} take={(d) => { setEl(null); take(d); }} />}
    </>
  );
}

// ------------------------------------------------ text and numbers
/** The text stays with the person until the field is left; `soon` is told a little after the last key, so totals can follow. */
export function TextIn({ v, take, soon, num, label, ph, cls = "", area, unit, onUnit, off, rows, auto, secret, max, id }: {
  v: string; take: (v: string) => void; soon?: (v: string) => void; num?: boolean; label: string; ph?: string; cls?: string; area?: boolean; unit?: string; onUnit?: () => void; off?: boolean; rows?: number; auto?: boolean; secret?: boolean; max?: number; id?: string;
}) {
  const [t, setT] = useState(v), typed = useRef(false), el = useRef<HTMLInputElement & HTMLTextAreaElement>(null), timer = useRef(0), last = useRef(v), now = useRef({ take, soon, t });
  now.current = { take, soon, t };
  // what the server fills in is taken over even when the cursor stands here already, unless something was typed
  useEffect(() => { last.current = v; if (!typed.current) { setT(v); if (num && el.current === document.activeElement) requestAnimationFrame(() => { if (!typed.current) el.current?.select(); }); } }, [v]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => { clearTimeout(timer.current); if (typed.current && now.current.t !== last.current) now.current.take(now.current.t); }, []);
  const clean = (x: string) => (num ? x.replace(/[,\s₹]/g, "") : x);
  const done = () => { clearTimeout(timer.current); if (!typed.current) return; typed.current = false; const x = clean(now.current.t); if (x !== last.current) { last.current = x; now.current.take(x); } if (x !== now.current.t) setT(x); };
  const p = {
    id, className: `in ${cls}`, value: t, placeholder: ph, "aria-label": label, readOnly: off, maxLength: max, autoFocus: auto,
    onChange: (e: { target: { value: string } }) => {
      const x = e.target.value;
      if (num && !/^[-\d.,\s₹]*$/.test(x)) return;
      typed.current = true;
      setT(x);
      if (now.current.soon) { clearTimeout(timer.current); timer.current = window.setTimeout(() => { const y = clean(now.current.t); if (y !== last.current) { last.current = y; now.current.soon!(y); } }, 280); }
    },
    onFocus: (e: { target: HTMLInputElement | HTMLTextAreaElement }) => { if (num) e.target.select(); },
    onBlur: done,
  };
  if (area) return <textarea {...p} ref={el} rows={rows} />;
  return <><input {...p} ref={el} type={secret ? "password" : "text"} autoComplete={secret ? "new-password" : "off"} inputMode={num ? "decimal" : undefined} onKeyDown={(e) => { if (e.key === "Enter") done(); }} />{unit && (onUnit ? <button type="button" tabIndex={-1} className="unit" title="Percent or rupees" onClick={onUnit}>{unit}</button> : <span className="unit">{unit}</span>)}</>;
}

// ------------------------------------------------ small parts
export const Empty = ({ t, p, children }: { t: string; p?: ReactNode; children?: ReactNode }) => <div className="empty"><h2>{t}</h2>{p && <p>{p}</p>}{children}</div>;
export const Busy = ({ on }: { on: boolean }) => (on ? <div className="busy" role="progressbar" aria-label="Loading" /> : null);
export function CellView({ c }: { c: Cell | undefined }) {
  const { go } = useHere();
  if (c == null) return null;
  if (typeof c !== "object") return <>{c}</>;
  const k = (c as { k?: string }).k, small = (c as { small?: string | string[] }).small;
  const t = k === "s" ? <St t={c.t} /> : k === "l" ? <span className="blue">{c.t}</span> : k === "lock" ? <><span className="blue">{c.t}</span> <span className="grey" title="System ledger"><Ic n="lock" s={12} /></span></> : k === "low" ? <>{c.t} <span className="chip a">Low</span></>
    : k === "d" ? <span className={`dot ${c.t === "Complete" ? "f" : c.t === "Part" ? "h" : ""}`} title={c.t} role="img" aria-label={c.t} /> : k === "chip" ? <span className={`chip ${c.tone ?? ""}`}>{c.t}</span> : k === "bad" ? <span className="red">{c.t}</span> : k === "good" ? <span className="green">{c.t}</span> : k === "grey" ? <span className="grey">{c.t}</span> : k === "b" ? <b>{c.t}</b> : c.go ? <a onClick={(e) => { e.stopPropagation(); go(c.go!); }}>{c.t}</a> : <>{c.t}</>;
  const more = Array.isArray(small) ? small : small ? [small] : c.sub ? [c.sub] : [];
  return <>{t}{more.map((x, n) => <small key={n} style={{ display: "block" }} className={c.red ? "red" : ""}>{x}</small>)}</>;
}
