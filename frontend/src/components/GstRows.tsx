// The main GST screen as three columns: Particulars, Value, Return filing stage. The lines come from the server, in the order
// they are drawn. Up and Down go from line to line, Enter, F11, a double click or "…" opens one, a click on the stage runs it.
import { Fragment, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState } from "react";
import { inr } from "../format";
import type { Column, Go, MainRow, MenuEntry, Menus } from "../gstApi";
import { CellPick } from "./CellList";
import { Icon, ToolMenu } from "./GstWindow";
import type { Entry } from "./GstWindow";

/** The entries of the server as a list to draw. */
export const entriesOf = (all: MenuEntry[], go: (g: Go) => void): Entry[] => all.map((e) => (e.line ? { label: "", line: true } : {
  label: e.label, lead: e.lead || undefined, said: e.hint || undefined, badge: e.badge || undefined, off: e.enabled ? undefined : e.why, checked: e.checked ?? undefined, sub: e.sub ? entriesOf(e.sub, go) : undefined, go: e.go ? () => go(e.go!) : undefined }));

export interface RowsHandle { /** puts the cursor on a line */ to: (id: string) => void; /** opens the active line */ open: () => void; /** runs the stage of the return the active line belongs to */ stage: () => void }
const money = (v: string | null | undefined) => (v === null || v === undefined || Number(v) === 0 ? "" : inr(v, { paise: true }));
const nameOf = (r: MainRow) => [r.code, r.label].filter(Boolean).join(" ");

export default function GstRows({ rows, menus, extra, handle, onGo, onTick, onAnswer, onChoose, onAmount }: {
  rows: MainRow[]; menus: Menus | null; /** the columns behind View > Show tax columns */ extra: Column[] | null; handle: React.Ref<RowsHandle>; onGo: (go: Go, row?: MainRow) => void;
  onTick: (row: MainRow, on: boolean) => void; onAnswer: (row: MainRow, value: string) => void; onChoose: (row: MainRow, keys: string[]) => Promise<boolean>; onAmount: (row: MainRow, value: string) => Promise<boolean>;
}) {
  const table = useRef<HTMLTableElement>(null);
  const live = rows.filter((r) => r.kind !== "blank");
  const [at, setAt] = useState<{ id: string; cell: number }>({ id: "", cell: 0 });
  const [list, setList] = useState(""); // the tick-list that is open inside its line
  const here = live.some((r) => r.id === at.id) ? at : { id: (live.find((r) => r.go) ?? live[0])?.id ?? "", cell: 0 };
  const cellOf = (id: string, cell: number) => table.current?.querySelector<HTMLElement>(`tr[data-line="${CSS.escape(id)}"] > [data-cell="${cell}"]`);
  const focus = (id: string, cell = 0) => { setAt({ id, cell }); const el = cellOf(id, cell); if (el) el.focus(); else setTimeout(() => cellOf(id, cell)?.focus(), 0); }; // at once: a key that is held down is faster than a timer
  const open = (r: MainRow) => {
    if (r.off && r.kind !== "choose") return;
    if (r.kind === "choose") return setList(list === r.id ? "" : r.id);
    if (r.kind === "tick" || r.kind === "ask" || r.kind === "amount") return cellOf(r.id, 1)?.querySelector<HTMLElement>("input, select")?.focus();
    if (r.go) onGo(r.go, r); else if (r.stage) onGo(r.stage.go, r);
  };
  /** A table has no stage of its own: it is that of the heading above it. */
  const stageOf = (id: string) => { const i = rows.findIndex((r) => r.id === id); for (let n = i; n >= 0; n--) if (rows[n].stage) return rows[n]; else if (rows[n].kind === "blank" && n !== i) return undefined; return undefined; };
  useImperativeHandle(handle, () => ({ to: (id) => focus(id), open: () => { const r = rows.find((x) => x.id === here.id); if (r) open(r); }, stage: () => { const r = stageOf(here.id); if (r?.stage) onGo(r.stage.go, r); } }));

  const onKey = (e: React.KeyboardEvent, r: MainRow, cell: number) => {
    const el = e.target as HTMLElement, own = el.dataset.cell !== undefined; // the cell itself, not something inside it
    if (e.key === "F11") { e.preventDefault(); e.stopPropagation(); if (!e.repeat) open(r); return; }
    if (el instanceof HTMLSelectElement && e.key !== "Escape" || el instanceof HTMLInputElement && !["Escape", "ArrowDown", "ArrowUp"].includes(e.key)) return;
    if (e.key === "Escape" && !own) { e.preventDefault(); return focus(r.id, cell); }
    const i = live.indexOf(r);
    if (e.key === "ArrowDown" || e.key === "ArrowUp" || e.key === "Home" || e.key === "End") {
      e.preventDefault();
      const to = e.key === "Home" ? live[0] : e.key === "End" ? live.at(-1) : live[i + (e.key === "ArrowDown" ? 1 : -1)];
      if (to) focus(to.id, cell);
    } else if (!own) return;
    else if (e.key === "ArrowRight" || e.key === "ArrowLeft") { e.preventDefault(); focus(r.id, Math.max(0, Math.min(2, cell + (e.key === "ArrowRight" ? 1 : -1)))); }
    else if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      if (e.repeat) return;
      if (cell === 2 && r.stage) onGo(r.stage.go, r);
      else if (r.kind === "tick" && r.tick && (e.key === " " || cell === 1)) onTick(r, !r.tick.on);
      else open(r);
    }
  };
  const width = extra ? 7 : 0;
  return (
    <table className={`gst-lines${extra ? " with-tax" : ""}`} role="grid" aria-label="Returns" ref={table}>
      <colgroup><col className="c-what" />{extra && <><col className="c-ref" /><col className="c-count" />{extra.map((c) => <col key={c.name} className="c-amt" />)}</>}<col className="c-value" /><col className="c-stage" /></colgroup>
      <thead><tr><th aria-label="Particulars" />{extra && <><th>Table</th><th className="num">Rows</th>{extra.map((c) => <th key={c.name} className="num">{c.label}</th>)}</>}<th aria-label="Value" /><th>Return filing stage</th></tr></thead>
      <tbody>{rows.map((r) => {
        if (r.kind === "blank") return <tr key={r.id} className="k-blank" aria-hidden><td /><td colSpan={2 + width} /></tr>;
        const on = r.id === here.id, name = nameOf(r), dots = r.kind !== "choose" && !!r.go && r.kind !== "note" && !["tick", "ask", "amount"].includes(r.kind);
        const cell = (n: number, className = "") => ({ "data-cell": n, role: "gridcell", tabIndex: on && here.cell === n ? 0 : -1, className: `${className}${on && here.cell === n ? " at" : ""}`, onFocus: () => { if (at.id !== r.id || at.cell !== n) setAt({ id: r.id, cell: n }); }, onKeyDown: (e: React.KeyboardEvent) => onKey(e, r, n) });
        const icons = r.form ? `${r.form}|${r.on}` : "", excel = r.kind === "section" ? menus?.excel[icons] : undefined, load = r.kind === "section" ? menus?.download[icons] : undefined;
        return (
          <Fragment key={r.id}>
            <tr data-line={r.id} data-form={r.form} className={`k-${r.kind}${on ? " on" : ""}${r.red ? " red" : ""}${r.bold ? " bold" : ""}${r.off ? " off" : ""}${r.now ? " now" : ""}`} title={r.off || r.title || undefined} aria-selected={on}
                onDoubleClick={(e) => { if (!(e.target as HTMLElement).closest("button, select, input, label, a")) open(r); }}>
              <th scope="row" {...cell(0, `what level-${r.level}`)}><div className="cell-line">
                {r.kind === "choose" ? <button type="button" className="choose-line" tabIndex={-1} aria-expanded={list === r.id} onClick={() => open(r)}>{r.label}</button>
                  : r.kind === "note" && r.go ? <button type="button" className="note-line" tabIndex={-1} onClick={() => onGo(r.go!, r)}>{r.label}</button> : <span className="said">{r.code && <b className="code">{r.code}</b>}{r.code && " "}{r.label}</span>}
                {dots && <button type="button" className="dots" tabIndex={-1} title={r.off || "Open (Enter or F11)"} disabled={!!r.off} aria-label={`Open ${name}`} onClick={(e) => { e.stopPropagation(); open(r); }}>…</button>}
              </div></th>
              {extra && <><td className="ref">{r.columns?.ref}</td><td className="num">{r.columns?.count}</td>{extra.map((c) => <td key={c.name} className="num">{money(r.columns?.[c.name as "value"])}</td>)}</>}
              <td {...cell(1, "value")}><div className="cell-line">
                {r.help && <HelpDot text={r.help} about={name} />}
                {r.kind === "tick" && r.tick && <input type="checkbox" className="big-tick" tabIndex={-1} name={r.id} aria-label={name} checked={r.tick.on} disabled={!!r.off} onChange={() => onTick(r, !r.tick!.on)} />}
                {r.kind === "ask" && r.ask && <span className="pick-box in-cell"><CellPick name={r.ask.code} label={name} disabled={!!r.off} options={r.ask.options} value={r.ask.value} onPick={(v) => onAnswer(r, v)} /></span>}
                {r.kind === "amount" && <Amount r={r} name={name} onSave={(v) => onAmount(r, v)} />}
                {(r.kind === "line" || r.kind === "note") && <span className="figure">{r.value !== null ? money(r.value) : r.entered ? "Entered" : ""}</span>}
                {excel && excel.length > 0 ? <ToolMenu small icon="excel" name="excel" label={`Excel: ${name}`} entries={entriesOf(excel, (g) => onGo(g, r))} /> : r.excel && r.go && <button type="button" className="tool icon-only" tabIndex={-1} aria-label={`Excel: ${name}`} title={name} onClick={() => onGo(r.go!, r)}><Icon name="excel" /></button>}
                {load && load.length > 1 ? <ToolMenu small icon="download" name="download" label={`Download: ${name}`} entries={entriesOf(load, (g) => onGo(g, r))} />
                  : load?.length === 1 ? <button type="button" className="tool icon-only" data-tool="download" tabIndex={-1} disabled={!load[0].enabled} aria-label={`${load[0].label}: ${name}`} title={load[0].enabled ? load[0].label : load[0].why} onClick={() => load[0].go && onGo(load[0].go, r)}><Icon name="download" /></button>
                    : r.download && r.go && <button type="button" className="tool icon-only" data-tool="download" tabIndex={-1} aria-label={`Open ${name}`} title={name} onClick={() => onGo(r.go!, r)}><Icon name="download" /></button>}
              </div></td>
              <td {...cell(2, "stage")}>{r.stage && <button type="button" tabIndex={-1} className={`stage-link${r.stage.late ? " late" : ""}`} data-stage={r.stage.label} title={r.stage.title || undefined} onClick={(e) => { e.stopPropagation(); onGo(r.stage!.go, r); }}>{r.stage.label}</button>}</td>
            </tr>
            {list === r.id && r.choice && <tr className="choice-row"><td colSpan={3 + width}><TickList r={r} onClose={() => { setList(""); focus(r.id); }} onSave={async (keys) => { if (await onChoose(r, keys)) { setList(""); focus(r.id); } }} /></td></tr>}
          </Fragment>);
      })}</tbody>
    </table>
  );
}

/** What is behind (?). It stands beside the sign and goes away with a click elsewhere or Esc. */
export function HelpDot({ text, about }: { text: string; about: string }) {
  const [place, setPlace] = useState<React.CSSProperties | null>(null);
  const box = useRef<HTMLSpanElement>(null);
  useEffect(() => { if (!place) return; const away = (e: Event) => { if (!box.current?.contains(e.target as Node)) setPlace(null); }; document.addEventListener("mousedown", away); document.addEventListener("scroll", away, true); return () => { document.removeEventListener("mousedown", away); document.removeEventListener("scroll", away, true); }; }, [place]);
  const show = () => { const b = box.current!.getBoundingClientRect(), up = b.bottom > window.innerHeight - 180; setPlace(place ? null : { left: Math.max(8, Math.min(b.left - 180, window.innerWidth - 388)), ...(up ? { bottom: window.innerHeight - b.top + 4 } : { top: b.bottom + 4 }) }); };
  return <span className="help-dot" ref={box} onKeyDown={(e) => { if (place && e.key === "Escape") { e.preventDefault(); e.stopPropagation(); setPlace(null); } }}>
    <button type="button" tabIndex={-1} aria-label={`Help: ${about}`} aria-expanded={!!place} onClick={(e) => { e.stopPropagation(); show(); }}>?</button>{place && <span className="help-pop" role="note" style={place}>{text}</span>}</span>;
}

/** The tables of a return, to tick. One with rows in it stays. */
function TickList({ r, onSave, onClose }: { r: MainRow; onSave: (keys: string[]) => void; onClose: () => void }) {
  const c = r.choice!, off = !!r.off;
  const [on, setOn] = useState(() => new Set(c.items.filter((i) => i.on).map((i) => i.key)));
  const [said, setSaid] = useState("");
  const box = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => { box.current?.querySelector<HTMLElement>("button")?.focus({ preventScroll: true }); box.current?.scrollIntoView({ block: "nearest" }); }, []);
  const flip = (key: string, held: boolean, label: string) => { if (held && on.has(key)) return setSaid(`${label}: there is data in it, so it stays.`); setSaid(""); setOn((s) => { const n = new Set(s); if (!n.delete(key)) n.add(key); return n; }); };
  const move = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); onClose(); }
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault(); e.stopPropagation();
    const all = [...box.current!.querySelectorAll<HTMLElement>("button, input")], i = all.indexOf(document.activeElement as HTMLElement);
    all[(i + (e.key === "ArrowDown" ? 1 : -1) + all.length) % all.length]?.focus();
  };
  return (
    <div className="tick-list" ref={box} onKeyDown={move} role="group" aria-label={r.label}>
      {c.all && <button type="button" className="tick-all" disabled={off} onClick={() => { setSaid(""); setOn(new Set(c.items.map((i) => i.key))); }}>{c.all}</button>}
      {c.none && <button type="button" className="tick-all" disabled={off} onClick={() => { const held = c.items.filter((i) => i.held); setOn(new Set(held.map((i) => i.key))); setSaid(held.length ? `Kept, because there is data in it: ${held.map((i) => i.label).join(", ")}.` : ""); }}>{c.none}</button>}
      {c.items.map((i) => <label key={i.key}><input type="checkbox" name={i.key} disabled={off} checked={on.has(i.key)} onChange={() => flip(i.key, i.held, i.label)} />{i.label}</label>)}
      {said && <div className="small late" role="status">{said}</div>}
      <button type="button" className="btn sm primary tick-ok" onClick={() => (off ? onClose() : onSave(c.items.filter((i) => on.has(i.key)).map((i) => i.key)))}>OK</button>
    </div>
  );
}

function Amount({ r, name, onSave }: { r: MainRow; name: string; onSave: (v: string) => Promise<boolean> }) {
  const [text, setText] = useState<string | null>(null);
  const shown = r.value === null ? "" : inr(r.value);
  const send = async () => { if (text === null) return; const now = text.replace(/,/g, "").trim(); if (now === (r.value ?? "") || await onSave(now)) setText(null); };
  return <input className="input in-cell num" name="turnover" inputMode="decimal" tabIndex={-1} aria-label={name} disabled={!!r.off} value={text ?? shown} onFocus={(e) => e.target.select()} onChange={(e) => setText(e.target.value)} onBlur={send} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); send(); } }} />;
}

/** The nine tables in which something filed can be amended. Ticking one says which columns come with it. */
export function AmendWindow({ r, onSave, onClose }: { r: MainRow; onSave: (keys: string[]) => Promise<boolean>; onClose: () => void }) {
  const c = r.choice!;
  const [on, setOn] = useState(() => new Set(c.items.filter((i) => i.on).map((i) => i.key)));
  const [said, setSaid] = useState("");
  const [busy, setBusy] = useState(false);
  const flip = (i: (typeof c.items)[number]) => {
    if (i.held && on.has(i.key)) return setSaid("There are amended rows in this table, so it stays.");
    const add = !on.has(i.key);
    setSaid(add ? i.says ?? "" : "");
    setOn((s) => { const n = new Set(s); if (!n.delete(i.key)) n.add(i.key); return n; });
  };
  const ok = async () => { setBusy(true); if (!await onSave(c.items.filter((i) => on.has(i.key)).map((i) => i.key))) setBusy(false); };
  return (
    <div className="overlay gst-over">
      <div className="gst-window narrow small-window" role="dialog" aria-modal aria-label={r.label} data-window="amend" onKeyDown={(e) => { if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); onClose(); } }}>
        <div className="win-title"><h2>{r.label}</h2><span className="saving" /><button type="button" className="win-x" aria-label="Close" onClick={onClose}><Icon name="close" /></button></div>
        <div className="win-body"><b>{r.title}</b>
          <div className="nine-ticks">{c.items.map((i, n) => <label key={i.key}><input type="checkbox" name={i.key} autoFocus={n === 0} checked={on.has(i.key)} onChange={() => flip(i)} />{i.label}</label>)}</div>
          {said && <div className="alert info" role="status" data-says>{said}</div>}</div>
        <div className="win-foot"><button type="button" className="btn primary win-ok" disabled={busy} onClick={ok}>OK</button></div>
      </div>
    </div>
  );
}
