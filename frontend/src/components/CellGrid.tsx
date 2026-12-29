// The tables of a GST return, typed into like a sheet: one cell is active, a dropdown opens in the cell, there is always one
// empty row at the end of each block, and a row is saved when it is left. What a cell can hold, the tax and every check come
// from the server; here a text is only turned into what is sent.
import { forwardRef, memo, useEffect, useImperativeHandle, useMemo, useReducer, useRef, useState } from "react";
import type { ReactNode } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { dayText, dmy, inr, parseTyped, readDay } from "../format";
import { gst, ratesOn } from "../gstApi";
import type { Block, Column, GridRow, InvoiceOf, Known, ListEntry, Refused, Value, Values } from "../gstApi";
import CellList, { narrowed } from "./CellList";
import { useInvoicesOf } from "./InvoicePick";
import { LONG, nearRows, useNear } from "./useNear";

export interface Saved { ok: boolean; text?: string; row_id?: number; line_no?: number }
export interface AskMaster { kind: "customers" | "suppliers" | "items"; typed: string; done: (e: ListEntry) => void }
export interface GridHandle {
  /** Saves what is still open. false: something could not be saved, and the grid shows why. */ flush: () => Promise<boolean>;
  /** what is typed and not saved, in words */ open: () => string; drop: () => void; focus: () => void;
  /** the rows a button above the table is about */ target: () => { block: Block; rows: GridRow[] } | null; remove: () => void; pasteInto: (block: string, lines: string[][], overwrite: boolean) => void;
}

const NUMBERS = new Set(["amount", "quantity", "number"]);
const WIDTH: Record<string, number> = { text: 118, gstin: 150, date: 104, amount: 112, quantity: 96, number: 90, rate: 82, state: 168, yesno: 92, item: 176, customer: 180, supplier: 180, hsn: 100, choice: 190, span: 128, unit: 136, period: 120, invoice: 150, status: 110, action: 92 };
const NAMED: Record<string, number> = { description: 210, igst_same_state: 196, note_type: 116, nature: 300, counterparty_name: 180, port_code: 90, shipping_bill_no: 112, supply_type: 200 };
export const widthOf = (c: Column) => NAMED[c.name] ?? (c.wide ? 240 : WIDTH[c.kind ?? "text"] ?? 110);
const LIST: Record<string, string> = { state: "states", unit: "units", rate: "rates", span: "spans", item: "items", goods: "items", customer: "customers", supplier: "suppliers", period: "periods" };
const MASTERS: Record<string, AskMaster["kind"]> = { customer: "customers", supplier: "suppliers", item: "items", goods: "items" };
/** From a list, but a text of one's own is right as well. */
const FREE = ["customer", "supplier", "goods"];
const YES_NO: ListEntry[] = [{ value: "no", label: "No" }, { value: "yes", label: "Yes" }];
const HANDLE = 24;
const STUCK = ["doc_no", "counterparty_name", "counterparty_gstin", "description", "hsn_code"]; // stay in sight when the table is wider than the window
type Lists = Record<string, ListEntry[]>;
const right = (c: Column) => NUMBERS.has(c.kind ?? "") || c.kind === "rate";
const plain = (v: string) => (v.includes(".") ? v.replace(/\.?0+$/, "") : v);
const empty = (v: Value | undefined) => v === null || v === undefined || v === "" || v === false;

/** The list a cell is chosen from. Nothing: it is typed. */
function listOf(c: Column, lists: Lists, day?: string): ListEntry[] | undefined {
  if (c.kind === "yesno") return YES_NO;
  if (c.kind === "choice" || c.kind === "action") return c.options as ListEntry[];
  if (c.kind === "rate") return ratesOn(lists.rates, day);
  return c.kind && LIST[c.kind] ? lists[LIST[c.kind]] ?? [] : undefined;
}
const named = (list: ListEntry[] | undefined, v: Value) => list?.find((x) => String(x.value) === String(v))?.label ?? (c10(list, v) ?? String(v ?? ""));
/** "18.00" of the server is "18" of the list. */
const c10 = (list: ListEntry[] | undefined, v: Value) => list?.find((x) => /^\d+(\.\d+)?$/.test(String(x.value)) && Number(x.value) === Number(v) && String(v ?? "").trim() !== "")?.label;

/** A value as the table shows it: 1,00,000.00 and 01-Apr-2026. */
export function cellText(c: Column, v: Value | undefined, lists: Lists): string {
  if (v === null || v === undefined || v === "") return "";
  if (c.kind === "amount") return Number(v) || c.name !== "cess" ? inr(String(v), { paise: true }) : "";
  if (c.kind === "quantity") return Number(v) ? plain(String(v)) : "";
  if (c.kind === "number") return String(v);
  if (c.kind === "date") return dayText(String(v));
  if (c.kind === "yesno") return v === true || v === "yes" ? "Yes" : "No";
  if (c.kind === "rate") return named(lists.rates, v).replace(/%$/, "") || plain(String(v));
  if (FREE.includes(c.kind ?? "")) return String(v);
  const list = listOf(c, lists);
  return list ? named(list, v) : String(v);
}
/** The same as it stands in the cell while it is typed over. */
const editText = (c: Column, v: Value | undefined, lists: Lists) => (NUMBERS.has(c.kind ?? "") ? (empty(v) || !Number(v) ? "" : plain(String(v))) : c.kind === "date" ? dmy(String(v ?? "")) : cellText(c, v, lists));

/** What was typed, as it is sent; or why it cannot be. A dropdown takes only what is in its list. */
export function readCell(c: Column, typed: string, lists: Lists, day?: string, last?: string): { value?: Value; wrong?: string } {
  const t = typed.trim();
  if (c.kind === "yesno" && !t) return { value: false };
  if (!t) return { value: "" };
  if (NUMBERS.has(c.kind ?? "")) { const n = parseTyped(t); return n !== null && Number.isFinite(Number(n)) ? { value: n } : { wrong: `${c.label}: '${t}' is not a number.` }; }
  if (c.kind === "date") { const d = readDay(t, last); return d ? { value: d } : { wrong: `${c.label}: '${t}' is not a date. Type it as 01-04-2026.` }; }
  if (FREE.includes(c.kind ?? "")) return { value: t };
  const list = listOf(c, lists, day);
  if (!list) return { value: c.kind === "gstin" || c.kind === "pan" || c.name.endsWith("_no") ? t.toUpperCase() : t };
  const said = c.kind === "rate" ? t.replace(/\s*%$/, "") : t;
  const e = list.find((x) => x.label.toLowerCase() === said.toLowerCase()) ?? (c.kind === "rate" ? list.find((x) => Number(x.value) === Number(said)) : undefined);
  if (!e) return { wrong: `${c.label}: '${t}' is not in the list. Choose from the list.${c.kind === "item" ? " F3 adds it." : ""}` };
  return { value: c.kind === "yesno" ? e.value === "yes" : e.value };
}

/** The name of a row on the screen. Rows that are always there go by their place: they get a number only when first saved. */
const rowKey = (b: Block, r: GridRow) => (r.name ? r.name : r.row_id === null || (r.values.supply_kind !== undefined && !b.can_add) ? `n${b.rows.indexOf(r)}` : `${r.row_id}:${r.line_no}`);
/** The day the rate of tax goes by: of the original for an amendment, or else of the document. */
const rateDay = (of: (name: string) => Value | undefined) => [of("original_date"), of("doc_date")].map((d) => String(d ?? "")).find((d) => /^\d{4}-\d\d-\d\d$/.test(d));

interface Bad { text: string; why: string }
interface New { id: string; block: string; /** it was put in above this row */ before?: string; values: Values; touched: boolean; known?: { no: string; rates: string[] } | null; asked?: string; tried?: Record<string, string>; busy?: boolean }
interface State { at: { key: string; col: string } | null; typed: string | null; news: New[]; bad: Record<string, Record<string, Bad>>; edits: Record<string, Values>; errors: Record<string, string>; sel: Set<string>; anchor: string }
type Line = { kind: "title" | "total" | "row" | "new"; key: string; block: Block; row?: GridRow; line?: New };

/** What stands under a row: refused just now, by the portal, or not valid as it stands. */
const wrongWith = (r?: GridRow) => (!r ? "" : r.error ? `The portal did not take it: ${r.error}` : r.invalid ? String(r.values.hsn_status ?? "") : "");

const CellGrid = forwardRef<GridHandle, {
  /** the blocks of one table: they have the same columns */ blocks: Block[]; lists: Lists; /** the last day of the period, for a day typed without its year */ last?: string; busy: boolean; locked?: boolean; /** only some rows are shown: the total is still of all */ part?: boolean;
  onSave: (b: Block, row: GridRow | null, values: Values) => Promise<Saved>; /** asks first, unless it was chosen from the list of Action */ onRemove: (b: Block, rows: GridRow[], chosen?: boolean) => void; onKeep: (b: Block, row: GridRow) => void;
  onKnown: (b: Block, docNo: string) => Promise<Known>; onMaster: (ask: AskMaster) => void; onTry?: (b: Block, values: Values) => Promise<Record<string, string>>;
  /** several rows at once; those that were not taken come back */ onPaste: (b: Block, columns: string[], lines: string[][], overwrite: boolean) => Promise<Refused[]>; onPasteWindow: (b: Block, add: boolean) => void; onTarget?: (what: string) => void; /** beside the name of a block */ tools?: (b: Block) => ReactNode;
}>(function CellGrid({ tools, blocks, lists, last = "", busy, locked, part, onSave, onRemove, onKeep, onKnown, onMaster, onTry, onPaste, onPasteWindow, onTarget }, handle) {
  const s = useRef<State>({ at: null, typed: null, news: [], bad: {}, edits: {}, errors: {}, sel: new Set(), anchor: "" }).current;
  const [drawnAt, draw] = useReducer((n: number) => n + 1, 0);
  const seq = useRef(0), box = useRef<HTMLDivElement>(null), table = useRef<HTMLTableElement>(null), focus = useRef(false);
  const clip = useRef<string[][] | null>(null);
  const [menu, setMenu] = useState<{ x: number; y: number; key: string; sub?: boolean } | null>(null);
  const now = useRef(blocks); now.current = blocks;
  const cols = blocks[0].columns;
  const fresh = (b: Block, before?: string): New => ({ id: `new:${++seq.current}`, block: b.key, before, values: { ...b.start }, touched: false });
  /** Always one empty row at the end of each block, and never two. */
  const spare = () => {
    for (const b of now.current) {
      const mine = s.news.filter((n) => n.block === b.key && !n.before);
      if (!b.can_add) { s.news = s.news.filter((n) => n.block !== b.key); continue; }
      if (!mine.length || mine[mine.length - 1].touched) s.news.push(fresh(b));
      else s.news = s.news.filter((n) => n.block !== b.key || n.touched || n.before || n === mine[mine.length - 1]);
    }
  };
  spare();

  const lines: Line[] = blocks.flatMap((b) => {
    const news = s.news.filter((n) => n.block === b.key), rows = b.rows.map((r) => ({ kind: "row" as const, key: `${b.key}|${rowKey(b, r)}`, block: b, row: r }));
    const there = new Set(rows.map((r) => r.key));
    return [
      ...(blocks.length > 1 || b.title ? [{ kind: "title" as const, key: `${b.key}|title`, block: b }] : []),
      ...rows.flatMap((r) => [...news.filter((n) => n.before === r.key).map((n) => ({ kind: "new" as const, key: n.id, block: b, line: n })), r]),
      ...news.filter((n) => !n.before || !there.has(n.before)).map((n) => ({ kind: "new" as const, key: n.id, block: b, line: n })),
      ...(b.total && b.rows.length ? [{ kind: "total" as const, key: `${b.key}|total`, block: b }] : []),
    ];
  });
  const all = useRef(lines); all.current = lines;
  const stops = () => all.current.filter((l) => l.kind === "row" || l.kind === "new");
  const find = (key?: string) => all.current.find((l) => l.key === key);
  /** The column as this block has it: two blocks of a table can offer different lists (Documents issued and Delivery Challan). */
  const col = (name?: string, l?: Line | null) => (l?.block ?? now.current[0]).columns.find((c) => c.name === name);
  const can = (l: Line, c: Column) => {
    if (l.row) return c.kind === "action" ? !locked && !!l.row.on_portal : l.row.editable.includes(c.name);
    return l.block.can_add && !c.read_only && c.kind !== "action" && !(l.line!.known && !c.of_line && c.name !== "doc_no");
  };
  const value = (l: Line, name: string): Value | undefined => (l.row ? s.edits[l.key]?.[name] ?? l.row.values[name] : l.line!.touched ? l.line!.values[name] : undefined);
  const dayOf = (l: Line) => rateDay((n) => value(l, n));

  // ------------------------------------------------------------ what was typed becomes a value

  const badAt = (key: string, name: string, b?: Bad) => { const { [name]: _, ...rest } = s.bad[key] ?? {}; const next = b ? { ...rest, [name]: b } : rest; if (Object.keys(next).length) s.bad[key] = next; else delete s.bad[key]; };
  const save = async (l: Line, values: Values): Promise<boolean> => {
    const r = l.row!, changed = Object.fromEntries(Object.entries(values).filter(([k, v]) => { const c = col(k, l), was = r.values[k]; return c && can(l, c) && !(empty(v) && empty(was)) && String(v ?? "") !== String(was ?? "") && !(NUMBERS.has(c.kind ?? "") && Number(v || 0) === Number(was || 0)); }));
    if (!Object.keys(changed).length) { delete s.errors[l.key]; return true; }
    s.edits[l.key] = { ...s.edits[l.key], ...changed };
    draw();
    const done = await onSave(l.block, r, changed);
    const left = Object.fromEntries(Object.entries(s.edits[l.key] ?? {}).filter(([k, v]) => !(k in changed) || v !== changed[k]));
    if (Object.keys(left).length) s.edits[l.key] = left; else delete s.edits[l.key];
    if (done.ok) delete s.errors[l.key];
    else { s.errors[l.key] = done.text ?? ""; for (const [k, v] of Object.entries(changed)) badAt(l.key, k, { text: editText(col(k, l)!, v, lists), why: done.text ?? "" }); }
    draw();
    return done.ok;
  };
  const tryOut = (l: Line) => {
    const n = l.line!;
    if (!onTry) return;
    onTry(l.block, toSend(l)).then((x) => { n.tried = x; draw(); }, () => undefined);
  };
  /** New values in a row: kept in a new one, saved in one that is there. */
  const put = async (l: Line, values: Values): Promise<boolean> => {
    for (const k of Object.keys(values)) badAt(l.key, k);
    if (l.row) return save(l, values);
    const n = l.line!;
    n.values = { ...n.values, ...values };
    n.touched = true;
    delete s.errors[n.id];
    if ("doc_no" in values && l.block.invoices) await lookUp(l);
    draw();
    tryOut(l);
    return true;
  };
  /** An invoice number that is there already: this is one more rate of it, and the rest is filled in. */
  const lookUp = async (l: Line) => {
    const n = l.line!, no = String(n.values.doc_no ?? "").toUpperCase();
    if (no === n.asked) return;
    n.asked = no;
    if (n.known) { n.known = null; n.values = { ...l.block.start, doc_no: no, ...Object.fromEntries(cols.filter((c) => c.of_line && c.name in n.values).map((c) => [c.name, n.values[c.name]])) }; }
    if (!no) return;
    const found = await onKnown(l.block, no);
    if (!found.found || n.asked !== no) return;
    n.known = { no, rates: found.rates ?? [] };
    n.values = { ...n.values, ...Object.fromEntries(cols.filter((c) => c.name in found.values!).map((c) => [c.name, found.values![c.name]])) };
  };
  /** Somebody from the master, or goods: what is known of them comes along. */
  const filled = (l: Line, c: Column, e: ListEntry): Values => {
    const more: Values = c.kind === "item" ? { item_id: e.value, ...(e.rate !== undefined ? { gst_rate: e.rate } : {}) } : c.kind === "goods" ? { [c.name]: e.label, hsn_code: e.hsn ?? "", uqc: e.unit ?? "", gst_rate: e.rate ?? "" } : { [c.name]: e.label, counterparty_gstin: e.value, place_of_supply: e.state ?? "" };
    return Object.fromEntries(Object.entries(more).filter(([k, v]) => { const x = col(k, l); return x && can(l, x) && (k === c.name || v !== ""); }));
  };
  /** What the next upload tells the portal to do with the row: delete it, or nothing. */
  const act = (l: Line, gone: boolean) => { if (l.row && gone !== !!l.row.action) { if (gone) onRemove(l.block, [l.row], true); else onKeep(l.block, l.row); } return Promise.resolve(true); };
  const take = (l: Line, c: Column, e: ListEntry): Promise<boolean> => {
    if (c.kind === "action") return act(l, !!e.value);
    if (c.kind && MASTERS[c.kind]) return put(l, filled(l, c, e));
    if (c.kind === "hsn") return put(l, Object.fromEntries(Object.entries({ [c.name]: e.value, description: (e.note ?? "").slice(0, 200), uqc: e.unit ?? "", gst_rate: e.rate ?? "", is_service: e.is_service ? "yes" : "" }).filter(([k, v]) => { const x = col(k, l); return x && can(l, x) && v !== ""; }).map(([k, v]) => [k, k === "is_service" ? v === "yes" : v])));
    if (c.kind === "invoice") { const x = e as ListEntry & { of?: InvoiceOf }; const o = x.of!; return put(l, Object.fromEntries(Object.entries({ [c.name]: o.no, against_date: o.date, ...(empty(value(l, "counterparty_name")) && empty(value(l, "counterparty_gstin")) ? { counterparty_name: o.name, counterparty_gstin: o.gstin, place_of_supply: o.state } : {}) }).filter(([k, v]) => { const y = col(k, l); return y && can(l, y) && v; }))); }
    return put(l, { [c.name]: c.kind === "yesno" ? e.value === "yes" : e.value });
  };
  /** The text in the active cell is finished with. */
  const settle = (): Promise<boolean> => {
    const l = find(s.at?.key), c = col(s.at?.col, l), typed = s.typed;
    s.typed = null;
    if (!l || !c || typed === null || !can(l, c)) return Promise.resolve(true);
    const r = readCell(c, typed, lists, dayOf(l), last);
    if (r.wrong) { badAt(l.key, c.name, { text: typed, why: r.wrong }); s.errors[l.key] = r.wrong; if (l.line) l.line.touched = true; draw(); return Promise.resolve(false); }
    if (c.kind === "action") return act(l, !!r.value);
    const values: Values = { [c.name]: r.value! };
    if (r.value && (c.kind === "customer" || c.kind === "supplier")) { // the whole name of somebody in the master
      const same = (lists[MASTERS[c.kind]] ?? []).filter((x) => x.label.toLowerCase() === String(r.value).toLowerCase());
      if (same.length === 1 && empty(value(l, "counterparty_gstin"))) Object.assign(values, filled(l, c, same[0]));
    }
    if (c.name === "counterparty_gstin" && l.line) { // from the master, or at least the state it begins with
      const no = String(r.value), who = (lists.customers ?? lists.suppliers)?.find((x) => x.value === no);
      if (who && empty(value(l, "counterparty_name"))) values.counterparty_name = who.label;
      if (no.length > 1 && empty(value(l, "place_of_supply")) && col("place_of_supply") && lists.states?.some((x) => x.value === no.slice(0, 2))) values.place_of_supply = no.slice(0, 2);
    }
    delete s.errors[l.key];
    return put(l, values);
  };
  const toSend = (l: Line): Values => {
    const n = l.line!;
    return Object.fromEntries(cols.filter((c) => !c.read_only && c.kind !== "action" && !empty(n.values[c.name]) && (!n.known || c.of_line || ["doc_no", "counterparty_gstin"].includes(c.name))).map((c) => [c.name, n.values[c.name]]));
  };
  /** A new row is saved when it is left. One that was not taken stays, with the reason under it. */
  const settleNew = async (key: string): Promise<boolean> => {
    const n = s.news.find((x) => x.id === key), b = now.current.find((x) => x.key === n?.block);
    if (!n || !b || n.busy) return true;
    const l: Line = { kind: "new", key, block: b, line: n };
    if (!n.touched || !cols.some((c) => !c.read_only && !empty(n.values[c.name]) && n.values[c.name] !== b.start[c.name]) && !s.bad[key]) { // nothing in it: it is not a row
      if (n.touched || n.before) { s.news = s.news.filter((x) => x !== n); delete s.errors[key]; }
      draw();
      return true;
    }
    const bad = Object.values(s.bad[key] ?? {})[0];
    if (bad) { s.errors[key] = bad.why; draw(); return false; }
    n.busy = true; draw();
    const done = await onSave(b, null, toSend(l));
    n.busy = false;
    if (done.ok) { s.news = s.news.filter((x) => x !== n); delete s.errors[key]; if (s.at?.key === key) { s.at = done.row_id ? { key: `${b.key}|${done.row_id}:${done.line_no ?? 0}`, col: s.at.col } : null; } }
    else s.errors[key] = done.text ?? "";
    draw();
    return done.ok;
  };

  // ------------------------------------------------------------ where the cursor is

  const go = (key: string | undefined, name?: string) => {
    const from = s.at?.key;
    settle();
    s.at = key && name ? { key, col: name } : null;
    s.typed = null;
    if (from && from !== key && from.startsWith("new:")) settleNew(from);
    focus.current = true;
    draw();
  };
  /** Enter and Tab: the next cell that is typed into, and after the last one the next row. */
  const step = (by: 1 | -1) => {
    const list = stops(), i = list.findIndex((l) => l.key === s.at?.key);
    if (i < 0) return;
    const names = cols.map((c) => c.name), from = names.indexOf(s.at!.col);
    const next = by > 0 ? cols.slice(from + 1).find((c) => can(list[i], c) && !c.extra) : cols.slice(0, from).reverse().find((c) => can(list[i], c));
    if (next) return go(list[i].key, next.name);
    settle(); // may put another empty row at the end
    spare();
    draw();
    const now2 = list[i].key.startsWith("new:") && by > 0 ? withNew(list, i) : list;
    for (let k = i + by; k >= 0 && k < now2.length; k += by) { const c = by > 0 ? cols.find((x) => can(now2[k], x)) : [...cols].reverse().find((x) => can(now2[k], x)); if (c) return go(now2[k].key, c.name); }
  };
  /** Behind a row that has just been filled there is an empty one, even if it is not drawn yet. */
  const withNew = (list: Line[], i: number): Line[] => {
    const b = list[i].block, last = s.news.filter((n) => n.block === b.key && !n.before).pop();
    if (!last || list.some((l) => l.key === last.id)) return list;
    const at = list.reduce((n, l, k) => (l.block.key === b.key ? k : n), i);
    return [...list.slice(0, at + 1), { kind: "new", key: last.id, block: b, line: last }, ...list.slice(at + 1)];
  };
  const upDown = (by: 1 | -1) => { const list = stops(), to = list[list.findIndex((l) => l.key === s.at?.key) + by]; if (to) go(to.key, s.at!.col); };
  const sideways = (by: 1 | -1) => { const i = cols.findIndex((c) => c.name === s.at?.col) + by; if (cols[i]) go(s.at!.key, cols[i].name); };
  useEffect(() => {
    if (!focus.current) return;
    focus.current = false;
    const el = table.current?.querySelector<HTMLInputElement>("td.at input");
    if (el && document.activeElement !== el) { el.focus({ preventScroll: true }); el.select(); }
    el?.closest("td")?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [drawnAt]);

  const picked = () => stops().filter((l) => s.sel.has(l.key));
  /** The rows that are chosen, or else the one the cursor is in. */
  const target = () => { const p = picked(); const l = find(s.at?.key); return p.length ? p : l ? [l] : []; };
  const said = target().filter((l) => l.row ? l.row.can_delete && l.row.row_id !== null : l.line!.touched).length;
  useEffect(() => { onTarget?.(said ? (said === 1 ? "this row" : `${said} rows`) : ""); }, [said]); // eslint-disable-line react-hooks/exhaustive-deps
  const remove = (of = target()) => {
    for (const l of of) if (l.line?.touched) { s.news = s.news.filter((n) => n !== l.line); delete s.bad[l.key]; delete s.errors[l.key]; if (s.at?.key === l.key) { s.at = null; s.typed = null; } }
    const rows = of.filter((l) => l.row && l.row.can_delete && l.row.row_id !== null);
    s.sel = new Set();
    draw();
    if (rows.length) onRemove(rows[0].block, rows.filter((l) => l.block === rows[0].block).map((l) => l.row!));
  };
  const copied = (of: Line[]) => of.map((l) => l.block.columns.map((c) => editText(c, value(l, c.name), lists)));
  const copy = (of = target()) => { const rows = copied(of.filter((l) => l.row || l.line!.touched)); clip.current = rows; navigator.clipboard?.writeText(rows.map((r) => r.join("\t")).join("\n")).catch(() => undefined); };

  // ------------------------------------------------------------ pasting

  /** Text from Excel. It begins at the active cell; a first line with the names of the columns says which is which. */
  const pasteAt = async (raw: string[][], key: string, from: string, overwrite = false) => {
    const l = find(key);
    if (!l) return;
    const head = raw[0].map((h) => cols.find((c) => c.label.toLowerCase() === h.trim().toLowerCase())?.name ?? "");
    const headed = head.filter(Boolean).length > 1, body = headed ? raw.slice(1) : raw;
    const names = headed ? head : cols.slice(Math.max(0, cols.findIndex((c) => c.name === from))).map((c) => c.name);
    const list = stops().filter((x) => x.block === l.block), at = list.findIndex((x) => x.key === key);
    let i = 0;
    for (; i < body.length && list[at + i]?.row && !overwrite; i++) {
      const to = list[at + i], values: Values = {};
      body[i].forEach((t, k) => { const c = col(names[k], to); if (!c || !can(to, c)) return; const r = readCell(c, t, lists, dayOf(to), last); if (r.wrong) { badAt(to.key, c.name, { text: t, why: r.wrong }); s.errors[to.key] = r.wrong; } else values[c.name] = r.value!; });
      await save(to, values);
    }
    const rest = body.slice(i).filter((x) => x.some((t) => t.trim()));
    if (rest.length || overwrite) for (const x of await onPaste(l.block, names, rest, overwrite)) { // what was not taken stays as a row, in red
      const n = { ...fresh(l.block), touched: true };
      for (const [k, t] of Object.entries(x.values)) { const c = col(k, l); if (!c) continue; const r = readCell(c, t, lists, undefined, last); if (r.wrong || k === x.field) badAt(n.id, k, { text: t, why: r.wrong ?? x.text }); else n.values[k] = r.value!; }
      s.errors[n.id] = x.text;
      s.news.splice(Math.max(0, s.news.findIndex((y) => y.block === l.block.key && !y.touched)), 0, n);
    }
    draw();
  };
  const pasteHere = async (l: Line) => { // the menu: rows that were copied here, or what the computer lets this page read
    let rows = clip.current;
    if (!rows) { const t = await navigator.clipboard?.readText().catch(() => ""); rows = t ? cut(t) : null; }
    if (!rows?.length) return onPasteWindow(l.block, true);
    const free = stops().filter((x) => x.block === l.block && x.line).pop();
    if (free) await pasteAt(rows, free.key, cols[0].name);
  };

  useImperativeHandle(handle, () => ({
    flush: async () => { const fine = await settle(); let ok = fine; for (const n of [...s.news]) if (n.touched) ok = (await settleNew(n.id)) && ok; return ok && !Object.keys(s.bad).length; },
    open: () => Object.values(s.errors)[0] ?? "",
    drop: () => { s.bad = {}; s.errors = {}; s.edits = {}; s.news = s.news.filter((n) => !n.touched); s.typed = null; draw(); },
    focus: () => { if (!s.at) { const l = stops().find((x) => x.line && !x.line.touched) ?? stops()[0], c = l && (cols.find((x) => can(l, x)) ?? cols[0]); if (l && c) s.at = { key: l.key, col: c.name }; } focus.current = true; draw(); },
    target: () => { const rows = target().filter((l) => l.row); return rows.length ? { block: rows[0].block, rows: rows.map((l) => l.row!) } : null; }, remove: () => remove(),
    pasteInto: (b, rows, overwrite) => { const l = stops().filter((x) => x.block.key === b && x.line).pop(); if (l) pasteAt(rows, l.key, cols[0].name, overwrite); },
  }));

  // a row that is gone takes what belonged to it along
  useEffect(() => { const keys = new Set(all.current.map((l) => l.key)); for (const o of [s.bad, s.edits, s.errors]) for (const k of Object.keys(o)) if (!keys.has(k)) delete (o as Record<string, unknown>)[k]; const kept = [...s.sel].filter((k) => keys.has(k)); if (kept.length !== s.sel.size) { s.sel = new Set(kept); draw(); } if (s.at && !keys.has(s.at.key)) { s.at = null; draw(); } }, [blocks]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (!menu) return; const away = () => setMenu(null); window.addEventListener("mousedown", away); window.addEventListener("resize", away); return () => { window.removeEventListener("mousedown", away); window.removeEventListener("resize", away); }; }, [menu]);

  const onKey = (e: React.KeyboardEvent) => {
    const el = e.target as HTMLInputElement, l = find(s.at?.key), c = col(s.at?.col, l);
    if (!l || !c || el.tagName !== "INPUT") return;
    const mine = () => { e.preventDefault(); e.stopPropagation(); };
    const whole = el.selectionStart === 0 && el.selectionEnd === el.value.length;
    if (e.key === "Enter" || e.key === "Tab") { mine(); if (!e.repeat || e.key === "Tab") step(e.shiftKey ? -1 : 1); }
    else if (e.key === "ArrowDown" && !e.altKey) { mine(); upDown(1); }
    else if (e.key === "ArrowUp" && !e.altKey) { mine(); upDown(-1); }
    else if (e.key === "ArrowLeft" && !e.shiftKey && !e.ctrlKey && whole) { mine(); sideways(-1); }
    else if (e.key === "ArrowRight" && !e.shiftKey && !e.ctrlKey && (whole || el.value === "")) { mine(); sideways(1); }
    else if (e.key === "Escape" && (s.typed !== null || s.bad[l.key]?.[c.name])) { mine(); s.typed = null; badAt(l.key, c.name); s.errors[l.key] = Object.values(s.bad[l.key] ?? {})[0]?.why ?? ""; if (!s.errors[l.key]) delete s.errors[l.key]; focus.current = true; draw(); requestAnimationFrame(() => el.select()); }
    else if (e.key === "F2") { mine(); el.setSelectionRange(el.value.length, el.value.length); }
    else if (e.key === "F3" && c.kind && MASTERS[c.kind] && can(l, c)) { mine(); add(l, c); }
    else if (e.key === "Delete" && (e.ctrlKey || (s.sel.size > 0 && whole))) { mine(); remove(); }
    else if (e.key.toLowerCase() === "c" && e.ctrlKey && s.sel.size) { mine(); copy(); }
  };
  const add = (l: Line, c: Column) => { const typed = s.typed ?? ""; s.typed = null; draw(); onMaster({ kind: MASTERS[c.kind!], typed, done: (e) => { take(find(l.key) ?? l, c, e); focus.current = true; draw(); } }); };
  const pick = (key: string, e: React.MouseEvent) => {
    if (e.shiftKey && s.anchor) { const list = stops().map((l) => l.key), a = list.indexOf(s.anchor), b = list.indexOf(key); s.sel = new Set(list.slice(Math.min(a, b), Math.max(a, b) + 1)); }
    else { const on = s.sel.has(key); if (!e.ctrlKey && !e.metaKey) s.sel = on && s.sel.size === 1 ? new Set() : new Set([key]); else { s.sel = new Set(s.sel); if (on) s.sel.delete(key); else s.sel.add(key); } s.anchor = key; }
    const first = cols.find((c) => c.name === s.at?.col) ?? cols[0];
    go(key, first.name);
  };

  // ------------------------------------------------------------ drawing

  const stuck = useMemo(() => { let x = HANDLE; const out: Record<string, number> = {}; for (const c of cols) { if (!STUCK.includes(c.name) || x + widthOf(c) > 560) break; out[c.name] = x; x += widthOf(c); } return out; }, [cols]);
  const width = cols.reduce((n, c) => n + widthOf(c), HANDLE);
  const near = useNear(table, lines.length), long = lines.length > LONG, here = lines.findIndex((l) => l.key === s.at?.key);
  const span = cols.length + 1;
  return (
    <div className="cells-scroll" ref={box} onKeyDown={onKey}
         onCopy={(e) => { if (s.sel.size && s.typed === null) { e.preventDefault(); const rows = copied(target()); clip.current = rows; e.clipboardData.setData("text/plain", rows.map((r) => r.join("\t")).join("\n")); } }}
         onPaste={(e) => { const rows = cut(e.clipboardData.getData("text/plain")); if (!s.at || (rows.length < 2 && (rows[0]?.length ?? 0) < 2)) return; e.preventDefault(); s.typed = null; pasteAt(rows, s.at.key, s.at.col); }}>
      <table className={`cells${long ? " long" : ""}`} ref={table} style={{ width: `max(${width}px, 100%)` }} aria-rowcount={long ? lines.length + 1 : undefined}>
        <colgroup><col style={{ width: HANDLE }} />{cols.map((c) => <col key={c.name} style={{ width: widthOf(c) }} />)}</colgroup>
        <thead><tr><th className="handle" aria-label="Rows" />{cols.map((c) => <th key={c.name} data-col={c.name} className={`${right(c) ? "num" : ""}${c.name in stuck ? " stuck" : ""}`} style={c.name in stuck ? { left: stuck[c.name] } : undefined} title={c.hint || undefined}>{c.over && <span className="over">{c.over}</span>}{c.label}</th>)}</tr></thead>
        <tbody>
          {nearRows(lines.length, (i) => !long || (i >= near.from && i < near.to) || i === here).map((n) => {
            if ("skip" in n) return <tr key={`skipped${n.at}`} className="skipped" aria-hidden style={{ height: n.skip * near.height }}><td colSpan={span} /></tr>;
            const l = lines[n.row];
            if (l.kind === "title") return <tr key={l.key} className="block-title" data-block={l.block.key}><td colSpan={span}><span className="in-sight">{l.block.title}{tools?.(l.block)}</span></td></tr>;
            if (l.kind === "total") return <tr key={l.key} className="block-total" data-total={l.block.key}><td className="handle" />{cols.map((c, i) => <td key={c.name} className={`${right(c) ? "num" : ""}${c.name in stuck ? " stuck" : ""}`} style={c.name in stuck ? { left: stuck[c.name] } : undefined}>{i === 0 ? (part ? "Total of all" : "Total") : c.name in l.block.total! ? inr(String(l.block.total![c.name] ?? 0), { paise: c.kind === "amount" }) || "0" : ""}</td>)}</tr>;
            const at = s.at?.key === l.key ? s.at.col : "", error = s.errors[l.key] || wrongWith(l.row);
            return [
              <OneRow key={l.key} l={l} row={l.row} cols={l.block.columns} lists={lists} at={at} typed={at ? s.typed : null} edits={s.edits[l.key]} bad={s.bad[l.key]} picked={s.sel.has(l.key)} stuck={stuck} stamp={l.line ? drawnAt : 0} locked={!!locked} can={can} value={value} day={at ? dayOf(l) : undefined}
                      onGo={(name) => go(l.key, name)} onPick={(e) => pick(l.key, e)} onText={(t) => { s.typed = t; if (t !== null && l.line && !l.line.touched) { l.line.touched = true; spare(); } draw(); }}
                      onTake={async (c, e, by) => { s.typed = null; const p = take(l, c, e); if (by) step(by); else { focus.current = true; draw(); } await p; }} onAdd={(c) => add(l, c)}
                      onMenu={(e) => { e.preventDefault(); if (!s.sel.has(l.key)) { s.sel = new Set(); if (s.at?.key !== l.key) go(l.key, cols[0].name); else draw(); } const r = e.currentTarget.getBoundingClientRect(); setMenu({ x: e.clientX || r.left + 60, y: e.clientY || r.bottom, key: l.key }); }} />,
              l.line?.known && <tr key={`${l.key}k`} className="under note"><td colSpan={span}><span className="in-sight">{l.line.known.no} is in this return already, so this is one more rate of it. Rates so far: {l.line.known.rates.map((r) => plain(r)).join(", ")}.</span></td></tr>,
              error && <tr key={`${l.key}!`} className="under wrong"><td colSpan={span} role="alert"><span className="in-sight">{error}</span></td></tr>,
              l.row?.remarks?.length ? <tr key={`${l.key}r`} className="under"><td colSpan={span}><span className="in-sight">{l.row.remarks.map((r) => <span key={r.text} className={`remark ${r.level}`}>{r.text}</span>)}</span></td></tr> : null,
            ];
          })}
        </tbody>
      </table>
      {menu && <RowMenu {...menu} onSub={(sub) => setMenu({ ...menu, sub })} busy={busy} locked={!!locked || !find(menu.key)?.block.can_add} canDelete={target().some((l) => l.line?.touched || l.row?.can_delete)} onClose={() => { setMenu(null); focus.current = true; draw(); }}
                        run={(what) => { const l = find(menu.key); setMenu(null); if (!l) return; const of = target();
                          if (what === "insert") { const n = { ...fresh(l.block, l.row ? l.key : l.line!.before) }; s.news.splice(l.line ? s.news.indexOf(l.line) : s.news.length, 0, n); go(n.id, cols[0].name); }
                          else if (what === "delete") remove(of); else if (what === "copy") copy(of); else if (what === "cut") { copy(of); remove(of); } else if (what === "paste") pasteHere(l); else onPasteWindow(l.block, what === "excel-add"); }} />}
    </div>
  );
});
export default CellGrid;

export const cut = (text: string) => text.replace(/\r/g, "").replace(/\n+$/, "").split("\n").map((l) => l.split("\t"));

/** What can be done with the rows that are marked: a click with the right button. */
export function RowMenu({ x, y, sub, onSub, locked, canDelete, busy, run, onClose }: { x: number; y: number; sub?: boolean; onSub: (on: boolean) => void; locked: boolean; canDelete: boolean; busy: boolean; run: (what: string) => void; onClose: () => void }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => { box.current?.querySelector<HTMLElement>("button:not(:disabled)")?.focus(); }, []);
  const key = (e: React.KeyboardEvent) => {
    e.stopPropagation();
    if (e.key === "Escape" || e.key === "Tab") { e.preventDefault(); onClose(); }
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); const all = [...box.current!.querySelectorAll<HTMLElement>("button:not(:disabled)")], i = all.indexOf(document.activeElement as HTMLElement); all[(i + (e.key === "ArrowDown" ? 1 : -1) + all.length) % all.length]?.focus(); }
  };
  const one = (what: string, label: string, off = false) => <button type="button" role="menuitem" disabled={busy || off} data-menu={what} onClick={() => run(what)}>{label}</button>;
  return (
    <div className="ctx-menu" ref={box} role="menu" aria-label="Row" style={{ left: Math.min(x, window.innerWidth - 220), top: Math.min(y, window.innerHeight - 230) }} onMouseDown={(e) => e.stopPropagation()} onKeyDown={key}>
      {one("insert", "Insert", locked)}{one("delete", "Delete", locked && !canDelete || !canDelete)}{one("cut", "Cut", !canDelete)}{one("copy", "Copy")}{one("paste", "Paste", locked)}
      <button type="button" role="menuitem" aria-haspopup="menu" aria-expanded={!!sub} disabled={busy || locked} data-menu="excel" onClick={() => onSub(!sub)}>Paste from Excel ▸</button>
      {sub && <div role="menu" aria-label="Paste from Excel" className="ctx-sub">{one("excel-over", "Overwrite")}{one("excel-add", "Add to existing rows")}</div>}
    </div>
  );
}

const OneRow = memo(function OneRow({ l, row, cols, lists, at, typed, edits: _e, bad, picked, stuck, can, value, day, onGo, onPick, onText, onTake, onAdd, onMenu }: {
  l: Line; row?: GridRow; cols: Column[]; lists: Lists; at: string; typed: string | null; edits?: Values; bad?: Record<string, Bad>; picked: boolean; stuck: Record<string, number>; /** a new row is drawn each time */ stamp: number; locked: boolean;
  can: (l: Line, c: Column) => boolean; value: (l: Line, name: string) => Value | undefined; day?: string; onGo: (name: string) => void; onPick: (e: React.MouseEvent) => void; onText: (t: string | null) => void; onTake: (c: Column, e: ListEntry, by: -1 | 0 | 1) => void; onAdd: (c: Column) => void; onMenu: (e: React.MouseEvent) => void;
}) {
  const kind = [row ? "text-row" : "new-row", row?.shade === "yellow" ? "sent" : "", row?.state === "DELETE_REQUESTED" ? "going" : "", picked ? "picked" : "", at ? "on" : "", row?.given ? "given" : "", l.line?.busy ? "saving" : ""].filter(Boolean).join(" ");
  const mark = row?.action ? "✕" : row?.amendment ? "A" : row?.amended_in ? "a" : "";
  const about = row ? [row.given ? "From the invoices: it is changed there" : row.state_label, row.amendment ? "An amendment: every rate of what was filed is restated" : "", row.amended_in ?? ""].filter(Boolean).join(". ") : "A new row: it is saved when you leave it";
  return (
    <tr className={kind} data-row={l.key} onContextMenu={onMenu}>
      <th scope="row" className="handle" title={`${about}. Click: choose the row`} onMouseDown={(e) => { if (e.button === 0) { e.preventDefault(); onPick(e); } }}>{mark || (at ? "▸" : "")}</th>
      {cols.map((c) => {
        const wrong = bad?.[c.name], free = can(l, c), v = value(l, c.name), repeated = !!row && row.line_no > 1 && !c.of_line, on = at === c.name;
        const tried = l.line?.touched && empty(v) ? l.line.tried?.[c.name] : undefined;
        const cls = [right(c) ? "num" : "", free ? "" : row || l.line?.known ? "shut" : c.read_only ? "shut" : "", wrong ? "wrong" : "", repeated ? "repeated" : "", on ? "at" : "", c.name in stuck ? "stuck" : "", c.kind === "status" && row ? (row.invalid ? "bad" : "good") : ""].filter(Boolean).join(" ");
        const shown = wrong ? wrong.text : c.kind === "status" ? (row ? (row.invalid ? "Not valid" : "Valid") : "") : c.kind === "action" ? row?.action ?? "" : cellText(c, v, lists);
        return (
          <td key={c.name} data-col={c.name} className={cls} style={c.name in stuck ? { left: stuck[c.name] } : undefined} title={wrong?.why || (shown.length > 14 ? shown : undefined)} onMouseDown={(e) => { if (!on && e.button === 0) { e.preventDefault(); onGo(c.name); } }}>
            {on ? <Active l={l} c={c} lists={lists} day={day} text={wrong ? wrong.text : c.kind === "status" || c.kind === "action" ? shown : editText(c, v, lists)} typed={typed} readOnly={!free} bad={!!wrong} placeholder={tried ? cellText(c, tried, lists) : ""} of={(n) => String(value(l, n) ?? "")} onText={onText} onTake={(e, by) => onTake(c, e, by)} onAdd={() => onAdd(c)} />
              : <span className={`cell-text${tried ? " auto" : ""}`}>{tried ? cellText(c, tried, lists) : shown}</span>}
          </td>);
      })}
    </tr>
  );
}, (a, b) => a.l.row === b.l.row && a.stamp === b.stamp && a.cols === b.cols && a.lists === b.lists && a.at === b.at && a.typed === b.typed && a.edits === b.edits && a.bad === b.bad && a.picked === b.picked && a.day === b.day && a.locked === b.locked);

/** The cell that is typed into. */
function Active({ l, c, lists, day, text, typed, readOnly, bad, placeholder, of, onText, onTake, onAdd }: {
  l: Line; c: Column; lists: Lists; day?: string; text: string; typed: string | null; readOnly: boolean; bad: boolean; placeholder: string; of: (name: string) => string; onText: (t: string | null) => void; onTake: (e: ListEntry, by: -1 | 0 | 1) => void; onAdd: () => void;
}) {
  const common = { name: c.name, label: c.label, text, typed, bad, readOnly, onText };
  if (!readOnly && c.kind === "hsn") return <HsnCell {...common} goods={lists.items ?? []} onTake={onTake} />;
  if (!readOnly && c.kind === "invoice") return <InvoiceCell {...common} gstin={of("counterparty_gstin")} noteOn={of("note_on")} onTake={onTake} />;
  const list = listOf(c, lists, day);
  const master = c.kind && MASTERS[c.kind];
  if (list) return <CellList {...common} className={right(c) ? "num" : ""} entries={c.kind === "customer" || c.kind === "supplier" ? noted(list) : list} onTake={onTake} onAdd={master ? onAdd : undefined} addLabel={MASTERS[c.kind!] === "items" ? "+ Add to the Goods/Services List" : `+ Add to the ${c.kind === "customer" ? "Customer" : "Supplier"} List`} />;
  return <input className={right(c) ? "num" : ""} name={c.name} aria-label={c.label} aria-invalid={bad || undefined} readOnly={readOnly} autoComplete="off" spellCheck={false} inputMode={NUMBERS.has(c.kind ?? "") ? "decimal" : undefined} placeholder={placeholder || (c.kind === "date" && !readOnly ? "dd-mm-yyyy" : "")}
                maxLength={c.kind === "gstin" ? 15 : c.kind === "pan" ? 10 : undefined} style={c.kind === "gstin" || c.kind === "pan" || c.name.endsWith("_no") ? { textTransform: "uppercase" } : undefined} value={typed ?? text} data-new={l.line ? "" : undefined} onChange={(e) => onText(e.target.value)} />;
}
const noted = (list: ListEntry[]) => list.map((e) => (e.note ? e : { ...e, note: String(e.value) }));

/** The goods and services of the client first, then the list of the GST network: the server looks there, because it has more than twenty thousand codes. */
function HsnCell({ typed, text, goods, onTake, ...rest }: { goods: ListEntry[]; name: string; label: string; text: string; typed: string | null; bad: boolean; readOnly: boolean; onText: (t: string | null) => void; onTake: (e: ListEntry, by: -1 | 0 | 1) => void }) {
  const asked = useLater(typed ?? text);
  const found = useQuery({ queryKey: ["gst-hsn", asked, undefined], queryFn: () => gst.hsn(asked), staleTime: Infinity, placeholderData: keepPreviousData }).data;
  const own = narrowed(goods.filter((e) => e.hsn).map((e) => ({ value: e.hsn!, label: e.hsn!, note: e.label, unit: e.unit, rate: e.rate, is_service: e.is_service })), typed ?? "");
  const entries = [...own.map((e, i) => ({ ...e, value: `${e.value}${"\u200b".repeat(i + 1)}` })), ...(found?.rows ?? []).map((e) => ({ value: e.value, label: String(e.value), note: e.label, is_service: e.is_service }))];
  return <CellList {...rest} text={text} typed={typed} searched entries={entries} onTake={(e, go) => onTake({ ...e, value: e.label }, go)} />;
}
/** The invoices a credit or debit note can be about: of its customer, those of earlier periods too. */
function InvoiceCell({ typed, text, gstin, noteOn, onTake, ...rest }: { name: string; label: string; text: string; typed: string | null; bad: boolean; readOnly: boolean; gstin: string; noteOn: string; onText: (t: string | null) => void; onTake: (e: ListEntry, by: -1 | 0 | 1) => void }) {
  const rows: InvoiceOf[] = useInvoicesOf(useLater(typed ?? text), gstin, noteOn);
  return <CellList {...rest} text={text} typed={typed} searched entries={rows.map((r) => ({ value: r.no, label: r.no, note: [r.name, dmy(r.date), `Rs ${inr(r.value)}`].filter(Boolean).join(", "), of: r }))} onTake={onTake} />;
}
function useLater(text: string) {
  const [asked, setAsked] = useState(text.trim());
  useEffect(() => { const t = setTimeout(() => setAsked(text.trim()), 200); return () => clearTimeout(t); }, [text]);
  return asked;
}
