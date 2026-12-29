// The window every table of a GST return opens in, over the main screen: the name of the row as its title, the tools in the
// middle above the table, the table before and after at the far right, a note, and one OK. OK, F12 and Esc save and close.
import { forwardRef, useEffect, useLayoutEffect, useRef, useState } from "react";
import { asSaid } from "./GstToolbar";
import type { Around } from "./GstToolbar";
import type { Steps } from "../gstApi";

const PATHS: Record<string, string> = {
  undo: "M9 7 4 12l5 5M4 12h10a5 5 0 0 1 5 5v1", redo: "m15 7 5 5-5 5M20 12H10a5 5 0 0 0-5 5v1", excel: "M5 4h14v16H5zM5 9h14M5 14h14M11 4v16", delete: "M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13M11 11v5M13.5 11v5", help: "M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.7.4-1 .9-1 1.7M12 17v.01M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18",
  filter: "M4 5h16l-6 8v6l-4-2v-4z", party: "M9 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6M3 19c0-3 2.7-5 6-5s6 2 6 5M16 5.5a3 3 0 0 1 0 5M18 14.5c2 .7 3 2.3 3 4.5", check: "M4 12.5 9 17l11-11M4 20h16", download: "M12 4v11M7 11l5 5 5-5M5 20h14", prev: "M19 12H5M11 6l-6 6 6 6", next: "M5 12h14M13 6l6 6-6 6",
  warn: "M12 4 3 19h18zM12 10v4M12 16.5v.01", new: "M6 3h8l4 4v14H6zM14 3v4h4", open: "M3 7h6l2 2h10v10H3z", save: "M5 4h11l3 3v13H5zM8 4v5h7V4M8 20v-6h8v6", home: "m4 11 8-7 8 7M6 10v10h12V10", word: "M5 4h14v16H5zM8 9l1.5 6L12 10l2.5 5L16 9", send: "M12 16V5M7 9l5-5 5 5M5 16v4h14v-4", books: "M5 4h5v16H5zM10 4h5v16h-5zM15.5 5l4-1 1.5 15-4 1", back: "M19 12H5M11 6l-6 6 6 6", close: "M6 6l12 12M18 6 6 18", upload: "M12 20V9M7 13l5-5 5 5M5 4h14", info: "M12 11v6M12 7.5v.01M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18",
};
/** The icons of the GST screens, drawn for this product. */
export const Icon = ({ name }: { name: string }) => <svg className="ico" viewBox="0 0 24 24" aria-hidden fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d={PATHS[name] ?? PATHS.help} /></svg>;

export function Tool({ icon, label, title, disabled, pressed, onClick, name }: { icon: string; label: string; title?: string; disabled?: boolean; pressed?: boolean; onClick: () => void; name?: string }) {
  // the row stays the one it is about: a button does not take the cursor away
  return <button type="button" className={`tool${pressed ? " on" : ""}`} data-tool={name ?? icon} disabled={disabled} aria-pressed={pressed} title={title ?? label} onMouseDown={(e) => e.preventDefault()} onClick={onClick}><Icon name={icon} /><span>{label}</span></button>;
}

/** A tool with a list under it. An entry can have a list of its own; one without `go` is only a heading. */
export interface Entry { label: string; go?: () => void; off?: string; sub?: Entry[]; line?: boolean; said?: string; checked?: boolean; key?: string; /** the words a label with a dash in front carries on with: read out, not shown */ lead?: string; /** a number or a word at the end of the line */ badge?: string }
export function ToolMenu({ icon, label, title, entries, disabled, small, name }: { icon: string; label: string; title?: string; entries: Entry[]; disabled?: boolean; /** only the picture, in a row of the main screen */ small?: boolean; name?: string }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLSpanElement>(null);
  useEffect(() => { // in a table that scrolls the list stands over it, so it goes away when the table moves
    if (!open) return;
    const away = (e: Event) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", away); if (small) document.addEventListener("scroll", away, true);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("scroll", away, true); };
  }, [open, small]);
  return (
    <span className={`tool-menu${small ? " small" : ""}`} ref={box} onKeyDown={(e) => { if (open && e.key === "Escape") { e.preventDefault(); e.stopPropagation(); setOpen(false); box.current?.querySelector("button")?.focus(); } }}>
      <button type="button" className={`tool${open ? " on" : ""}`} data-tool={name ?? icon} disabled={disabled} aria-haspopup="menu" aria-expanded={open} aria-label={label} title={title ?? label} onMouseDown={(e) => e.preventDefault()} onClick={() => setOpen(!open)}><Icon name={icon} />{!small && <span>{label}</span>}</button>
      {open && <MenuList entries={entries} label={label} under={small ? box.current : undefined} onDone={() => setOpen(false)} />}
    </span>
  );
}

/** A list of commands. A submenu opens to the right; a thin line separates groups. What cannot be done is grey and says why. */
export function MenuList({ entries, label, onDone, depth = 0, under }: { entries: Entry[]; label: string; onDone: () => void; depth?: number; /** what it belongs to, where it must stand over everything else */ under?: HTMLElement | null }) {
  const [sub, setSub] = useState("");
  const box = useRef<HTMLDivElement>(null);
  const [left, setLeft] = useState(false);
  const [place, setPlace] = useState<React.CSSProperties>({});
  useLayoutEffect(() => { // nothing of it is cut off at the edge of the screen
    const el = box.current!, b = el.getBoundingClientRect(), far = b.right > window.innerWidth - 4, low = b.bottom - window.innerHeight + 6;
    if (under) { const u = under.getBoundingClientRect(); setPlace({ position: "fixed", left: Math.max(4, Math.min(u.left, window.innerWidth - b.width - 6)), top: Math.max(4, Math.min(u.bottom, window.innerHeight - b.height - 6)), right: "auto" }); return; }
    if (far) setLeft(true);
    if (low > 0 && depth) setPlace({ top: -5 - Math.min(low, b.top - 4) });
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { const el = box.current!; if (depth === 0) el.querySelector<HTMLElement>(":scope > * > button, :scope > button")?.focus({ preventScroll: true }); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const move = (e: React.KeyboardEvent) => {
    if (!["ArrowDown", "ArrowUp", "ArrowRight", "ArrowLeft", "Home", "End"].includes(e.key)) return;
    const all = [...box.current!.querySelectorAll<HTMLElement>(":scope > .menu-item > button")], i = all.indexOf((e.target as HTMLElement).closest(".menu-item")?.querySelector("button") as HTMLElement);
    if (!all.includes(e.target as HTMLElement)) return;
    if (e.key === "ArrowRight") { const s = entries.filter((x) => !x.line)[i]; if (!s?.sub) return; e.preventDefault(); e.stopPropagation(); setSub(s.label); setTimeout(() => all[i].parentElement?.querySelector<HTMLElement>(".menu-list button")?.focus(), 0); return; }
    if (e.key === "ArrowLeft") { if (!depth) return; e.preventDefault(); e.stopPropagation(); box.current!.parentElement?.querySelector<HTMLElement>(":scope > button")?.focus(); return; }
    e.preventDefault(); e.stopPropagation();
    all[e.key === "Home" ? 0 : e.key === "End" ? all.length - 1 : (i + (e.key === "ArrowDown" ? 1 : -1) + all.length) % all.length]?.focus();
  };
  return (
    <div className={`menu-list${depth ? " deeper" : ""}${left ? " leftwards" : ""}`} role="menu" aria-label={label} ref={box} style={place} onKeyDown={move}>
      {entries.map((e, i) => e.line ? <hr key={i} /> : (
        <div className="menu-item" key={i} onMouseEnter={() => setSub(e.sub ? e.label : "")}>
          <button type="button" role={e.checked === undefined ? "menuitem" : "menuitemcheckbox"} aria-checked={e.checked} aria-disabled={!!e.off || undefined} className={e.off ? "off" : ""} aria-haspopup={e.sub ? "menu" : undefined} aria-expanded={e.sub ? sub === e.label : undefined} title={e.off || e.said} aria-label={e.lead ? `${e.lead} ${e.label}` : undefined}
                  onClick={() => { if (e.off) return; if (e.sub) setSub(sub === e.label ? "" : e.label); else { onDone(); e.go?.(); } }}>
            <span>{e.checked !== undefined && <i className="tick">{e.checked ? "✓" : ""}</i>}{e.label}</span>{e.sub ? <span aria-hidden>{e.badge && <i className="badge warn">{e.badge}</i>}▸</span> : e.off && e.off.length < 24 ? <span className="muted small">{e.off}</span> : e.badge ? <i className="badge warn">{e.badge}</i> : e.key ? <span className="muted small">{e.key}</span> : null}
          </button>
          {e.sub && sub === e.label && <MenuList entries={e.sub} label={e.label} onDone={onDone} depth={depth + 1} />}
        </div>))}
    </div>
  );
}

const GstWindow = forwardRef<HTMLDivElement, {
  title: string; sub?: string; busy?: boolean; steps?: Steps; onBack?: (redo: boolean) => void; /** more tools, between Undo/Redo and Help */ tools?: React.ReactNode; help: React.ReactNode; helpOpen: boolean; onHelp: () => void; around?: Around;
  /** beside the information icon */ notes: string[]; onOk: () => void; onKeyDown?: (e: React.KeyboardEvent) => boolean; onFocusCapture?: (e: React.FocusEvent) => void; children: React.ReactNode; /** windows over this one */ over?: React.ReactNode; narrow?: boolean; name?: string;
}>(function GstWindow({ title, sub, busy, steps, onBack, tools, help, helpOpen, onHelp, around, notes, onOk, onKeyDown, onFocusCapture, children, over, narrow, name }, ref) {
  return (
    <div className="overlay gst-over" onMouseDown={(e) => { if (e.target === e.currentTarget) e.preventDefault(); }}>
      <div className={`gst-window${narrow ? " narrow" : ""}`} data-window={name ?? title} ref={ref} tabIndex={-1} role="dialog" aria-modal aria-label={title} onFocusCapture={onFocusCapture}
           onKeyDown={(e) => {
             if (onKeyDown?.(e)) return;
             if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); if (!e.repeat) { if (helpOpen && e.key === "Escape") onHelp(); else onOk(); } }
             else if (e.key === "F1") { e.preventDefault(); onHelp(); }
             else if (e.altKey && (e.key === "PageUp" || e.key === "PageDown")) { e.preventDefault(); const to = e.key === "PageUp" ? around?.prev : around?.next; if (to && !e.repeat) around!.go(to.key); }
             else if (["F3", "F5", "F6", "F9", "F11"].includes(e.key)) e.preventDefault(); // what the browser does with them is not wanted here
           }}>
        <div className="win-title"><h2>{title}</h2>{sub && <span className="muted small">{sub}</span>}<span className={`saving${busy ? " on" : ""}`} role="status">{busy ? "Saving…" : ""}</span><button type="button" className="win-x" aria-label="Close" title="Save and close (Esc)" onClick={onOk}><Icon name="close" /></button></div>
        <div className="win-tools" role="toolbar" aria-label="Table">
          <span className="edge" />
          <span className="mid">
            {onBack && <><Tool icon="undo" label="Undo" disabled={busy || !steps?.undo} title={steps?.undo ? `Undo: ${asSaid(steps.undo)} (Ctrl+Z)` : "Nothing to undo"} onClick={() => onBack(false)} /><Tool icon="redo" label="Redo" disabled={busy || !steps?.redo} title={steps?.redo ? `Do again: ${asSaid(steps.redo)} (Ctrl+Y)` : "Nothing to do again"} onClick={() => onBack(true)} /></>}
            {tools}
            <Tool icon="help" label="Help" pressed={helpOpen} title="What the columns mean, and the keys (F1)" onClick={onHelp} />
          </span>
          <span className="edge end">{around?.prev && <button type="button" className="tool only" data-tool="prev" aria-label={`Previous table: ${around.prev.label}`} title={`${around.prev.label} (Alt+Page Up)`} onClick={() => around.go(around.prev!.key)}><Icon name="prev" /></button>}
            {around?.next && <button type="button" className="tool only" data-tool="next" aria-label={`Next table: ${around.next.label}`} title={`${around.next.label} (Alt+Page Down)`} onClick={() => around.go(around.next!.key)}><Icon name="next" /></button>}</span>
        </div>
        {helpOpen && <div className="win-help" role="region" aria-label="Help">{help}</div>}
        <div className="win-body">{children}</div>
        <div className="win-foot">
          {notes.length > 0 && <div className="win-note"><Icon name="info" /><div>{notes.map((n) => <p key={n}>{n}</p>)}</div></div>}
          <button type="button" className="btn primary win-ok" onClick={onOk}>OK</button>
        </div>
      </div>
      {over}
    </div>
  );
});
export default GstWindow;

/** A question with Yes and No. */
export interface Question { text: string; more?: string; yes?: string; no?: string; done: (yes: boolean) => void }
export function Ask({ q }: { q: Question }) {
  return (
    <div className="overlay ask-over" onMouseDown={(e) => e.stopPropagation()}>
      <div className="modal small-modal stack" role="alertdialog" aria-label={q.text} style={{ gap: 12 }} onKeyDown={(e) => { e.stopPropagation(); if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); q.done(false); } }}>
        <div className="ask-text">{q.text}</div>{q.more && <div className="muted small" style={{ whiteSpace: "pre-line" }}>{q.more}</div>}
        <div className="row"><span className="grow" /><button type="button" className="btn primary" autoFocus data-answer="yes" onClick={() => q.done(true)}>{q.yes ?? "Yes"}</button><button type="button" className="btn" data-answer="no" onClick={() => q.done(false)}>{q.no ?? "No"}</button></div>
      </div>
    </div>
  );
}
/** ask(text) gives true for Yes. `asking` is drawn where the window is. */
export function useAsk() {
  const [q, setQ] = useState<Question | null>(null);
  const ask = (text: string, more = "", yes?: string, no?: string) => new Promise<boolean>((done) => setQ({ text, more, yes, no, done: (y) => { setQ(null); done(y); } }));
  return { ask, asking: q && <Ask q={q} /> };
}
