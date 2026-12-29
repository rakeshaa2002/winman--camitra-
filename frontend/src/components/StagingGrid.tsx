// What an import is about to do, as a spreadsheet: move with the arrows, type over a cell, mark a block, copy, paste and fill
// down, formulas in the rows that add others up, undo. Every change goes to the server at once and is on record there; what
// a line is worth and where it goes comes back from it. The same grid shows two lists against each other (GSTR-2B and the
// books, a colour for each), and an empty sheet to type purchases into.
import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { dmy, inr } from "../format";
import type { CellChange, GridColumn, ListOption, StagedBlock, StagedLine } from "../gstApi";
import { RowMenu, cut } from "./CellGrid";
import CellList from "./CellList";
import { LONG, nearRows, useNear } from "./useNear";

type Cell = { r: number; c: number };
type Editing = Cell & { text: string; typed: boolean; /** with its list open */ open?: boolean };
/** here: the cell is left, and the table keeps the keyboard */
type Move = "down" | "up" | "right" | "left" | "stay" | "here" | "fill";
const WHY = "_why";
const NUMBERS = new Set(["amount", "quantity", "number", "rate"]);
const WIDTH: Record<string, number> = { text: 124, gstin: 158, date: 96, amount: 112, quantity: 84, number: 84, rate: 78, state: 150, yesno: 88, choice: 168, customer: 190, supplier: 190, item: 180, span: 110, unit: 120, why: 300 };
/** Two lists side by side have many columns, and the first ones stay in sight: those are no wider than they have to be. */
const NARROW: Record<string, number> = { supplier_name: 150, supplier_gstin: 142, doc_no: 116, remarks: 220, mismatch: 126, origin: 72, doc_kind: 118, source_form: 122, filed: 84, suggested: 92, total_tax: 100 };
const widthOf = (c: GridColumn) => (c.kind === "rate" && c.hint ? 104 : c.name.endsWith("_name") || c.name === "description" ? 190 : Math.max(WIDTH[c.kind] ?? 112, c.label.length > 30 ? 190 : 0)); // a long heading would make the row of headings high
const plain = (v: string) => (/^-?\d+\.\d*$/.test(v) ? v.replace(/\.?0+$/, "") : v);
const isFormula = (v: string) => v.startsWith("=");
const isNew = (key: string) => key.startsWith("new"); // a row that is in no list yet
const SPARE = 15; // empty lines below the last one of a sheet to type in
const blank = (key: string): StagedLine => ({ key, kind: "line", cells: {}, formulas: null, raw: [], used: [], doc: "", problem: "", todo: "", reason: "", final: false, asked: [], dropped: false, late: false, can_late: false, typed: [], place: "", state: "", changes: [], notes: [], goes_to: "" });

/** The lines as they are drawn. On a sheet to type in every line keeps its number, those in between that are empty too. */
function linesOf({ rows, sheet }: StagedBlock): StagedLine[] {
  if (!sheet) return rows;
  const by = new Map(rows.map((r) => [r.key, r])), last = rows.reduce((n, r) => Math.max(n, Number(r.key.slice(sheet.prefix.length))), 0);
  return Array.from({ length: Math.min(sheet.most, last + SPARE) }, (_, i) => by.get(`${sheet.prefix}${i + 1}`) ?? blank(`${sheet.prefix}${i + 1}`));
}

/** The text of a cell as it is typed: a formula, not what it comes to. */
const textOf = (r: StagedLine, c: GridColumn, p?: Record<string, string>) => (c.name === WHY ? r.problem : p?.[c.name] ?? r.formulas?.[c.name] ?? r.cells[c.name] ?? "");
function format(c: GridColumn, v: string): string {
  if (v === "") return "";
  if (isFormula(v)) return "…";
  if (c.options.length) return c.options.find((o) => o.value === v)?.label ?? v;
  if (c.kind === "amount") return /^-?[\d.]+$/.test(v) ? inr(v, { paise: /[1-9]/.test(v.split(".")[1] ?? "") }) : v;
  if (c.kind === "date") return /^\d{4}-/.test(v) ? dmy(v) : v;
  if (c.kind === "rate") return /^[\d.]+$/.test(v) ? `${plain(v)}%` : v;
  return NUMBERS.has(c.kind) ? plain(v) : v;
}
const shown = (r: StagedLine, c: GridColumn, p?: Record<string, string>) => format(c, p?.[c.name] ?? (c.name === WHY ? r.problem : r.cells[c.name] ?? ""));

/** What was typed, as one of the list: "kar" is Karnataka. What fits nothing is left to the server, which says why not. */
function chosen(c: GridColumn, text: string): string {
  const t = text.trim().toLowerCase();
  if (!c.options.length || !t || c.kind === "rate") return text.trim();
  if (c.kind === "supplier") return c.options.find((o) => o.label.toLowerCase() === t)?.value ?? text.trim(); // one who is not in the list can be typed
  const same = c.options.find((o) => o.value.toLowerCase() === t || o.label.toLowerCase() === t) ?? c.options.find((o) => o.label.toLowerCase().startsWith(t));
  const inside = same ? [] : c.options.filter((o) => o.label.toLowerCase().includes(t));
  return same?.value ?? (inside.length === 1 ? inside[0].value : text.trim());
}

/** What can be taken back in this grid, for buttons outside it. */
export interface Stack { undo: boolean; redo: boolean; back: (redo: boolean) => void }

export default function StagingGrid({ block, tab, onChange, onActive, onInsert, onDone, onStack, across, foot, onRemove, onPasteWindow }: {
  block: StagedBlock; tab: string; onChange: (changes: CellChange[]) => Promise<boolean>;
  onActive: (row: StagedLine | null, text: string) => void;
  /** While a formula is written: how a record of the document gets into it. */
  onInsert: (put: ((text: string) => void) | null) => void;
  /** Esc: on to what comes after the table. */
  onDone: () => void;
  onStack?: (s: Stack) => void;
  /** In a window of the return: Enter goes to the right as Tab does, and then to the next row. */
  across?: boolean;
  /** Below the rows, inside the table. */
  foot?: React.ReactNode;
  /** Takes rows out for good. With it a click with the right button opens the list of what can be done with them. */
  onRemove?: (rows: StagedLine[]) => void;
  onPasteWindow?: (add: boolean) => void;
}) {
  const box = useRef<HTMLDivElement>(null), table = useRef<HTMLTableElement>(null);
  const columns = useMemo(() => {
    const why: GridColumn = { name: WHY, label: tab === "out" ? "Why it is not taken in" : "What is missing or wrong", kind: "why", options: [], read_only: true, asked: false, hint: "" };
    if (tab !== "fix" && tab !== "out" || block.formulas) return block.columns;
    const [first, ...rest] = block.columns; // what the preparer has to fill in comes beside whom it is about, not at the far end
    const who = rest.filter((c) => c.name.startsWith("counterparty")), asked = tab === "fix" ? rest.filter((c) => c.asked) : [];
    return [first, why, ...who, ...asked, ...rest.filter((c) => !who.includes(c) && !asked.includes(c))];
  }, [block.columns, block.formulas, tab]);
  const rows = useMemo(() => linesOf(block), [block.rows, block.sheet]), last = rows.length - 1, sheet = block.sheet; // eslint-disable-line react-hooks/exhaustive-deps
  const [at, setAt] = useState<Cell>({ r: 0, c: 0 });
  const [to, setTo] = useState<Cell>({ r: 0, c: 0 }); // the other corner of what is marked
  const [edit, setEdit] = useState<Editing | null>(null);
  const [pending, setPending] = useState<Record<string, Record<string, string>>>({});
  const [focused, setFocused] = useState(false);
  const undo = useRef<{ back: CellChange[]; again: CellChange[] }[]>([]), redo = useRef<{ back: CellChange[]; again: CellChange[] }[]>([]);
  const dragging = useRef(false);
  const area = { top: Math.min(at.r, to.r), bottom: Math.min(last, Math.max(at.r, to.r)), left: Math.min(at.c, to.c), right: Math.max(at.c, to.c) };
  const many = area.top !== area.bottom || area.left !== area.right;
  const row = rows[Math.min(at.r, last)] as StagedLine | undefined, column = columns[at.c];
  const can = (r: StagedLine, c: GridColumn) => block.editable && !c.read_only && !r.dropped && (r.can ? r.can.includes(c.name) : r.open !== false) && (!r.formulas || c.name in r.formulas);
  const [menu, setMenu] = useState<{ x: number; y: number; sub?: boolean } | null>(null);
  /** The line a new row with this place is: the empty one at the end, or one further down that a paste makes. */
  const further = (r: number): StagedLine => rows[r] ?? { ...blank(sheet ? `${sheet.prefix}${r + 1}` : `new${block.spare!.next + r - last}`), can: block.spare?.can };

  useEffect(() => { onActive(row ?? null, !row || !column ? "" : column.options.length ? format(column, textOf(row, column, pending[row.key])) : textOf(row, column, pending[row.key])); }, [row, column, pending]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (at.r > last) go({ r: Math.max(0, last), c: at.c }); }, [last]); // eslint-disable-line react-hooks/exhaustive-deps
  // the row the cursor is on stays the same one when others come before it, or when it moves itself
  const on = useRef(""), drawn_ = useRef(rows);
  useEffect(() => {
    if (drawn_.current !== rows && !sheet && on.current && rows[at.r]?.key !== on.current && !edit) {
      const r = rows.findIndex((x) => x.key === on.current);
      if (r >= 0) { drawn_.current = rows; go({ r, c: at.c }); return; }
    }
    drawn_.current = rows; on.current = rows[at.r]?.key ?? "";
  }, [rows, at.r]); // eslint-disable-line react-hooks/exhaustive-deps

  // ------------------------------------------------------------ sending
  const send = async (changes: CellChange[], record = true) => {
    if (!changes.length) return true;
    record = record && !changes.some((x) => isNew(x.key)); // what is only being typed is taken back by typing
    const cells = changes.filter((x) => "column" in x);
    if (cells.length) setPending((p) => { const n = { ...p }; cells.forEach((x) => { n[x.key] = { ...n[x.key], [x.column]: x.value }; }); return n; });
    if (record) {
      const by = new Map(rows.map((r) => [r.key, r]));
      redo.current = [];
      undo.current.push({ again: changes, back: changes.map((x) => { const r = by.get(x.key) ?? blank(x.key); return "column" in x ? { key: x.key, column: x.column, value: r.formulas?.[x.column] ?? r.cells[x.column] ?? "" } : "dropped" in x ? { key: x.key, dropped: r.dropped } : { key: x.key, late: r.late }; }) });
    }
    const ok = await onChange(changes);
    if (cells.length) setPending((p) => {
      const n = { ...p };
      cells.forEach((x) => { if (n[x.key]?.[x.column] === x.value) { const { [x.column]: _, ...rest } = n[x.key]; if (Object.keys(rest).length) n[x.key] = rest; else delete n[x.key]; } });
      return n;
    });
    if (!ok && record) undo.current.pop();
    if (record) tell();
    return ok;
  };
  const back = async (again: boolean) => {
    const from = again ? redo : undo, to = again ? undo : redo, x = from.current.pop();
    if (x) (await send(again ? x.again : x.back, false) ? to : from).current.push(x);
    tell();
  };
  const held = useRef(back);
  held.current = back;
  const tell = () => onStack?.({ undo: undo.current.length > 0, redo: redo.current.length > 0, back: (again) => { held.current(again); } });
  useEffect(tell, []); // eslint-disable-line react-hooks/exhaustive-deps
  /** One value for every cell of the marked block that can be typed in. */
  const fill = (value: string) => {
    const out: CellChange[] = [];
    for (let r = area.top; r <= area.bottom; r++) for (let c = area.left; c <= area.right; c++) if (can(rows[r], columns[c])) out.push({ key: rows[r].key, column: columns[c].name, value: chosen(columns[c], value) });
    send(out);
  };
  const marked = () => rows.slice(area.top, area.bottom + 1);
  /** Takes lines out: left out of an import, or emptied on a sheet to type in. */
  const without = (of: StagedLine[]) => send(sheet ? of.flatMap((r) => columns.filter((c) => can(r, c) && textOf(r, c, pending[r.key])).map((c) => ({ key: r.key, column: c.name, value: "" }))) : of.filter((r) => !r.dropped).map((r) => ({ key: r.key, dropped: true })));

  // ------------------------------------------------------------ moving
  const go = useCallback((cell: Cell, extend = false) => {
    const next = { r: Math.max(0, Math.min(last, cell.r)), c: Math.max(0, Math.min(columns.length - 1, cell.c)) };
    if (!extend) setAt(next);
    setTo(next);
    setTimeout(() => {
      const el = table.current?.querySelector<HTMLElement>(`td[data-r="${next.r}"][data-c="${next.c}"]`);
      if (el) return el.scrollIntoView({ block: "nearest", inline: "nearest" });
      const body = table.current?.tBodies[0], wrap = box.current?.querySelector<HTMLElement>(".grid-scroll"); // not drawn: far away in a long table
      if (body && wrap) wrap.scrollTop = next.r * (body.querySelector<HTMLElement>("tr.text-row")?.offsetHeight || 29) - wrap.clientHeight / 2;
    }, 0);
  }, [last, columns.length]);
  const begin = (cell: Cell, text?: string, open?: boolean) => {
    const r = rows[cell.r], c = columns[cell.c];
    if (!r || !c || !can(r, c)) return;
    const held = textOf(r, c, pending[r.key]);
    if (text !== undefined && c.kind === "yesno") { // y or n is enough
      const hit = c.options.find((o) => o.label.toLowerCase().startsWith(text.toLowerCase()));
      if (hit) { send([{ key: r.key, column: c.name, value: hit.value }]); return; }
    }
    setEdit({ ...cell, text: text ?? (c.kind === "date" ? format(c, held) : plain(held)), typed: text !== undefined, open });
  };
  /** The next cell that can be typed in: to the right, and at the end of the row in the row below. */
  const beside = (from: Cell, step: 1 | -1): Cell | null => {
    for (let r = from.r, c = from.c + step; r >= 0 && r <= last; r += step, c = step > 0 ? 0 : columns.length - 1) for (; c >= 0 && c < columns.length; c += step) if (can(rows[r], columns[c])) return { r, c };
    return null;
  };
  const sideways = (from: Cell, step: 1 | -1) => { const next = beside(from, step); if (next) go(next); else if (step > 0) onDone(); };
  const finish = (text: string, move: Move, entry?: ListOption) => {
    const e = edit;
    if (!e) return;
    setEdit(null);
    if (move !== "stay") box.current?.focus();
    const r = rows[e.r], c = columns[e.c], value = entry?.value ?? chosen(c, text), held = textOf(r, c, pending[r.key]);
    if (move === "fill") fill(value);
    else if (entry?.fills) send(Object.entries(entry.fills).filter(([name]) => name === c.name || can(r, columns.find((x) => x.name === name) ?? c)).map(([column, v]) => ({ key: r.key, column, value: v })));
    else if (value !== held && value !== (c.kind === "date" ? format(c, held) : plain(held))) send([{ key: r.key, column: c.name, value }]);
    if (across && (move === "down" || move === "right" || move === "up" || move === "left")) sideways(e, move === "down" || move === "right" ? 1 : -1);
    else if (move === "down" || move === "up") go({ r: e.r + (move === "down" ? 1 : -1), c: e.c });
    else if (move === "right" || move === "left") go({ r: e.r, c: e.c + (move === "right" ? 1 : -1) });
  };
  const now = useRef(finish);
  now.current = finish;
  const onFinish = useCallback((text: string, move: Move, entry?: ListOption) => now.current(text, move, entry), []); // the same one each time, so that only the rows that changed are drawn again
  const cancel = useCallback(() => { setEdit(null); box.current?.focus(); }, []);
  const opens = useRef(begin);
  opens.current = begin;
  const onOpen = useCallback((r: number, c: number) => { box.current?.focus({ preventScroll: true }); opens.current({ r, c }, undefined, true); }, []);

  const onKey = (e: React.KeyboardEvent) => {
    if (edit || !rows.length) return;
    const ctrl = e.ctrlKey || e.metaKey, from = e.shiftKey ? to : at;
    const step = (r: number, c: number) => { e.preventDefault(); go({ r: from.r + r, c: from.c + c }, e.shiftKey); };
    if (e.key === "F4" || (e.key === "ArrowDown" && e.altKey)) { e.preventDefault(); if (column?.options.length) { e.stopPropagation(); begin(at, undefined, true); } return; }
    if (e.key === "ArrowDown") return ctrl ? step(last, 0) : step(1, 0);
    if (e.key === "ArrowUp") return ctrl ? step(-last, 0) : step(-1, 0);
    if (e.key === "ArrowRight") return ctrl ? step(0, columns.length) : step(0, 1);
    if (e.key === "ArrowLeft") return ctrl ? step(0, -columns.length) : step(0, -1);
    if (e.key === "PageDown") return step(15, 0);
    if (e.key === "PageUp") return step(-15, 0);
    if (e.key === "Home") return step(ctrl ? -last : 0, -columns.length);
    if (e.key === "End") return step(ctrl ? last : 0, columns.length);
    if (across && (e.key === "Tab" || e.key === "Enter")) { const next = beside(at, e.shiftKey ? -1 : 1); if (next) { e.preventDefault(); return go(next); } if (e.key === "Enter") { e.preventDefault(); onDone(); } return; }
    if (e.key === "Tab" && !(e.shiftKey ? at.c === 0 : at.c === columns.length - 1)) { e.preventDefault(); return go({ r: at.r, c: at.c + (e.shiftKey ? -1 : 1) }); }
    if (e.key === "Escape") { if (many) setTo(at); else onDone(); e.preventDefault(); return e.stopPropagation(); }
    if (e.key === "Enter" || e.key === "F2") { e.preventDefault(); if (!e.repeat) begin(at); return; }
    if (e.key === "Delete" && ctrl) { e.preventDefault(); if (onRemove) onRemove(marked()); else if (!block.sides) without(marked()); return; }
    if (e.key === "Delete" || e.key === "Backspace") { e.preventDefault(); return fill(""); }
    if (ctrl && (e.key.toLowerCase() === "z" || e.key.toLowerCase() === "y")) { e.preventDefault(); back(e.key.toLowerCase() === "y" || e.shiftKey); return; }
    if (ctrl && e.key.toLowerCase() === "a") { e.preventDefault(); setAt({ r: 0, c: 0 }); return setTo({ r: last, c: columns.length - 1 }); }
    if (ctrl && e.key.toLowerCase() === "d") {
      e.preventDefault();
      const out: CellChange[] = [], top = many || at.r === 0 ? area.top : at.r - 1; // one cell: from the one above it
      for (let c = area.left; c <= area.right; c++) { const value = textOf(rows[top], columns[c], pending[rows[top].key]); for (let r = top + 1; r <= area.bottom; r++) if (can(rows[r], columns[c])) out.push({ key: rows[r].key, column: columns[c].name, value }); }
      return void send(out);
    }
    if (e.key.length === 1 && !ctrl && !e.altKey) { e.preventDefault(); begin(at, e.key); }
  };
  const onCopy = (e: React.ClipboardEvent) => {
    if (edit || !rows.length) return;
    e.preventDefault();
    e.clipboardData.setData("text/plain", asText());
  };
  const asText = (whole = false) => { // whole: the rows, not only the marked cells of them
    const from = whole ? 0 : area.left, to = whole ? columns.length - 1 : area.right;
    return marked().map((r) => columns.slice(from, to + 1).map((c) => { const v = pending[r.key]?.[c.name] ?? (c.name === WHY ? r.problem : r.cells[c.name] ?? ""); return c.options.length || c.kind === "date" ? format(c, v) : plain(v); }).join("\t")).join("\n");
  };
  const onPaste = (e: React.ClipboardEvent) => {
    const lines = cut(e.clipboardData.getData("text/plain"));
    if (!rows.length || (edit && !several(lines))) return; // several cells are never the text of the one that is being typed in
    e.preventDefault();
    pasted(lines, area.left);
  };
  const pasted = (lines: string[][], left: number) => {
    if (lines.length === 1 && lines[0].length === 1) return fill(lines[0][0]);
    const out: CellChange[] = [];
    const high = many ? Math.max(area.bottom - area.top + 1, lines.length) : lines.length; // a marked block that is longer is filled by repeating
    const end = sheet ? sheet.most - 1 : block.spare ? last + 1999 : last; // a sheet to type in grows with what is pasted
    for (let i = 0; i < high && area.top + i <= end; i++) lines[i % lines.length].forEach((v, j) => {
      const r = further(area.top + i), c = columns[left + j];
      if (c && can(r, c)) out.push({ key: r.key, column: c.name, value: chosen(c, v) });
    });
    setTo({ r: Math.min(end, area.top + high - 1), c: Math.min(columns.length - 1, left + lines[0].length - 1) });
    send(out);
  };

  // ------------------------------------------------------------ the mouse
  const cellAt = (e: React.MouseEvent): Cell | null => { const td = (e.target as HTMLElement).closest<HTMLElement>("td[data-r]"); return td ? { r: Number(td.dataset.r), c: Number(td.dataset.c) } : null; };
  const onDown = (e: React.MouseEvent) => {
    if ((e.target as HTMLElement).closest("button, input, select")) return;
    const cell = cellAt(e);
    if (!cell || e.button !== 0) return;
    e.preventDefault();
    if (edit) (document.activeElement as HTMLElement | null)?.blur();
    const again = !edit && !many && focused && cell.r === at.r && cell.c === at.c && !e.shiftKey;
    box.current?.focus({ preventScroll: true });
    if (again) return begin(cell);
    if (e.shiftKey) return setTo(cell);
    setAt(cell); setTo(cell);
    dragging.current = true;
  };
  const onContext = (e: React.MouseEvent) => {
    const cell = cellAt(e);
    if (!onRemove || edit || !cell) return;
    e.preventDefault();
    if (cell.r < area.top || cell.r > area.bottom) { setAt(cell); setTo(cell); }
    setMenu({ x: e.clientX, y: e.clientY });
  };
  const done = (what: string) => {
    setMenu(null);
    box.current?.focus({ preventScroll: true });
    if (what === "insert") go({ r: last, c: 0 });
    else if (what === "delete") onRemove!(marked());
    else if (what === "copy" || what === "cut") { navigator.clipboard?.writeText(asText(true)).catch(() => undefined); if (what === "cut") onRemove!(marked()); }
    else if (what === "paste") navigator.clipboard?.readText().then((t) => (t ? pasted(cut(t), 0) : onPasteWindow?.(true)), () => onPasteWindow?.(true));
    else onPasteWindow?.(what === "excel-add");
  };
  useEffect(() => { const up = () => { dragging.current = false; }; window.addEventListener("mouseup", up); return () => window.removeEventListener("mouseup", up); }, []);

  const near = useNear(table, rows.length), long = rows.length > LONG;
  const drawn = (i: number) => !long || (i >= near.from && i < near.to) || i === edit?.r;
  const drop = useCallback((key: string, dropped: boolean) => { if (sheet) without(rows.filter((r) => r.key === key)); else send([{ key, dropped }]); }, [rows]); // eslint-disable-line react-hooks/exhaustive-deps
  const end = block.sides ? 12 : 38, begin_ = block.bare ? 26 : block.sides ? 62 : 74, wide = (c: GridColumn) => (block.sides && NARROW[c.name]) || widthOf(c); // two lists side by side have nothing to take out
  const width = columns.reduce((n, c) => n + wide(c), begin_ + end);
  /** How far from the left the columns stand that do not scroll away. */
  const stuck = useMemo(() => { let x = begin_; return columns.slice(0, block.fixed ?? 0).map((c) => { const at = x; x += wide(c); return at; }); }, [columns, block.fixed]); // eslint-disable-line react-hooks/exhaustive-deps
  const free = stuck.length ? stuck[stuck.length - 1] + wide(columns[stuck.length - 1]) : begin_;
  return (
    <div className={`staging${focused ? " focused" : ""}`} ref={box} tabIndex={0} role="grid" aria-label={block.title || "Lines of the import"} aria-rowcount={rows.length} aria-multiselectable aria-activedescendant={row ? `${block.key}-${at.r}-${at.c}` : undefined}
         onKeyDown={onKey} onCopy={onCopy} onPaste={onPaste} onFocus={() => setFocused(true)} onBlur={(e) => { if (!box.current?.contains(e.relatedTarget as Node)) setFocused(false); }}>
      <div className={`grid-scroll${long ? " long" : ""}`} style={{ "--stuck": `${free}px` } as React.CSSProperties}>
        <table className={`grid-table staging-table${block.sides ? " sides" : ""}`} ref={table} style={{ minWidth: width }} role="presentation">
          <colgroup><col style={{ width: begin_ }} />{columns.map((c) => <col key={c.name} style={{ width: wide(c) }} />)}<col style={{ width: end }} /></colgroup>
          <thead><tr role="row"><th role="columnheader">{block.sides ? block.side_label ?? "From" : "State"}</th>{columns.map((c, i) => (
            <th key={c.name} role="columnheader" style={{ left: stuck[i] }} className={`${NUMBERS.has(c.kind) ? "num" : ""}${c.asked ? " asked" : ""}${stays(i, stuck)}`} title={c.hint || (c.asked ? "The document does not say this. You fill it in." : undefined)}
                onMouseDown={(e) => { e.preventDefault(); box.current?.focus({ preventScroll: true }); setAt({ r: 0, c: i }); setTo({ r: last, c: i }); }}>{c.above && <span className="over">{c.above}</span>}{c.label}{(c.hint || c.asked) && <span className="hint-mark" aria-hidden>?</span>}</th>))}<th aria-label={block.sides ? undefined : sheet ? "Clear" : "Leave out"} /></tr></thead>
          <tbody onMouseDown={onDown} onContextMenu={onContext} onMouseOver={(e) => { if (dragging.current) { const c = cellAt(e); if (c) setTo(c); } }}>
            {nearRows(rows.length, drawn).map((n) => {
              if ("skip" in n) return <tr key={`skipped${n.at}`} className="skipped" aria-hidden style={{ height: n.skip * near.height }}><td colSpan={columns.length + 2} /></tr>;
              const r = rows[n.row], inside = n.row >= area.top && n.row <= area.bottom;
              return <Line key={r.key} id={block.key} row={r} r={n.row} tab={tab} kind={block.sides ? "sides" : sheet ? "sheet" : "import"} columns={columns} stuck={stuck} open={block.editable && (!!r.can || r.open !== false)} pend={pending[r.key]} from={inside ? area.left : -1} to={inside ? area.right : -1} active={n.row === at.r ? at.c : -1} onDrop={drop}
                           edit={edit?.r === n.row ? edit : null} onFinish={onFinish} onCancel={cancel} onInsert={onInsert} onOpen={onOpen} />;
            })}
            {!rows.length && <tr><td colSpan={columns.length + 2} className="muted">Nothing here.</td></tr>}
          </tbody>
          {rows.length > (block.spare ? 2 : 1) && Object.keys(block.total).length > 0 && <tfoot><tr><td>{!block.bare && <span className="txt-left">Total</span>}</td>{columns.map((c, i) => <td key={c.name} style={{ left: stuck[i] }} className={`num${stays(i, stuck)}`}>{block.bare && i === 0 ? <span className="txt-left">Total</span> : c.name in block.total ? format(c, block.total[c.name]) || "0" : ""}</td>)}<td /></tr></tfoot>}
        </table>
      </div>
      {foot}
      {menu && <RowMenu x={menu.x} y={menu.y} sub={menu.sub} onSub={(sub) => setMenu({ ...menu, sub })} busy={false} locked={!block.spare} canDelete={!!block.spare && marked().some((r) => r.tone === "books")} run={done} onClose={() => { setMenu(null); box.current?.focus({ preventScroll: true }); }} />}
    </div>
  );
}

function stateOf(r: StagedLine, tab: string): [string, string] {
  if (r.side) return ["whose", r.side];
  if (r.dropped) return ["out", "Left out"];
  if (r.problem) return r.final ? ["out", "Not taken"] : ["open", "To do"];
  if (tab === "fix") return ["done", "Ready"];
  return ({ NEW: ["new", "New"], SAME: ["same", "Same"], DIFFERS: ["differs", "Differs"], "": ["", ""] } as Record<string, [string, string]>)[r.state];
}

/** The class of a column that stays where it is when the others scroll. */
const stays = (i: number, stuck: number[]) => (i < stuck.length ? ` stuck${i ? " more" : ""}${i === stuck.length - 1 ? " last" : ""}` : "");

interface LineProps {
  id: string; row: StagedLine; r: number; tab: string; /** an import, a sheet to type in, or two lists side by side */ kind: "import" | "sheet" | "sides"; columns: GridColumn[]; stuck: number[]; open: boolean; pend?: Record<string, string>; from: number; to: number; active: number; edit: Editing | null;
  onDrop: (key: string, dropped: boolean) => void; onFinish: (text: string, move: Move, entry?: ListOption) => void; onCancel: () => void; onInsert: (put: ((text: string) => void) | null) => void; /** the list of a cell */ onOpen: (r: number, c: number) => void;
}

const Line = memo(function Line({ id, row, r, tab, kind, columns, stuck, open, pend, from, to, active, edit, onDrop, onFinish, onCancel, onInsert, onOpen }: LineProps) {
  const [state, said] = stateOf(row, tab);
  return (
    <tr role="row" aria-rowindex={r + 1} className={`text-row${row.dropped ? " dropped" : ""}${row.tone ? ` tone-${row.tone}` : ""}${row.pair_end ? " pair-end" : ""}`} data-row={row.key}>
      <td className={`state ${state}`} title={[row.problem, row.goes_to && !row.problem ? `Goes to: ${row.goes_to}` : "", ...row.notes].filter(Boolean).join("\n") || undefined}>{said || (kind === "sheet" ? <span className="muted">{r + 1}</span> : "")}{row.notes.length > 0 && !row.problem && <span className="note-mark" aria-label="See the note below the table"> !</span>}</td>
      {columns.map((c, i) => {
        const shut = !open || c.read_only || (row.can ? !row.can.includes(c.name) : false), formula = !!row.formulas && c.name in row.formulas, missing = row.asked.includes(c.name) && pend?.[c.name] === undefined;
        return (
          <td key={c.name} id={`${id}-${r}-${i}`} role="gridcell" data-r={r} data-c={i} data-col={c.name} aria-selected={i >= from && i <= to} aria-readonly={shut} style={i < stuck.length ? { left: stuck[i] } : undefined}
              className={`${NUMBERS.has(c.kind) ? "num" : ""}${stays(i, stuck)}${i >= from && i <= to ? " marked" : ""}${i === active ? " active" : ""}${missing ? " missing" : ""}${row.broke?.includes(c.name) ? " broke" : ""}${row.typed.includes(c.name) ? " typed" : ""}${formula ? " formula" : ""}${shut ? " fixed" : ""}${pend?.[c.name] !== undefined ? " sending" : ""}${c.kind === "why" ? " why" : ""}`}>
            {edit?.c === i ? c.options.length && !formula ? <Picking column={c} start={edit.text} typed={edit.typed} open={!!edit.open || edit.typed} onFinish={onFinish} onCancel={onCancel} /> : <Editor column={c} start={edit.text} typed={edit.typed} formula={formula} onFinish={onFinish} onCancel={onCancel} onInsert={onInsert} />
              : <span className="cell-text" title={c.kind === "why" ? row.problem : c.name === "remarks" || i < stuck.length ? row.cells[c.name] || undefined : undefined}>{shown(row, c, pend)}</span>}
            {i === active && !shut && !formula && edit?.c !== i && c.options.length > 0 && <button type="button" className="cell-arrow over-cell" tabIndex={-1} aria-label={`List of ${c.label}`} title="Open the list (F4)" onMouseDown={(e) => { e.preventDefault(); e.stopPropagation(); onOpen(r, i); }}>▾</button>}
          </td>
        );
      })}
      <td className="act">{kind === "sides" ? null : kind === "sheet" ? open && Object.keys(row.cells).length > 0 && <button className="del" tabIndex={-1} title="Clear this line (Ctrl+Del)" aria-label="Clear this line" onClick={() => onDrop(row.key, true)}>✕</button> : (open || row.dropped || !row.final) && !(row.final && !row.dropped) && (row.dropped
        ? <button className="del" tabIndex={-1} title="Take this line in after all" aria-label="Take this line in after all" onClick={() => onDrop(row.key, false)}>↺</button>
        : <button className="del" tabIndex={-1} title="Leave this line out (Ctrl+Del)" aria-label="Leave this line out" onClick={() => onDrop(row.key, true)}>✕</button>)}</td>
    </tr>
  );
});

const several = (lines: string[][]) => lines.length > 1 || lines[0].length > 1;

/** A cell with a list: the one dropdown of the GST screens. */
function Picking({ column: c, start, typed, open, onFinish, onCancel }: { column: GridColumn; start: string; typed: boolean; open: boolean; onFinish: LineProps["onFinish"]; onCancel: () => void }) {
  const box = useRef<HTMLSpanElement>(null);
  const over = useRef(false), key = useRef(""); // finished: the blur that follows does nothing more
  const [text, setText] = useState<string | null>(typed ? start : null);
  const label = c.options.find((o) => o.value === start)?.label ?? start;
  useEffect(() => { const el = box.current?.querySelector("input"); el?.focus(); if (el && !typed) el.select(); else el?.setSelectionRange(start.length, start.length); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const done = (move: Move, value = text ?? label, entry?: ListOption) => { if (!over.current) { over.current = true; onFinish(value, move, entry); } };
  const onKey = (e: React.KeyboardEvent) => {
    e.stopPropagation();
    if (e.key === "Escape") { e.preventDefault(); over.current = true; onCancel(); }
    else if (e.key === "Enter") { e.preventDefault(); done(e.ctrlKey ? "fill" : e.shiftKey ? "up" : "down"); }
    else if (e.key === "Tab") { e.preventDefault(); done(e.shiftKey ? "left" : "right"); }
  };
  return (
    <span className="cell-picking" ref={box} onKeyDownCapture={(e) => { key.current = e.key; }} onKeyDown={onKey} onCopy={(e) => e.stopPropagation()} onPaste={(e) => { if (several(cut(e.clipboardData.getData("text/plain")))) { over.current = true; onCancel(); } else e.stopPropagation(); }} onBlur={(e) => { if (!box.current?.contains(e.relatedTarget as Node)) done("stay"); }}>
      <CellList name={c.name} label={c.label} text={label} typed={text} entries={c.options} startOpen={open} onText={setText}
                onTake={(e, go) => { const o = c.options.find((x) => x.value === String(e.value)); done(!go ? "here" : key.current === "Tab" ? (go > 0 ? "right" : "left") : go > 0 ? "down" : "up", String(e.value), o); }} />
    </span>
  );
}

function Editor({ column: c, start, typed, formula, onFinish, onCancel, onInsert }: { column: GridColumn; start: string; typed: boolean; formula: boolean; onFinish: (text: string, move: Move) => void; onCancel: () => void; onInsert: LineProps["onInsert"] }) {
  const [text, setText] = useState(start);
  const field = useRef<HTMLInputElement>(null);
  const over = useRef(false); // finished: the blur that follows does nothing more
  useEffect(() => {
    const el = field.current;
    el?.focus();
    if (el && !typed) el.select();
    if (el && typed) el.setSelectionRange(text.length, text.length);
    if (formula) onInsert((x) => { setText((t) => (isFormula(t) && t.length > 1 ? `${t}${/[+\-*/(,:]$/.test(t) ? "" : "+"}${x}` : `=${x}`)); setTimeout(() => field.current?.focus(), 0); });
    return () => { if (formula) onInsert(null); };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const done = (move: Move) => { if (!over.current) { over.current = true; onFinish(text, move); } };
  const onKey = (e: React.KeyboardEvent) => {
    e.stopPropagation();
    if (e.key === "Escape") { e.preventDefault(); over.current = true; onCancel(); }
    else if (e.key === "Enter") { e.preventDefault(); done(e.ctrlKey ? "fill" : e.shiftKey ? "up" : "down"); }
    else if (e.key === "Tab") { e.preventDefault(); done(e.shiftKey ? "left" : "right"); }
    else if (typed && (e.key === "ArrowDown" || e.key === "ArrowUp")) { e.preventDefault(); done(e.key === "ArrowDown" ? "down" : "up"); }
  };
  return <input ref={field} className={`${NUMBERS.has(c.kind) && !isFormula(text) ? "num" : ""}${formula ? " long-cell" : ""}`} aria-label={c.label} value={text} onKeyDown={onKey} onCopy={(e) => e.stopPropagation()} onPaste={(e) => { if (several(cut(e.clipboardData.getData("text/plain")))) { over.current = true; onCancel(); } else e.stopPropagation(); }} onChange={(e) => setText(e.target.value)} onBlur={() => done("stay")} />;
}
