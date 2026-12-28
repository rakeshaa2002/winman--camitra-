// A table that is typed into: one row is open at a time, the rest is text, so that a return with many invoices stays quick.
// A change in a row is saved when the field is left; a new row with Enter. What can be typed, the tax and every check come
// from the server.
import { memo, useEffect, useRef, useState } from "react";
import { dmy, inr, parseTyped } from "../format";
import { ratesOn } from "../gstApi";
import type { Block, Column, GridRow, Known, ListEntry, Remark, Value, Values } from "../gstApi";
import Combo from "./Combo";
import HsnPick from "./HsnPick";
import InvoicePick from "./InvoicePick";
import { LONG, nearRows, useNear } from "./useNear";

const NUMBERS = new Set(["amount", "quantity", "number", "percent", "balance"]);
const WIDTH: Record<string, number> = { text: 112, gstin: 152, date: 122, amount: 106, quantity: 84, number: 84, rate: 74, state: 160, yesno: 84, item: 176, customer: 184, supplier: 184, hsn: 112, choice: 168, span: 118, unit: 150, period: 128, invoice: 168, status: 108, pan: 130, payee: 190, code: 100, known: 98, listed: 196, link: 66, balance: 106, percent: 84, digits: 84 };
const widthOf = (c: Column) => (c.wide ? 240 : c.name === "igst_same_state" ? 196 : WIDTH[c.kind ?? "text"] ?? 110); // that one has a long name
const LIST: Record<string, string> = { state: "states", unit: "units", rate: "rates", span: "spans", item: "items", customer: "customers", supplier: "suppliers", period: "periods" };
const PICK = 28; // the column of the tick boxes
/** A row can be ticked for deleting several at once: at its first rate, if it can be deleted at all. */
const pickable = (r: GridRow) => r.row_id !== null && r.can_delete && r.line_no <= 1;
type Lists = Record<string, ListEntry[]>;
/** The name of a row on the screen. Rows that are always there go by their place: they get a number only when first saved. */
export const rowKey = (block: Block, r: GridRow) => (r.row_id === null || block.rows.some((x) => x.row_id === null && !x.given) || r.values.supply_kind !== undefined && !block.can_add ? `n${block.rows.indexOf(r)}` : `${r.row_id}:${r.line_no}`);
type Draft = Record<string, string>;

const isTax = (c: Column) => !!c.of_line && ["igst", "cgst", "sgst"].includes(c.name);
const plain = (v: string) => (v.includes(".") ? v.replace(/\.?0+$/, "") : v);
const named = (list: ListEntry[] | undefined, v: Value) => list?.find((x) => String(x.value) === String(v))?.label ?? String(v ?? "");

function shownText(c: Column, v: Value, lists: Lists): string {
  if (v === null || v === undefined || v === "") return "";
  switch (c.kind) {
    case "amount": return inr(String(v), { paise: /[1-9]/.test(String(v).split(".")[1] ?? "") });
    case "quantity": return Number(v) ? plain(String(v)) : "";
    case "rate": case "percent": return `${plain(String(v))}%`;
    case "balance": return inr(String(v), { paise: /[1-9]/.test(String(v).split(".")[1] ?? "") }) || "0";
    case "listed": return named(lists[c.list ?? ""], v);
    case "date": return dmy(String(v));
    case "yesno": return v ? "Yes" : "No";
    case "choice": return c.options?.find((o) => o.value === v)?.label ?? String(v);
    case "state": case "unit": case "span": case "item": case "period": return named(lists[LIST[c.kind]], v);
    default: return String(v);
  }
}

/** The whole text of a cell that may be too narrow for it. */
const inFull = (c: Column, t: string) => (c.wide || ["listed", "choice", "payee"].includes(c.kind ?? "") || (c.kind ?? "text") === "text" && t.length > 12 ? t || undefined : undefined);

/** What is wrong with a row, under it: refused just now, by the portal, or not valid as it stands. */
const wrongWith = (r: GridRow) => (r.error ? `The portal did not take it: ${r.error}` : r.invalid ? String(r.values.hsn_status ?? "") : "");
/** "HSN status": the reason itself stands under the row. */
const Status = ({ row }: { row: GridRow }) => <span className={`badge ${row.invalid ? "err" : "ok"}`}>{row.invalid ? "Not valid" : "Valid"}</span>;

/** The value as the field holds it while it is typed. */
function asDraft(c: Column, v: Value, lists: Lists): string {
  if (v === null || v === undefined) return "";
  if (c.kind === "yesno") return v ? "yes" : "no";
  if (c.kind === "rate") return plain(String(v));
  if (c.kind === "item") return v === "" ? "" : named(lists.items, v);
  if (NUMBERS.has(c.kind ?? "")) return Number(v) ? plain(String(v)) : "";
  return String(v);
}
const forServer = (c: Column, t: string): Value => (c.kind === "percent" ? t.replace("%", "").trim() : NUMBERS.has(c.kind ?? "") ? parseTyped(t) ?? "" : c.kind === "yesno" ? t === "yes" : t.trim());

export interface AskMaster { kind: "customers" | "suppliers" | "items"; typed: string; done: (e: ListEntry) => void }

/** What is pointed out about a row, under it. */
const Remarks = ({ of, span }: { of?: Remark[]; span: number }) => (of?.length ? <tr className="row-remarks"><td colSpan={span}>{of.map((r) => <span key={r.text} className={`remark ${r.level}`}>{r.text}</span>)}</td></tr> : null);
/** A cell that opens something. */
const Opens = ({ column: c, row, lists, onCell }: { column: Column; row: GridRow; lists: Lists; onCell?: (row: GridRow, name: string) => void }) => (
  <button type="button" className={`cell-link${c.kind === "balance" && String(row.values[c.name]).startsWith("-") ? " minus" : ""}`} data-cell={c.name} onMouseDown={(e) => e.stopPropagation()} onClick={(e) => { e.stopPropagation(); onCell?.(row, c.name); }}>{shownText(c, row.values[c.name], lists)}</button>);
const opens = (c: Column) => c.kind === "link" || c.kind === "balance";
/** A small button beside a figure that has details behind it. With the keyboard: F11 in the field. */
const Dots = ({ column: c, row, onCell }: { column: Column; row: GridRow; onCell?: (row: GridRow, name: string) => void }) => (!c.opens || !onCell ? null
  : <button type="button" className="dots-btn" tabIndex={-1} title={`Details of ${c.label} (F11)`} aria-label={`Details of ${c.label}`} data-dots={c.name} onMouseDown={(e) => { e.preventDefault(); e.stopPropagation(); }} onClick={(e) => { e.stopPropagation(); onCell(row, c.name); }}>…</button>);
/** What a new row would come to, shown before it is saved. */
export type Tried = Record<string, string>;

/** One cell that something else on the page points to. n: a new number each time it is pointed to. */
export interface Aim { row: number; field: string; n: number }

export default function GstGrid({ block, lists, busy, part, local, aim, onCell, onPasteRows, onTry, onAim, onSave, onRemove, onRemoveMany, onKeep, onKnown, onMaster, onDirty, error }: {
  block: Block; lists: Lists; busy: boolean; error: { row: string; text: string } | null; /** only some of the rows are shown: the total is still of all */ part?: boolean;
  /** opens this row and goes to the field */ aim?: Aim | null;
  /** no portal has these rows: deleting is deleting */ local?: boolean; /** a cell of kind link or balance was clicked */ onCell?: (row: GridRow, name: string) => void;
  /** several cells were pasted, from the column that was typed in */ onPasteRows?: (lines: string[][], from: string) => void; onTry?: (values: Values) => Promise<Tried>;
  /** the rows a button above the table is about: those that are ticked, or else the one that was last clicked */ onAim?: (rows: GridRow[]) => void;
  /** several rows, with one confirmation */ onRemoveMany: (rows: GridRow[]) => void;
  /** row null: a new one. Tells whether it was taken. */
  onSave: (row: GridRow | null, values: Values) => Promise<boolean>;
  onRemove: (row: GridRow) => void; onKeep: (row: GridRow) => void; onKnown: (docNo: string) => Promise<Known>; onMaster: (ask: AskMaster) => void; onDirty: (dirty: boolean) => void;
}) {
  const [open, setOpen] = useState<{ key: string; field?: string } | null>(null);
  const table = useRef<HTMLTableElement>(null);
  const [fresh, setFresh] = useState(0);
  const go = (i: number, field: string) => {
    if (i >= 0 && i < block.rows.length) setOpen({ key: rowKey(block, block.rows[i]), field });
    else if (i >= block.rows.length) table.current?.querySelector<HTMLElement>("tr.new-row input:not([disabled]), tr.new-row select:not([disabled])")?.focus();
  };
  const aimed = useRef(0);
  useEffect(() => {
    const r = aim && aimed.current !== aim.n ? block.rows.find((x) => x.row_id === aim.row) : undefined;
    if (!aim || !r) return;
    aimed.current = aim.n;
    setOpen({ key: rowKey(block, r), field: aim.field });
    requestAnimationFrame(() => requestAnimationFrame(() => {
      const tr = table.current?.querySelector<HTMLElement>("tr.open");
      const cell = tr?.querySelector<HTMLElement>(`td[data-col="${CSS.escape(aim.field)}"]`), box = tr?.querySelector<HTMLElement>(`[name="${CSS.escape(aim.field)}"]`);
      (cell ?? tr)?.scrollIntoView({ block: "center", inline: "nearest" });
      box?.focus({ preventScroll: true });
    }));
  }, [aim, block.rows]); // eslint-disable-line react-hooks/exhaustive-deps
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [menu, setMenu] = useState<{ x: number; y: number; row: GridRow } | null>(null);
  const can = block.rows.filter(pickable);
  const chosen = can.filter((r) => picked.has(r.row_id!));
  useEffect(() => { if (picked.size && chosen.length !== picked.size) setPicked(new Set(chosen.map((r) => r.row_id!))); }, [block.rows]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (!menu) return; const away = () => setMenu(null); window.addEventListener("mousedown", away); window.addEventListener("keydown", away); return () => { window.removeEventListener("mousedown", away); window.removeEventListener("keydown", away); }; }, [menu]);
  const target = chosen.length ? chosen : block.rows.filter((r) => open !== null && rowKey(block, r) === open.key && r.row_id !== null && r.can_delete);
  useEffect(() => { if (target.length || !block.rows.length) onAim?.(target); }, [target.map((r) => `${r.row_id}:${r.line_no}`).join()]); // eslint-disable-line react-hooks/exhaustive-deps
  const flip = (r: GridRow) => setPicked((s) => { const n = new Set(s); if (!n.delete(r.row_id!)) n.add(r.row_id!); return n; });
  const onMenu = (e: React.MouseEvent, r: GridRow) => { if (!r.can_delete || r.row_id === null) return; e.preventDefault(); setMenu({ x: e.clientX, y: e.clientY, row: r }); };
  const marks = block.rows.some((r) => r.action || r.amendment || r.amended_in), last = marks ? 104 : 40;
  const near = useNear(table, block.rows.length);
  const long = block.rows.length > LONG;
  const opened = long && open ? block.rows.findIndex((r) => rowKey(block, r) === open.key) : -1; // stays, wherever one scrolls: something may be typed in it
  const drawn = (i: number) => !long || (i >= near.from && i < near.to) || i === opened;
  const width = block.columns.reduce((n, c) => n + widthOf(c), last + PICK);
  const span = block.columns.length + 2;
  return (
    <div className={`grid-scroll${long ? " long" : ""}`} onPaste={onPasteRows && ((e) => {
      const lines = e.clipboardData.getData("text/plain").replace(/\r/g, "").replace(/\n+$/, "").split("\n").map((l) => l.split("\t"));
      if (lines.length < 2 && lines[0].length < 2) return;
      e.preventDefault();
      onPasteRows(lines, (e.target as HTMLElement).getAttribute("name") ?? "");
    })}>
      {chosen.length > 0 && <div className="row selection" role="status"><b>{chosen.length} row{chosen.length === 1 ? "" : "s"} selected</b><button className="btn sm danger" disabled={busy} onClick={() => onRemoveMany(chosen)}>Delete selected</button><button className="btn sm" onClick={() => setPicked(new Set())}>Clear</button>
        <span className="muted small">One confirmation for all of them.{!local && " What the portal has is only marked."}</span></div>}
      <table className="grid-table" ref={table} style={{ minWidth: width }} aria-rowcount={long ? block.rows.length + 1 : undefined}>
        <colgroup><col style={{ width: PICK }} />{block.columns.map((c) => <col key={c.name} style={{ width: widthOf(c) }} />)}<col style={{ width: last }} /></colgroup>
        <thead><tr><th className="pick">{can.length > 1 && <input type="checkbox" aria-label="Select all rows" checked={chosen.length === can.length} onChange={() => setPicked(chosen.length === can.length ? new Set() : new Set(can.map((r) => r.row_id!)))} />}</th>
          {block.columns.map((c) => <th key={c.name} className={NUMBERS.has(c.kind ?? "") || c.kind === "rate" ? "num" : ""} title={c.hint || undefined}>{c.label}{c.hint && <span className="hint-mark" aria-hidden>?</span>}</th>)}<th>{marks ? "Action" : ""}</th></tr></thead>
        <tbody>
          {nearRows(block.rows.length, drawn).map((n) => {
            if ("skip" in n) return <tr key={`skipped${n.at}`} className="skipped" aria-hidden style={{ height: n.skip * near.height }}><td colSpan={span} /></tr>;
            const i = n.row, r = block.rows[i];
            const key = rowKey(block, r);
            return open?.key === key
              ? <OpenRow key={key} row={r} columns={block.columns} lists={lists} field={open.field} onSave={(v) => onSave(r, v)} onGo={(d, f) => go(i + d, f)} onLeave={() => setOpen((o) => (o?.key === key ? null : o))} onMaster={onMaster} onCell={onCell}
                         onRemove={() => onRemove(r)} onKeep={() => onKeep(r)} error={error?.row === key ? error.text : wrongWith(r)} span={span} picked={picked.has(r.row_id ?? -1)} onPick={() => flip(r)} onMenu={(e) => onMenu(e, r)} />
              : <TextRow key={key} row={r} columns={block.columns} lists={lists} onCell={onCell} onOpen={(field) => setOpen({ key, field })} onRemove={() => onRemove(r)} onKeep={() => onKeep(r)} error={error?.row === key ? error.text : wrongWith(r)}
                         picked={picked.has(r.row_id ?? -1)} onPick={() => flip(r)} onMenu={(e) => onMenu(e, r)} />;
          })}
          {block.can_add && <NewRow key={`new${fresh}`} again={fresh > 0} block={block} lists={lists} busy={busy} error={error?.row === "new" ? error.text : ""} onTry={onTry} onKnown={onKnown} onMaster={onMaster} onDirty={onDirty}
                                    onUp={(f) => go(block.rows.length - 1, f)} onSave={async (v) => { if (await onSave(null, v)) setFresh((n) => n + 1); }} />}
          {!block.rows.length && !block.can_add && <tr><td colSpan={span} className="muted">Nothing entered.</td></tr>}
        </tbody>
        {block.total && <tfoot><tr><td className="pick" />{block.columns.map((c, i) => <td key={c.name} className="num">{i === 0 ? <span className="txt-left">{part ? "Total of all" : "Total"}</span> : c.name in block.total! ? shownText({ ...c }, block.total![c.name], lists) || "0" : ""}</td>)}<td /></tr></tfoot>}
      </table>
      {menu && <div className="ctx-menu" role="menu" style={{ left: menu.x, top: menu.y }} onMouseDown={(e) => e.stopPropagation()}>
        {chosen.length > 1 && picked.has(menu.row.row_id!)
          ? <button role="menuitem" onClick={() => { setMenu(null); onRemoveMany(chosen); }}>Delete the {chosen.length} selected rows</button>
          : <button role="menuitem" onClick={() => { setMenu(null); onRemove(menu.row); }}>Delete{menu.row.on_portal ? " (the portal has it: it is marked)" : ""}</button>}
      </div>}
    </div>
  );
}

/** The tick box of a row, for deleting several at once. */
function Pick({ row, picked, onPick }: { row: GridRow; picked: boolean; onPick: () => void }) {
  return <td className="pick" onMouseDown={(e) => e.stopPropagation()}>{pickable(row) && <input type="checkbox" aria-label="Select this row" checked={picked} onChange={onPick} />}</td>;
}

const shade = (r: GridRow) => (r.shade === "yellow" ? "sent" : "") + (r.state === "DELETE_REQUESTED" ? " going" : "");

function Buttons({ row, onRemove, onKeep }: { row: GridRow; onRemove: () => void; onKeep: () => void }) {
  const first = row.line_no <= 1;
  const mark = row.action ? <span className="badge err" title="The next upload tells the portal to delete it. It stays here until the portal has">{row.action}</span>
    : first && row.amendment ? <span className="badge indigo" title="An amendment: every rate of what was filed is restated">Amends</span>
    : first && row.amended_in ? <span className="badge" title={row.amended_in}>Amended</span> : null;
  if (row.can_keep) return <>{mark}<button className="del" title="It is to be deleted on the portal. Keep it after all" onClick={(e) => { e.stopPropagation(); onKeep(); }}>↺</button></>;
  return <>{mark}{row.can_delete ? <button className="del" title="Delete this row" aria-label="Delete this row" onMouseDown={(e) => e.preventDefault()} onClick={(e) => { e.stopPropagation(); onRemove(); }}>✕</button> : null}</>;
}

const TextRow = memo(function TextRow({ row, columns, lists, onCell, onOpen, onRemove, onKeep, error, picked, onPick, onMenu }: {
  row: GridRow; columns: Column[]; lists: Lists; onCell?: (row: GridRow, name: string) => void; onOpen: (field?: string) => void; onRemove: () => void; onKeep: () => void; error: string; picked: boolean; onPick: () => void; onMenu: (e: React.MouseEvent) => void;
}) {
  const can = row.editable.length > 0;
  return <>
    <tr className={`text-row ${shade(row)}${picked ? " picked" : ""}${row.given ? " given" : ""}`} tabIndex={can ? 0 : -1} title={row.given ? "From the invoices: it is changed there" : row.state_label} onContextMenu={onMenu} onFocus={(e) => { if (can && e.target === e.currentTarget) onOpen(); }}>
      <Pick row={row} picked={picked} onPick={onPick} />
      {columns.map((c) => {
        const repeated = row.line_no > 1 && !c.of_line;
        return <td key={c.name} data-col={c.name} className={`${NUMBERS.has(c.kind ?? "") || c.kind === "rate" ? "num" : ""}${repeated ? " repeated" : ""}`} onMouseDown={(e) => { if (can) { e.preventDefault(); onOpen(c.name); } }}>{c.kind === "status" ? <Status row={row} /> : opens(c) ? <Opens column={c} row={row} lists={lists} onCell={onCell} /> : <span className="cell-text" title={inFull(c, shownText(c, row.values[c.name], lists))}>{shownText(c, row.values[c.name], lists)}</span>}<Dots column={c} row={row} onCell={onCell} /></td>;
      })}
      <td className="act"><Buttons row={row} onRemove={onRemove} onKeep={onKeep} /></td>
    </tr>
    {error && <tr className="row-error"><td colSpan={columns.length + 2} role="alert">{error}</td></tr>}
    <Remarks of={row.remarks} span={columns.length + 2} />
  </>;
}, (a, b) => a.row === b.row && a.columns === b.columns && a.lists === b.lists && a.error === b.error && a.picked === b.picked);

/** The day the rate of tax goes by: of the original for an amendment, or else of the document. */
const rateDay = (of: (name: string) => string) => [of("original_date"), of("doc_date")].find((d) => /^\d{4}-\d\d-\d\d$/.test(d));

function Field({ column: c, text, of, lists, day, disabled, placeholder, onText, onPick, onLeave, onMaster, autoFocus }: {
  column: Column; text: string; lists: Lists; /** the other fields of the row */ of: (name: string) => string; /** for the rates */ day?: string; disabled?: boolean; placeholder?: string; autoFocus?: boolean; onText: (t: string) => void; onPick: (values: Draft & { item_id?: string }) => void; onLeave: () => void; onMaster: (ask: AskMaster) => void;
}) {
  const kind = c.kind ?? "text";
  const common = { name: c.name, "aria-label": c.label, disabled, autoFocus, title: c.hint || undefined };
  if (disabled) return <input {...common} className={NUMBERS.has(kind) ? "num" : ""} value={text} readOnly />;
  if (kind === "customer" || kind === "supplier" || kind === "item") {
    const master = LIST[kind] as AskMaster["kind"];
    const pick = (e: ListEntry) => onPick(kind === "item" ? { item_label: e.label, item_id: String(e.value), ...(e.rate !== undefined ? { gst_rate: e.rate } : {}) } : { [c.name]: e.label, counterparty_gstin: String(e.value), place_of_supply: e.state ?? "" });
    return <Combo name={c.name} label={c.label} text={text} entries={lists[master] ?? []} autoFocus={autoFocus} placeholder={placeholder} onText={onText} onPick={pick} onLeave={onLeave}
                  onAdd={(typed) => onMaster({ kind: master, typed, done: pick })} addLabel={`+ Add ${kind === "item" ? "goods or a service" : `a ${kind}`} to the master…`} />;
  }
  if (kind === "payee" || kind === "code" || kind === "known") {
    const pick = (e: ListEntry) => onPick(kind === "payee" ? { [c.name]: e.label, deductee: String(e.value) } : { [c.name]: String(e.value) });
    return <Combo name={c.name} label={c.label} text={text} entries={lists[kind === "payee" ? "payees" : kind === "code" ? "codes" : "known"] ?? []} autoFocus={autoFocus} placeholder={placeholder} onText={onText} onPick={pick} onLeave={onLeave} />;
  }
  if (kind === "hsn") return <HsnPick name={c.name} label={c.label} text={text} placeholder={placeholder} autoFocus={autoFocus} onText={onText} onLeave={onLeave} onPick={(code, said, service) => onPick({ [c.name]: code, description: said.slice(0, 200), is_service: service ? "yes" : "no" })} />;
  if (kind === "invoice") return <InvoicePick name={c.name} label={c.label} text={text} gstin={of("counterparty_gstin")} noteOn={of("note_on")} placeholder={placeholder} autoFocus={autoFocus} onText={onText} onLeave={onLeave}
                                               onPick={(e) => onPick({ [c.name]: e.no, against_date: e.date, ...(of("counterparty_name") || of("counterparty_gstin") ? {} : { counterparty_name: e.name, ...(e.gstin ? { counterparty_gstin: e.gstin } : {}), ...(e.state ? { place_of_supply: e.state } : {}) }) })} />;
  if (kind === "date") return <input {...common} type="date" value={text} onChange={(e) => onText(e.target.value)} onBlur={onLeave} />;
  const choices = kind === "yesno" ? [{ value: "no", label: "No" }, { value: "yes", label: "Yes" }] : kind === "choice" ? c.options : kind === "listed" ? lists[c.list ?? ""] : kind === "rate" ? ratesOn(lists.rates, day) : kind in LIST ? lists[LIST[kind]] : undefined;
  if (choices) return (
    <select {...common} value={text} title={kind === "choice" ? choices.find((o) => String(o.value) === text)?.label : common.title} onChange={(e) => onPick({ [c.name]: e.target.value })}>
      {!choices.some((o) => String(o.value) === text) && <option value={text}>{text}</option>}
      {choices.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
    </select>
  );
  return <input {...common} className={NUMBERS.has(kind) ? "num" : ""} value={text} placeholder={placeholder} inputMode={NUMBERS.has(kind) ? "decimal" : undefined} style={kind === "gstin" || kind === "pan" || c.name.endsWith("_no") ? { textTransform: "uppercase" } : undefined}
                maxLength={kind === "gstin" ? 15 : kind === "pan" ? 10 : undefined} onChange={(e) => onText(e.target.value)} onBlur={onLeave} />;
}

function OpenRow({ row, columns, lists, field, span, error, onCell, onSave, onGo, onLeave, onMaster, onRemove, onKeep, picked, onPick, onMenu }: {
  row: GridRow; columns: Column[]; lists: Lists; field?: string; span: number; error: string; onCell?: (row: GridRow, name: string) => void; onSave: (v: Values) => Promise<boolean>; onGo: (by: number, field: string) => void; onLeave: () => void; onMaster: (ask: AskMaster) => void;
  onRemove: () => void; onKeep: () => void; picked: boolean; onPick: () => void; onMenu: (e: React.MouseEvent) => void;
}) {
  const tr = useRef<HTMLTableRowElement>(null);
  const [draft, setDraft] = useState<Draft>({});
  const sent = useRef<Draft>({}); // what is on its way or saved already: leaving the field again sends nothing twice
  const editable = (c: Column) => row.editable.includes(c.name);
  const text = (c: Column) => draft[c.name] ?? asDraft(c, row.values[c.name], lists);
  useEffect(() => {
    const cells = [...(tr.current?.querySelectorAll<HTMLInputElement>("td:not(.pick) input:not([disabled]), td:not(.pick) select:not([disabled])") ?? [])];
    // a further rate of an invoice has no number of its own: then to a plain field, because the arrows of a list belong to the list
    const el = cells.find((x) => x.name === field) ?? cells.find((x) => x.tagName === "INPUT" && x.type !== "date" && x.getAttribute("role") !== "combobox") ?? cells[0];
    el?.focus();
    if (el?.tagName === "INPUT" && el.type !== "date") el.select();
  }, []);

  const save = async (values: Draft, more: Values = {}): Promise<boolean> => {
    const changed = Object.fromEntries(Object.entries(values).filter(([k, v]) => {
      const c = columns.find((x) => x.name === k);
      return c && editable(c) && v !== (sent.current[k] ?? asDraft(c, row.values[k], lists));
    }));
    if (!Object.keys(changed).length && !Object.keys(more).length) { setDraft((d) => Object.fromEntries(Object.entries(d).filter(([k]) => !(k in values)))); return true; }
    sent.current = { ...sent.current, ...changed };
    const ok = await onSave({ ...Object.fromEntries(Object.entries(changed).filter(([k]) => k !== "item_id").map(([k, v]) => [k, forServer(columns.find((c) => c.name === k)!, v)])), ...more });
    sent.current = {};
    if (ok) setDraft((d) => Object.fromEntries(Object.entries(d).filter(([k, v]) => !(k in changed) || v !== changed[k])));
    return ok;
  };
  const leave = async (c?: Column): Promise<boolean> => {
    if (!c || !(c.name in draft)) return true;
    if (c.kind === "payee") { setDraft(({ [c.name]: _, ...rest }) => rest); return true; } // only one that was picked: a typing error must not make a new person
    if (c.kind === "item") { // only what is in the master counts
      const emptied = !draft[c.name].trim();
      setDraft(({ [c.name]: _, ...rest }) => rest);
      return emptied && row.values[c.name] ? save({}, { item_id: "" }) : true;
    }
    return save({ [c.name]: draft[c.name] });
  };
  // another row was clicked: the field goes away without being left, and what was typed in it must not
  const left = useRef(leave);
  left.current = leave;
  const at = useRef<string>("");
  useEffect(() => () => { left.current(columns.find((c) => c.name === at.current)); }, []);
  const pick = (values: Draft) => {
    const { item_id, item_label, deductee, ...rest } = values;
    if (deductee !== undefined) { setDraft((d) => ({ ...d, ...rest })); save({}, { deductee: Number(deductee) }).then(() => setDraft((d) => Object.fromEntries(Object.entries(d).filter(([k]) => !(k in rest))))); return; }
    const here = Object.fromEntries(Object.entries(rest).filter(([k]) => columns.some((c) => c.name === k && editable(c))));
    setDraft((d) => ({ ...d, ...here, ...(item_label !== undefined ? { item_id: item_label } : {}) }));
    if (item_id !== undefined) save({}, { item_id, ...(here.gst_rate !== undefined ? { gst_rate: here.gst_rate } : {}) }).then(() => setDraft(({ gst_rate: _, ...d }) => Object.fromEntries(Object.entries(d).filter(([k]) => columns.find((c) => c.name === k)?.kind !== "item")))); else save(here);
  };
  const onKey = (e: React.KeyboardEvent) => {
    const el = e.target as HTMLInputElement;
    const go = (by: number) => { e.preventDefault(); if (!e.repeat || e.key !== "Enter") leave(columns.find((c) => c.name === el.name)).then((ok) => ok && onGo(by, el.name)); };
    const behind = columns.find((c) => c.name === el.name && c.opens);
    if (behind && onCell && e.key === "F11") { e.preventDefault(); if (!e.repeat) leave(behind).then((ok) => ok && onCell(row, behind.name)); }
    else if (e.key === "Enter" || (e.key === "ArrowDown" && el.tagName !== "SELECT" && el.type !== "date")) go(1);
    else if (e.key === "ArrowUp" && el.tagName !== "SELECT" && el.type !== "date") go(-1);
    else if (e.key === "Escape" && el.name in draft) { e.preventDefault(); e.stopPropagation(); setDraft(({ [el.name]: _, ...rest }) => rest); }
    else if (e.key === "Delete" && e.ctrlKey && row.can_delete) { e.preventDefault(); onRemove(); }
  };
  return <>
    <tr ref={tr} className={`open ${shade(row)}${picked ? " picked" : ""}`} title={row.state_label} onKeyDown={onKey} onContextMenu={onMenu} onFocus={(e) => { at.current = (e.target as HTMLElement).getAttribute("name") ?? ""; }} onBlur={(e) => { if (e.relatedTarget && !tr.current?.contains(e.relatedTarget as Node)) onLeave(); }}>
      <Pick row={row} picked={picked} onPick={onPick} />
      {columns.map((c) => <td key={c.name} data-col={c.name} className={NUMBERS.has(c.kind ?? "") || c.kind === "rate" ? "num" : ""}>
        {c.kind === "status" ? <Status row={row} /> : opens(c) ? <Opens column={c} row={row} lists={lists} onCell={onCell} /> : editable(c) ? <Field column={c} text={text(c)} of={(n) => draft[n] ?? String(row.values[n] ?? "")} lists={lists} day={rateDay((n) => draft[n] ?? String(row.values[n] ?? ""))} onText={(t) => setDraft((d) => ({ ...d, [c.name]: t }))} onPick={pick} onLeave={() => leave(c)} onMaster={onMaster} /> : <span className="cell-text fixed">{shownText(c, row.values[c.name], lists)}</span>}<Dots column={c} row={row} onCell={onCell} />
      </td>)}
      <td className="act"><Buttons row={row} onRemove={onRemove} onKeep={onKeep} /></td>
    </tr>
    {error && <tr className="row-error"><td colSpan={span} role="alert">{error}</td></tr>}
    <Remarks of={row.remarks} span={span} />
  </>;
}

function NewRow({ block, lists, busy, again, error, onTry, onSave, onKnown, onMaster, onDirty, onUp }: {
  block: Block; lists: Lists; busy: boolean; again: boolean; error: string; onTry?: (values: Values) => Promise<Tried>; onSave: (v: Values) => void; onKnown: (docNo: string) => Promise<Known>; onMaster: (ask: AskMaster) => void; onDirty: (d: boolean) => void; onUp: (field: string) => void;
}) {
  const start = Object.fromEntries(Object.entries(block.start).map(([k, v]) => [k, String(v ?? "")]));
  const [draft, setDraft] = useState<Draft>(start);
  const [item, setItem] = useState("");
  const [known, setKnown] = useState<{ no: string; rates: string[] } | null>(null); // the invoice is there: one more rate of it
  const asked = useRef("");
  const [person, setPerson] = useState(""); // the payee that was picked from the list
  const [tried, setTried] = useState<Tried>({});
  const dirty = Object.entries(draft).some(([k, v]) => v !== (start[k] ?? ""));
  useEffect(() => { onDirty(dirty); return () => onDirty(false); }, [dirty]);
  const first = block.columns.find((c) => !c.read_only && !isTax(c))?.name;
  const typed = (): Values => ({ ...Object.fromEntries(block.columns.filter((c) => !c.read_only && !isTax(c) && c.kind !== "item" && (draft[c.name] ?? "") !== "").map((c) => [c.name, forServer(c, draft[c.name])])), ...(person ? { deductee: Number(person) } : {}) });
  useEffect(() => {
    if (!onTry || !dirty) { setTried({}); return; }
    let gone = false;
    const t = setTimeout(() => onTry(typed()).then((x) => !gone && setTried(x), () => undefined), 300);
    return () => { gone = true; clearTimeout(t); };
  }, [draft, person]); // eslint-disable-line react-hooks/exhaustive-deps

  const lookUp = async () => {
    const no = (draft.doc_no ?? "").trim().toUpperCase();
    if (!block.invoices || no === asked.current) return;
    asked.current = no;
    if (known) { setKnown(null); setDraft((d) => ({ ...start, doc_no: d.doc_no, ...Object.fromEntries(block.columns.filter((c) => c.of_line && c.name in d).map((c) => [c.name, d[c.name]])) })); }
    if (!no) return;
    const found = await onKnown(no);
    if (found.found && asked.current === no) {
      setKnown({ no, rates: found.rates ?? [] });
      setDraft((d) => ({ ...d, ...Object.fromEntries(block.columns.filter((c) => c.name in found.values!).map((c) => [c.name, asDraft(c, found.values![c.name], lists)])) }));
    }
  };
  const leave = (c: Column) => {
    if (c.name === "doc_no") lookUp();
    if (c.kind === "item" && !item) setDraft(({ [c.name]: _, ...rest }) => rest);
    if (c.kind === "customer" || c.kind === "supplier") {
      const typed = (draft[c.name] ?? "").trim().toLowerCase(), same = (lists[LIST[c.kind]] ?? []).filter((x) => x.label.toLowerCase() === typed);
      if (typed && same.length === 1 && !draft.counterparty_gstin) pick({ [c.name]: same[0].label, counterparty_gstin: String(same[0].value), place_of_supply: same[0].state ?? "" });
    }
    if (c.kind === "gstin" && c.name === "counterparty_gstin") { // from the master, or at least the state it begins with
      const no = (draft[c.name] ?? "").trim().toUpperCase();
      const party = (lists.customers ?? lists.suppliers)?.find((x) => x.value === no);
      setDraft((d) => ({ ...d, ...(party && !d.counterparty_name ? { counterparty_name: party.label } : {}), ...(!d.place_of_supply && no.length > 1 ? { place_of_supply: no.slice(0, 2) } : {}) }));
    }
  };
  const pick = ({ item_id, item_label, deductee, ...values }: Draft) => {
    if (deductee !== undefined) setPerson(deductee);
    if (item_id !== undefined) setItem(item_id);
    setDraft((d) => ({ ...d, ...Object.fromEntries(Object.entries(values).filter(([k]) => block.columns.some((c) => c.name === k))), ...(item_label !== undefined ? { item_id: item_label } : {}) }));
  };
  const send = () => {
    if (busy || !dirty) return;
    const mine = block.columns.filter((c) => !c.read_only && !isTax(c) && (draft[c.name] ?? "") !== "" && (!known || c.of_line || c.name === "doc_no" || c.name === "counterparty_gstin"));
    onSave({ ...Object.fromEntries(mine.filter((c) => c.kind !== "item").map((c) => [c.name, forServer(c, draft[c.name])])), ...(item && block.columns.some((c) => c.kind === "item") ? { item_id: item } : {}), ...(person ? { deductee: Number(person) } : {}) });
  };
  const onKey = (e: React.KeyboardEvent) => {
    const el = e.target as HTMLInputElement;
    if (e.key === "Enter" && !e.repeat && el.tagName !== "BUTTON") { e.preventDefault(); send(); }
    else if (e.key === "ArrowUp" && el.tagName === "INPUT" && el.type !== "date") { e.preventDefault(); onUp(el.name); }
  };
  return <>
    <tr className="new-row" onKeyDown={onKey}>
      <td className="pick" />
      {block.columns.map((c) => {
        const fixed = !!known && !c.of_line && c.name !== "doc_no";
        return <td key={c.name} className={NUMBERS.has(c.kind ?? "") || c.kind === "rate" ? "num" : ""}>
          {opens(c) ? null : c.read_only || isTax(c) ? <span className="cell-text auto" title={c.hint || undefined}>{isTax(c) ? "auto" : tried[c.name] ?? ""}</span>
            : <Field column={c} text={fixed ? shownDraft(c, draft[c.name] ?? "", lists) : draft[c.name] ?? (c.kind === "yesno" ? "no" : "")} of={(n) => draft[n] ?? ""} lists={lists} day={rateDay((n) => draft[n] ?? "")} disabled={fixed} autoFocus={again && c.name === first}
                     placeholder={tried[c.name] ? tried[c.name] : c.name === first ? "New" : c.name === "invoice_value" || c.name === "total" || (c.name === "cess" && c.of_line) ? "auto" : ""}
                     onText={(t) => { if (c.kind === "item") setItem(""); if (c.kind === "payee" || c.kind === "pan") setPerson(""); setDraft((d) => ({ ...d, [c.name]: t })); }} onPick={pick} onLeave={() => leave(c)} onMaster={onMaster} />}
        </td>;
      })}
      <td className="act"><button className="btn sm primary add-row" title="Save this row (Enter)" aria-label="Save this row" disabled={busy || !dirty} onClick={send}>✓</button></td>
    </tr>
    {known && !error && <tr className="row-hint"><td colSpan={block.columns.length + 2} role="status">{known.no} is in this return already, so this is one more rate of it. Rates so far: {known.rates.map((r) => `${r}%`).join(", ")}.</td></tr>}
    {error && <tr className="row-error"><td colSpan={block.columns.length + 2} role="alert">{error}</td></tr>}
  </>;
}
const shownDraft = (c: Column, t: string, lists: Lists) => (c.kind === "date" ? dmy(t) : c.kind === "yesno" ? (t === "yes" ? "Yes" : "No") : c.kind === "amount" ? inr(t) : c.kind === "choice" ? c.options?.find((o) => o.value === t)?.label ?? t : c.kind === "state" ? named(lists.states, t) : t);
