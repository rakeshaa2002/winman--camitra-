// The turned table: the names of the fields stand down the left side, each record is one column. Only the columns in sight are drawn.
import { useCallback, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState, type KeyboardEvent, type Ref, type RefObject } from "react";
import type { ListItem, WorkColumn, WorkRow, WorkScreen } from "../tdsWorkApi";
import { same, useDrop } from "./TdsWorkList";

export interface Spot { col: number; row: number }
/** What the page can ask of the table: to take what is in the cell, and to go somewhere. */
export interface Typing { /** false: the value was refused, and the cell keeps it */ commit: () => boolean; edit: () => void; focus: () => void; openList: () => void }
export interface Refused { col: number; key: string; text: string; n: number }

const SPARE = 3; // columns drawn beyond the edge, so that moving sideways never shows an empty one
export const canType = (r: WorkRow | undefined) => !!r && !r.flags.lock && !r.flags.plus;

export default function TdsWorkTable({ screen, rows, columns, wrong, least, lists, free, spot, onSpot, waiting, refused, locked, plus, onPlus, onCell, onSay, onOpen, onHelp, onContext, typing }: {
  screen: WorkScreen; rows: WorkRow[]; columns: WorkColumn[]; wrong: (number | string)[]; least: number; lists: Record<string, ListItem[]>; free: string[]; spot: Spot; onSpot: (s: Spot) => void;
  /** what was typed and is on its way to the server */ waiting: Record<string, string>; refused: Refused | null; locked: boolean; plus: boolean; onPlus: () => void;
  onCell: (col: number, key: string, text: string) => void; onSay: (text: string) => void; onOpen: (row: WorkRow, col: number) => void; onHelp: (key: string) => void; onContext: (x: number, y: number) => void; typing: Ref<Typing>;
}) {
  const desk = useRef<HTMLDivElement>(null), cell = useRef<CellHandle>(null);
  const [view, setView] = useState({ from: 0, to: 12, fit: 8, colw: 104, labelw: 340 });
  const count = Math.max(least, view.fit, columns.length + 1);
  const at = { col: Math.min(Math.max(spot.col, 0), count - 1), row: Math.min(Math.max(spot.row, 0), rows.length - 1) };
  const row = rows[at.row];

  const measure = useCallback(() => {
    const d = desk.current;
    if (!d) return;
    const css = getComputedStyle(d), colw = parseInt(css.getPropertyValue("--colw")) || 104, labelw = parseInt(css.getPropertyValue("--labelw")) || 340;
    const fit = Math.max(1, Math.floor((d.clientWidth - labelw - 4) / colw)), from = Math.max(0, Math.floor(d.scrollLeft / colw) - SPARE), to = Math.ceil((d.scrollLeft + d.clientWidth - labelw) / colw) + SPARE;
    setView((v) => (v.from === from && v.to === to && v.fit === fit && v.colw === colw && v.labelw === labelw ? v : { from, to, fit, colw, labelw }));
  }, []);
  useLayoutEffect(() => {
    measure();
    const seen = new ResizeObserver(measure);
    if (desk.current) seen.observe(desk.current);
    return () => seen.disconnect();
  }, [measure]);

  // the active cell stays in sight, right of the names and under the numbers
  const last = useRef("");
  useLayoutEffect(() => {
    const d = desk.current, key = `${at.col}/${at.row}`;
    if (!d || last.current === key) return;
    last.current = key;
    const left = at.col * view.colw, right = left + view.colw, wide = d.clientWidth - view.labelw;
    if (left < d.scrollLeft) d.scrollLeft = left; else if (right > d.scrollLeft + wide) d.scrollLeft = right - wide + 2;
    const tr = d.querySelector<HTMLTableRowElement>(`tr[data-r="${at.row}"]`), head = d.querySelector("thead")?.clientHeight ?? 23;
    if (tr) { if (tr.offsetTop - head < d.scrollTop) d.scrollTop = tr.offsetTop - head; else if (tr.offsetTop + tr.offsetHeight > d.scrollTop + d.clientHeight) d.scrollTop = tr.offsetTop + tr.offsetHeight - d.clientHeight; }
    measure();
  });

  const commit = () => cell.current?.commit() ?? true;
  const focus = () => { if (cell.current) cell.current.focus(); else desk.current?.focus({ preventScroll: true }); };
  useImperativeHandle(typing, () => ({ commit, focus, edit: () => cell.current?.edit(), openList: () => cell.current?.openList() }));

  /** Down to the next field that can be typed; from the last one to the top of the next column. */
  const step = (back: boolean) => {
    let { col, row: r } = at;
    for (let i = 0; i <= rows.length; i++) {
      r += back ? -1 : 1;
      if (r >= rows.length) { r = 0; col++; }
      if (r < 0) { if (!col) return; r = rows.length - 1; col--; }
      if (canType(rows[r])) break;
    }
    onSpot({ col: Math.min(col, columns.length + (col > columns.length ? 0 : 1)), row: r });
  };
  const move = (dc: number, dr: number) => onSpot({ col: Math.min(Math.max(at.col + dc, 0), count - 1), row: Math.min(Math.max(at.row + dr, 0), rows.length - 1) });
  const keys = (e: KeyboardEvent, editing: boolean) => {
    if (e.ctrlKey || e.metaKey) return;
    if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); if (commit()) step(e.shiftKey); }
    else if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); if (commit()) move(0, e.key === "ArrowDown" ? 1 : -1); }
    else if ((e.key === "ArrowLeft" || e.key === "ArrowRight") && !editing) { e.preventDefault(); if (commit()) move(e.key === "ArrowRight" ? 1 : -1, 0); }
    else if (e.key === "F4" && row?.flags.o) { e.preventDefault(); if (commit()) onOpen(row, at.col); }
  };
  const pick = (col: number, r: number) => { if (col === at.col && r === at.row) return true; if (!commit()) return false; onSpot({ col, row: r }); return true; };

  const from = Math.min(view.from, Math.max(0, count - 1)), to = Math.min(view.to, count), drawn = Array.from({ length: Math.max(0, to - from) }, (_, i) => from + i);
  const value = (i: number, r: WorkRow) => waiting[`${columns[i]?.id ?? `new${i}`}|${r.key}`] ?? columns[i]?.cells[r.key] ?? "";
  const bad = new Set(wrong.map(Number)), chosen = columns[at.col];
  const pad = (w: number, key: string, Tag: "td" | "th") => (w > 0 ? <Tag key={key} className="tw-pad" style={{ width: w, minWidth: w, maxWidth: w }} /> : null);

  return (
    <div className="tw-desk" ref={desk} tabIndex={-1} onScroll={measure} data-screen={screen} onKeyDown={(e) => { if (e.target === desk.current) keys(e, false); }}>
      <table className="tw-grid" role="grid" aria-colcount={count}>
        <thead><tr><th className="tw-lab">ID No.</th>{pad(from * view.colw, "a", "th")}
          {drawn.map((i) => <th key={i} data-col={i} className={`${i === at.col ? "tw-on" : ""} ${bad.has(i + 1) ? "tw-bad" : ""}`} onClick={() => pick(i, at.row)}>{i + 1}</th>)}{pad((count - to) * view.colw, "z", "th")}</tr></thead>
        <tbody>{rows.map((r, ri) => (
          <tr key={r.key} data-r={ri} data-key={r.key}>
            <Label r={r} col={at.col} chosen={chosen} screen={screen} locked={locked} plus={plus} onPlus={onPlus} onHelp={onHelp} onOpen={() => { if (commit()) onOpen(r, at.col); }} onBox={(k, v) => onCell(at.col, k, v)} />
            {pad(from * view.colw, "a", "td")}
            {drawn.map((i) => {
              const c = columns[i], v = value(i, r), sel = i === at.col, now = sel && ri === at.row, wrongHere = !!c?.bad[r.key], open = now && canType(r) && !locked;
              const cls = `${r.flags.n && screen === "salary" ? "tw-n" : ""} ${sel && (r.flags.lock || r.flags.a || c?.auto.includes(r.key)) ? "tw-auto" : ""} ${sel ? "tw-sel" : ""} ${now ? `tw-now${open ? "" : " tw-lock"}` : ""} ${wrongHere ? "tw-bad" : ""}`;
              return (
                <td key={i} data-c={i} className={cls} title={wrongHere ? `${c?.bad[r.key]}${v ? `: ${v}` : ""}` : v} onMouseDown={(e) => { if (now) return; e.preventDefault(); if (pick(i, ri)) requestAnimationFrame(focus); }}
                  onDoubleClick={() => { if (r.flags.o) onOpen(r, i); else cell.current?.edit(); }} onContextMenu={(e) => { e.preventDefault(); if (pick(i, ri)) onContext(e.clientX, e.clientY); }}>
                  {open ? <Cell key={`${i}/${r.key}/${refused?.col === i && refused.key === r.key ? refused.n : ""}`} ref={cell} value={v} start={refused?.col === i && refused.key === r.key ? refused.text : undefined} label={`${r.label}, column ${i + 1}`}
                    items={r.list ? (lists[r.list] ?? []).map((x) => x.label) : null} free={!r.list || free.includes(r.list)} more={!!r.flags.o || (screen === "challan" && r.key === "section" && / \+ \d+ more$/.test(v))}
                    onOpen={() => onOpen(r, i)} onTake={(text) => onCell(i, r.key, text)} onTaken={() => step(false)} onSay={onSay} onKeys={keys} /> : v}
                </td>);
            })}{pad((count - to) * view.colw, "z", "td")}
          </tr>))}</tbody>
      </table>
    </div>
  );
}

function Label({ r, col, chosen, screen, locked, plus, onPlus, onHelp, onOpen, onBox }: { r: WorkRow; col: number; chosen: WorkColumn | undefined; screen: WorkScreen; locked: boolean; plus: boolean; onPlus: () => void; onHelp: (key: string) => void; onOpen: () => void; onBox: (key: string, v: string) => void }) {
  if (r.flags.plus) return <th className="tw-lab tw-head"><div className="tw-in"><button type="button" className="tw-q" aria-expanded={plus} aria-label={r.label} onClick={onPlus}>{plus ? "−" : "+"}</button><span>{r.label}</span></div></th>;
  const box = r.flags.box, rate = box && box !== "no" ? String(chosen?.box[box] ?? "") : "";  // without a figure the box says 0%
  return (
    <th className="tw-lab" scope="row"><div className="tw-in">
      <span className={r.flags.i ? "tw-i1" : ""} title={r.label}>{r.label}</span>
      {box === "no" && <span className="tw-box tw-no" title="The number of the selected column">{col + 1}</span>}
      {box && box !== "no" && <RateBox key={`${chosen?.id ?? col}${rate}`} value={rate} title={box === "cess" ? "Cess in %. Type here to change it." : "Rate of the selected column in %. Type here to change it."} disabled={locked || !chosen} onTake={(v) => onBox(`box.${box}`, v)} />}
      <span className="tw-end">
        {(r.flags.o || (screen === "challan" && r.key === "section" && chosen)) && <button type="button" className="tw-open" title="Open the window" onClick={onOpen}>...</button>}
        {r.flags.h && <button type="button" className="tw-q" title="Help" aria-label={`Help: ${r.label}`} onClick={() => onHelp(r.key)}>?</button>}
        <span className="tw-star">{r.flags.r ? "*" : ""}</span>
      </span></div></th>
  );
}

function RateBox({ value, title, disabled, onTake }: { value: string; title: string; disabled: boolean; onTake: (v: string) => void }) {
  const [text, setText] = useState(value), [on, setOn] = useState(false);
  const take = () => { const v = text.replace("%", "").trim(); setOn(false); if (v !== value) onTake(v); };
  return <input className="tw-box" aria-label={title} title={title} inputMode="decimal" disabled={disabled} value={on ? text : `${text || 0}%`} onFocus={(e) => { setOn(true); const b = e.currentTarget; requestAnimationFrame(() => b.select()); }} onChange={(e) => setText(e.target.value)} onBlur={take}
    onKeyDown={(e) => { e.stopPropagation(); if (e.key === "Enter") { e.preventDefault(); e.currentTarget.blur(); } if (e.key === "Escape") setText(value); }} />;
}

export interface CellHandle { commit: () => boolean; focus: () => void; edit: () => void; openList: () => void }

/** The active cell. Its text is marked as a whole, so typing replaces it; F2 puts the cursor behind it. */
export function Cell({ value, start, label, items, free, more, onOpen, onTake, onTaken, onSay, onKeys, ref }: {
  value: string; /** a text that was refused, shown again */ start?: string; label: string; items: string[] | null; free: boolean; more?: boolean; onOpen?: () => void; onTake: (text: string) => void; onTaken: () => void; onSay: (text: string) => void;
  onKeys: (e: KeyboardEvent, editing: boolean) => void; ref: Ref<CellHandle>;
}) {
  const input = useRef<HTMLInputElement>(null), around = useRef<HTMLDivElement>(null);
  const [text, setText] = useState(start ?? value);
  const [editing, setEditing] = useState(false);
  const typed = useRef(start !== undefined);
  const sent = useRef(value);
  useEffect(() => { if (!typed.current) { setText(value); sent.current = value; } }, [value]);
  const take = (given: string): boolean => {
    const t = given.trim();
    if (t === sent.current.trim()) { typed.current = false; return true; }
    if (items && t && !free && !items.some((x) => same(x, t))) {
      const begins = items.filter((x) => x.toLowerCase().startsWith(`${t.toLowerCase()} - `)); // the number alone is enough
      if (begins.length !== 1) { onSay("Choose a value from the list."); requestAnimationFrame(() => { input.current?.focus(); input.current?.select(); }); return false; }
    }
    typed.current = false; sent.current = t;
    onTake(t);
    return true;
  };
  const drop = useDrop(around as RefObject<HTMLElement>, items ?? [], value, (x) => { setText(x); typed.current = true; if (take(x)) onTaken(); });
  const mark = () => { input.current?.focus({ preventScroll: true }); input.current?.select(); };
  useImperativeHandle(ref, () => ({
    commit: () => { const x = drop.open && typed.current && !free ? drop.chosen() || text : text; drop.hide(); return take(x); },
    focus: mark, edit: () => { setEditing(true); const i = input.current; i?.focus(); i?.setSelectionRange(i.value.length, i.value.length); }, openList: () => { mark(); if (items) drop.show(); else onOpen?.(); },
  }));
  useLayoutEffect(mark, []);
  return (
    <div className="tw-cell" ref={around}>
      <input ref={input} data-cell aria-label={label} value={text} autoComplete="off" spellCheck={false}
        onChange={(e) => { typed.current = true; setText(e.target.value); if (items) drop.typed(e.target.value); setEditing(true); }}
        onBlur={(e) => { if (!around.current?.contains(e.relatedTarget as Node | null)) drop.hide(); }}
        onKeyDown={(e) => {
          if (items && drop.key(e)) return;
          if (e.key === "F2") { e.preventDefault(); setEditing(true); const i = e.currentTarget; i.setSelectionRange(i.value.length, i.value.length); return; }
          if (e.key === "Escape") { e.stopPropagation(); typed.current = false; setEditing(false); setText(value); sent.current = value; requestAnimationFrame(() => input.current?.select()); return; }
          onKeys(e, editing);
        }} />
      {items && !more && <button type="button" tabIndex={-1} title="Open the list (F4)" aria-label={`${label}: open the list`} onMouseDown={(e) => { e.preventDefault(); if (drop.open) drop.hide(); else { mark(); drop.show(); } }}>▼</button>}
      {more && onOpen && <button type="button" tabIndex={-1} title="Open the window (F4)" aria-label={`${label}: open the window`} onMouseDown={(e) => e.preventDefault()} onClick={onOpen}>...</button>}
      {drop.box}
    </div>
  );
}
