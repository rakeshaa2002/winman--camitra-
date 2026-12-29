// The window of one table of purchases: GSTR-2B against the books. Rows of GSTR-2B are pale yellow, those of the books white. The
// round buttons go through the four kinds of rows, each with its own remedy, and through what comes out of it. A purchase is
// typed into the empty row at the end; it is matched as soon as it is complete.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import { dmy, dmyTime, errorText, inr } from "../format";
import { gst } from "../gstApi";
import type { CellChange, Recon, ReconRow, StagedBlock, StagedLine, Tolerance, TypedRow, YearRow, YearWindow } from "../gstApi";
import { CellPick } from "./CellList";
import { ChangeLog } from "./GstImportParts";
import GstPurchase from "./GstPurchase";
import { HelpDot } from "./GstRows";
import { PartyList } from "./GstSchedule";
import { Small } from "./GstSmall";
import { FilterBar, Help, NOTHING, matches, partiesOf } from "./GstToolbar";
import type { Around, Sought } from "./GstToolbar";
import GstWindow, { Tool, ToolMenu, useAsk } from "./GstWindow";
import PasteWindow from "./PasteWindow";
import StagingGrid from "./StagingGrid";
import type { Stack } from "./StagingGrid";

const s = (n: number) => (n === 1 ? "" : "s");
const TITLES: Record<string, string> = { P_B2B: "B2B - Purchases from registered persons", P_RC: "B2B RC - Reverse Chargeable Purchases from regd. Persons", P_NOTES: "Credit / Debit notes - Received from Registered Suppliers" };
const FOR = [["return", "for this return"], ["client", "for this client"], ["firm", "for the firm"], ["installation", "for the installation"]];
const KEYS: [string, string][] = [["Type", "over the cell the cursor is on"], ["F4 or Alt+↓", "opens the list of a cell"], ["Tab or Enter", "to the right, then to the next row"], ["F2", "changes what is in the cell"], ["Ctrl+Enter", "the same into the whole marked block"], ["Ctrl+Z", "undo your last change in this view"], ["Ctrl+Y", "do it again"], ["Ctrl+C and Ctrl+V", "copy and paste, also from Excel"], ["Ctrl+Del", "delete the marked purchases"], ["Alt+Page Down", "the next table"], ["Esc or F12", "save and close"]];
const HOW = ["A purchase of the books can be typed over here. A row of GSTR-2B is as the supplier reported it: it is answered in 'ITC Availability', and not deleted.", "Only a part of the credit: type the amount in the ITC columns.", "Pending rows come over once, when a month is opened for the first time. After a change in the month before, 'Import pending rows' brings them again."];

/** A purchase that is still being typed. */
interface Draft { key: string; cells: Record<string, string>; problem: string; field: string; missing: string[] }
const fresh = (key: string): Draft => ({ key, cells: {}, problem: "", field: "", missing: [] });
const LINE: StagedLine = { key: "", kind: "line", cells: {}, formulas: null, raw: [], used: [], doc: "", problem: "", todo: "", reason: "", final: false, asked: [], dropped: false, late: false, can_late: false, typed: [], place: "", state: "", changes: [], notes: [], goes_to: "" };

/** A row of the reconciliation as a line of the grid. */
export function asLine(r: ReconRow | YearRow, i: number, all: (ReconRow | YearRow)[]): StagedLine {
  const next = all[i + 1];
  return { ...LINE, key: r.key, cells: r.cells, reason: r.reason, asked: r.open && !r.cells.availability ? ["availability"] : [], typed: r.typed, notes: r.notes, can: r.can,
    side: "\u00a0", tone: r.origin === "TWOB" ? "portal" : "books", open: r.open, broke: r.differs, pair_end: r.partner !== null && all[i - 1]?.id === r.partner && next !== undefined };
}

export default function GstPurchases({ reg: id, on, table, start, pending, around, onFetch, onBooks, onClose }: {
  reg: number; on: string; table: string; /** the view it opens with; blank: all rows */ start?: string; /** bring the pending rows of the month before at once */ pending?: boolean; around?: Around;
  onFetch: () => void; /** purchases from a file or from Tally */ onBooks: () => void; onClose: () => void;
}) {
  const qc = useQueryClient(), nav = useNavigate();
  const notes = table === "P_NOTES";
  const [view, setView] = useState(notes ? "" : start ?? "");
  const key = ["gst-recon", id, on, view, table];
  const q = useQuery({ queryKey: key, queryFn: () => gst.recon(id, on, view, table), staleTime: 0, gcTime: 0, refetchOnWindowFocus: false, placeholderData: (old) => (old?.registration.id === id && old.on === on && old.table === table ? old : undefined) });
  const d = q.data;
  const [error, setError] = useState(""), [told, setTold] = useState<string[]>([]), [busy, setBusy] = useState(0);
  const [open, setOpen] = useState<{ kind: "log" } | { kind: "about" } | { kind: "purchase"; row: number } | { kind: "party" } | { kind: "paste"; add: boolean } | null>(null);
  const [at, setAt] = useState<string | null>(null); // the row the grid is on
  const [seek, setSeek] = useState<Sought>(NOTHING), [seeking, setSeeking] = useState(false);
  const [stack, setStack] = useState<Stack | null>(null), [help, setHelp] = useState(false);
  const [drafts, setDrafts] = useState<Draft[]>([]), [next, setNext] = useState(1);
  const held = useRef(drafts); held.current = drafts;
  const { ask, asking } = useAsk();
  const box = useRef<HTMLDivElement>(null);
  const line = useRef<Promise<boolean>>(Promise.resolve(true)); // one after the other: an older answer never overwrites a newer
  const keep = useRef<Set<number>>(new Set()); // rows answered in this view stay in sight until another one is opened
  const begun = useRef(false), brought = useRef(false), suppliers = useRef<Recon["suppliers"]>(undefined);
  if (d?.suppliers) suppliers.current = d.suppliers;
  useEffect(() => { keep.current = new Set(); setError(""); }, [view]);
  const focus = () => setTimeout(() => (box.current?.querySelector<HTMLElement>(".staging") ?? box.current)?.focus({ preventScroll: true }), 40);
  useEffect(() => { if (d) focus(); }, [!d, !!d?.begun, d?.view]); // eslint-disable-line react-hooks/exhaustive-deps

  const run = useCallback((call: () => Promise<Recon>, after?: (now: Recon) => boolean | void) => {
    const then = line.current.then(async () => {
      setBusy((n) => n + 1);
      try {
        const now = await call();
        qc.setQueryData(key, now);
        qc.removeQueries({ queryKey: ["gst-screen"] }); // not the return as it was before, not even for a moment
        if (now.told.length) setTold(now.told);
        setError("");
        return after?.(now) !== false;
      } catch (e) { setError(errorText(e)); return false; } finally { setBusy((n) => n - 1); }
    });
    line.current = then;
    return then;
  }, [id, on, view, table]); // eslint-disable-line react-hooks/exhaustive-deps
  // both lists are there: matching them is what this window is opened for
  useEffect(() => {
    if (!d || q.isPlaceholderData || d.lock) return;
    if (d.action === "RECONCILE" && (!d.begun || d.stale) && !begun.current) { begun.current = true; run(() => gst.match(id, on, view, table)); }
    else if (pending && d.begun && !brought.current) { brought.current = true; run(() => gst.bringPending(id, on, view, table)); }
  }, [d, q.isPlaceholderData]); // eslint-disable-line react-hooks/exhaustive-deps

  // a pair stays a pair: when one of the two is looked for, the other one is shown beside it
  const some = seek.text.trim() !== "" || seek.party !== "";
  const seen = useMemo(() => {
    const all = d?.rows ?? [];
    if (!some) return all;
    const hit = new Set(all.filter((x) => (!seek.party || [x.cells.supplier_gstin, x.cells.supplier_name].includes(seek.party)) && matches([...Object.values(x.cells), dmy(x.cells.doc_date)], seek.text)).map((x) => x.id));
    return all.filter((x) => hit.has(x.id) || (x.partner !== null && hit.has(x.partner)));
  }, [d, some, seek]);
  const columns = useMemo(() => (d?.columns ?? []).map((c) => (c.name === "supplier_name" && suppliers.current ? { ...c, options: suppliers.current } : c)), [d?.columns]);
  const own = useMemo(() => columns.filter((c) => !c.read_only && !c.name.startsWith("itc_")).map((c) => c.name), [columns]); // the cells of a new purchase
  const said = useCallback((name: string) => columns.find((c) => c.name === name)?.label ?? name, [columns]);
  const block = useMemo<StagedBlock | null>(() => {
    if (!d?.columns.length) return null;
    const typing = drafts.map((x): StagedLine => ({ ...LINE, key: x.key, cells: x.cells, side: x.problem ? "!" : "✎", tone: "books", can: own, asked: x.missing, broke: x.field ? [x.field] : [] }));
    const spare: StagedLine[] = d.spare ? [{ ...LINE, key: `new${next}`, side: "*", tone: "books", can: own }] : [];
    return { key: d.view || "all", title: TITLES[table], editable: !d.lock, formulas: false, sides: true, bare: true, side_label: "", fixed: d.fixed, columns, rows: [...seen.map(asLine), ...typing, ...spare], total: some ? {} : d.total, ...(d.spare ? { spare: { next, can: own } } : {}) };
  }, [d, columns, own, seen, some, drafts, next, table]);

  // ------------------------------------------------------------ purchases that are typed in
  const put = (of: (all: Draft[]) => Draft[]) => { held.current = of(held.current); setDrafts(held.current); };
  const answered = (now: Recon) => {
    (now.made ?? []).forEach((m) => { if (typeof m === "number") keep.current.add(m); });
    const left = Object.entries(now.typed ?? {}).filter(([, t]) => !t.ok);
    put((all) => all.filter((x) => !now.typed?.[x.key]?.ok).map((x) => (now.typed?.[x.key] ? { ...x, ...known(x, now.typed[x.key]) } : x)));
    const wrong = left.find(([k]) => !k.startsWith("new"));
    if (wrong) { setError(wrong[1].problem); return false; }
  };
  /** What the server read and filled in, without what was typed since. */
  const known = (x: Draft, t: TypedRow, sent?: Record<string, string>): Partial<Draft> => ({ problem: t.problem, field: t.field, missing: t.missing, cells: { ...t.cells, ...Object.fromEntries(Object.entries(x.cells).filter(([n, v]) => v !== "" && (t.cells[n] === undefined || (sent && sent[n] !== v)))) } });
  const store = (keys: string[], replace = false) => {
    const rows = held.current.filter((x) => keys.includes(x.key) && Object.values(x.cells).some((v) => v !== ""));
    put((all) => all.filter((x) => !keys.includes(x.key) || rows.includes(x))); // a row that is empty again is none
    return rows.length ? run(() => gst.typePurchases(id, on, view || d!.view, table, rows.map((x) => ({ key: x.key, cells: x.cells })), [...keep.current], replace), answered) : Promise.resolve(true);
  };
  const change = async (changes: CellChange[]): Promise<boolean> => {
    const cells = changes.filter((x) => "column" in x), fresh_ = cells.filter((x) => x.key.startsWith("new")), there = cells.filter((x) => !x.key.startsWith("new"));
    let ok = true;
    if (fresh_.length) {
      const by = new Map<string, Record<string, string>>();
      fresh_.forEach((x) => by.set(x.key, { ...by.get(x.key), [x.column]: x.value }));
      put((all) => { const out = [...all]; by.forEach((v, k) => { const i = out.findIndex((x) => x.key === k); if (i < 0) out.push({ ...fresh(k), cells: v }); else out[i] = { ...out[i], cells: { ...out[i].cells, ...v }, problem: "", field: "", missing: [] }; }); return out; });
      const last = Math.max(...[...by.keys()].map((k) => Number(k.slice(3))));
      setNext((n) => Math.max(n, last + 1));
      if (by.size > 1) ok = await store([...by.keys()]);
      else {
        const [k] = by.keys(), sent = held.current.find((x) => x.key === k)!.cells;
        try { const t = (await gst.tryPurchase(id, on, table, k, sent)).typed[k]; put((all) => all.map((x) => (x.key === k ? { ...x, ...known(x, t, sent), missing: [] } : x))); setError(t.problem); } catch (e) { setError(errorText(e)); }
      }
    }
    // a purchase that has a row of the reconciliation is answered there; one without keeps the answer itself
    const facts = there.filter((x) => own.includes(x.column) && (x.key.startsWith("d") || !["supply_type", "availability", "remarks"].includes(x.column))), answers = there.filter((x) => !facts.includes(x));
    if (answers.length) {
      const send = answers.map((x) => ({ row: Number(x.key), column: x.column.replace(/^itc_/, ""), value: x.value }));
      send.forEach((c) => keep.current.add(c.row));
      ok = (await run(() => gst.answer(id, on, d!.view, table, send, [...keep.current]))) && ok;
    }
    if (facts.length) {
      const by = new Map<string, Record<string, string>>();
      facts.forEach((x) => { by.set(x.key, { ...by.get(x.key), [x.column]: x.value }); if (/^\d+$/.test(x.key)) keep.current.add(Number(x.key)); });
      ok = (await run(() => gst.typePurchases(id, on, d!.view, table, [...by].map(([k, v]) => ({ key: k, cells: v })), [...keep.current]), answered)) && ok;
    }
    return ok;
  };
  const was = useRef<string | null>(null);
  const onActive = useCallback((r: StagedLine | null) => { // a new purchase is written when its row is left
    const now = r?.key ?? null;
    if (was.current !== now && was.current?.startsWith("new") && held.current.some((x) => x.key === was.current)) store([was.current]);
    was.current = now;
    setAt(now);
  }, [id, on, view, table, !d]); // eslint-disable-line react-hooks/exhaustive-deps
  const settled = async () => { (document.activeElement as HTMLElement | null)?.blur?.(); await new Promise((done) => setTimeout(done, 0)); await line.current; if (held.current.length) await store(held.current.map((x) => x.key)); await line.current; };
  const close = async (then: () => void = onClose) => {
    await settled();
    if (held.current.length && !(await ask(`${held.current.length === 1 ? "A purchase is" : `${held.current.length} purchases are`} not complete. Close without ${held.current.length === 1 ? "it" : "them"}?`, why(held.current[0])))) { focus(); return; }
    then();
  };
  const why = (x: Draft) => x.problem || (x.missing.length ? `Still missing: ${x.missing.map(said).join(", ")}.` : "");
  const remove = async (rows: StagedLine[]) => {
    const typing = rows.filter((r) => r.key.startsWith("new")).map((r) => r.key), books = rows.filter((r) => r.tone === "books" && !r.key.startsWith("new"));
    if (!books.length && !typing.length) { if (rows.length) setError("A row of GSTR-2B cannot be deleted: answer it with No in 'ITC Availability'."); return; }
    if (books.length && !(await ask("Do you want to delete the selected rows?", `${books.length === 1 ? `${books[0].cells.doc_no}, ${books[0].cells.supplier_name || books[0].cells.supplier_gstin}` : `${books.length} purchases`}: taken out of the books here, with ${books.length === 1 ? "its answer" : "their answers"}. This cannot be undone.`))) { focus(); return; }
    put((all) => all.filter((x) => !typing.includes(x.key)));
    if (books.length) await run(() => gst.typePurchases(id, on, view || d!.view, table, books.map((r) => ({ key: r.key, drop: true as const })), [...keep.current]), answered);
    focus();
  };
  const paste = async (lines: string[][], add: boolean) => {
    setOpen(null);
    const names = own.map(said), heads = lines[0]?.map((h) => names.findIndex((n) => n.toLowerCase() === h.trim().toLowerCase())) ?? [], headed = heads.filter((i) => i >= 0).length > 1;
    const order = headed ? heads.map((i) => own[i]) : own, first = next;
    const rows = (headed ? lines.slice(1) : lines).map((l, i): Draft => ({ ...fresh(`new${first + i}`), cells: Object.fromEntries(l.map((v, j) => [order[j], v.trim()] as const).filter(([n, v]) => n && v)) })).filter((x) => Object.keys(x.cells).length);
    if (!rows.length) return;
    put((all) => [...all, ...rows]); setNext(first + rows.length + 1);
    await store(rows.map((x) => x.key), !add);
    const left = held.current.filter((x) => rows.some((r) => r.key === x.key)).length;
    setTold((t) => [...t, `${rows.length - left} row${s(rows.length - left)} pasted.${left ? ` ${left} not taken: ${left === 1 ? "it stands" : "they stand"} at the end of the table, with what is wrong in red.` : ""}`]);
    focus();
  };

  if (!d) return <GstWindow ref={box} name={table} title={TITLES[table] ?? table} help={null} helpOpen={false} onHelp={() => undefined} notes={[]} onOk={onClose}><div className={q.error ? "alert err" : "muted"}>{q.error ? errorText(q.error) : "Loading…"}</div></GstWindow>;

  const steps = [...d.steps, ...d.views], inOthers = d.others.find((x) => x.key === d.view), here = [...steps, ...d.others, ...(d.notes ? [d.notes] : [])].find((x) => x.key === d.view);
  const go = async (v: string) => { await settled(); setView(v); };
  const order = [...steps.map((x) => x.key), "all"], after = order[(Math.max(order.indexOf(inOthers ? "all" : d.view), -1) + 1) % order.length];
  const row = d.rows.find((x) => x.key === at), mate = row && d.rows.find((x) => x.id === row.partner), ofBooks = row?.origin === "BOOKS" ? row : mate?.origin === "BOOKS" ? mate : undefined, decides = row?.open ? row : mate ?? row, draft = drafts.find((x) => x.key === at) ?? drafts.find((x) => x.problem || x.missing.length);
  const typedIn = d.books.map((b) => ({ ...b, typed: b.imports.find((o) => o.typed) })), booksCount = d.books.reduce((n, b) => n + b.count, 0);
  const bring = () => run(() => gst.bringPending(id, on, view, table)), before = `Import pending rows from previous ${d.type === "MONTH" ? "month" : "quarter"}`;
  const everyone = partiesOf(d.rows, (x) => ({ gstin: x.cells.supplier_gstin, name: x.cells.supplier_name, doc: x.id }));
  const file = (call: () => Promise<unknown>) => { setError(""); settled().then(call).catch((e) => setError(errorText(e))); };
  const marked = block?.rows.find((r) => r.key === at), locked = d.lock ? "This return is locked" : undefined;
  return (
    <GstWindow ref={box} name={table} title={TITLES[table]} sub={d.period} busy={!!busy} steps={{ undo: stack?.undo ? "your last change in this view" : "", redo: stack?.redo ? "what was undone" : "" }} onBack={(redo) => stack?.back(redo)} helpOpen={help} onHelp={() => setHelp(!help)}
               around={around && { ...around, go: (to) => { close(() => around.go(to)); } }} notes={d.note ? [d.note] : []} onOk={() => close()}
               help={<Help keys={KEYS} columns={columns} notes={[...HOW, ...(d.summary?.defaults ?? [])]} />}
               tools={<>
                 <ToolMenu icon="excel" label="Excel" entries={[
                   { label: "Export data only", go: () => file(() => gst.reconExcel(id, on, d.view, table)), off: d.rows.length ? undefined : "No rows here", said: "The rows of this view" },
                   { label: "Export format", sub: [{ label: "With data", go: () => file(() => gst.excel(id, "GSTR2B", on, "", "filled")) }, { label: "Without data", go: () => file(() => gst.excel(id, "GSTR2B", on, "", "empty")) }] },
                   { label: "Paste from Excel", ...(locked ? { off: locked } : { sub: [{ label: "Overwrite", go: () => setOpen({ kind: "paste", add: false }) }, { label: "Add to existing rows", go: () => setOpen({ kind: "paste", add: true }) }] }) },
                   { label: "", line: true }, { label: "Import purchases from a file…", go: () => close(onBooks), off: locked, said: "From Tally or Excel. You see every line before it goes in" },
                   ...typedIn.filter((b) => b.typed).map((b) => ({ label: `Type them on a sheet${d.books.length > 1 ? `, ${b.period}` : ""}…`, off: locked, go: () => file(async () => { const i = await gst.takeIn(id, b.typed!, []); nav(`/gst/imports/${i.id}`); }) }))]} />
                 <Tool icon="delete" label="Delete" disabled={!!busy || !!d.lock || marked?.tone !== "books" || marked.side === "*"} title={marked?.tone === "portal" ? "A row of GSTR-2B is answered, not deleted" : "Delete the purchase the cursor is on (Ctrl+Del)"} onClick={() => marked && remove([marked])} />
                 <Tool icon="filter" label="Filter" pressed={seeking} onClick={() => { setSeeking(!seeking); if (seeking) setSeek(NOTHING); }} />
                 <Tool icon="party" label="Party list" title="Suppliers in this table" onClick={() => setOpen({ kind: "party" })} />
               </>}
               over={<>
                 {open?.kind === "party" && <PartyList who="Suppliers" of={everyone} onClose={() => { setOpen(null); focus(); }} onPick={(p) => { setOpen(null); setSeeking(true); setSeek({ text: "", party: p }); }} />}
                 {open?.kind === "log" && <div onMouseDown={(e) => e.stopPropagation()}><ChangeLog about="every answer, and every purchase corrected from here" name={["gst-recon-log", id, on]} load={() => gst.reconLog(id, on)} onClose={() => { setOpen(null); focus(); }} /></div>}
                 {open?.kind === "purchase" && <div onMouseDown={(e) => e.stopPropagation()}><GstPurchase reg={id} on={on} row={open.row} onClose={() => { setOpen(null); focus(); }} onSend={async (call) => { const ok = await run(() => call(d.view, table)); if (ok) { setOpen(null); focus(); } return ok; }} error={error} /></div>}
                 {open?.kind === "about" && <Small title="What is compared with what" name="about" wide onClose={() => { setOpen(null); focus(); }}><table className="list"><thead><tr><th>In the books</th><th>In GSTR-2B</th><th>How</th></tr></thead><tbody>{d.compared.map((c) => <tr key={c.books}><td>{c.books}</td><td>{c.twob}</td><td>{c.rule}</td></tr>)}</tbody></table>
                   <h3>What this cannot show</h3><div>{d.blind_spot} <Link to={`/gst/${id}/only-in-2a?on=${d.year_on}`}>Invoices only in GSTR-2A (not in 2B)</Link></div></Small>}
                 {open?.kind === "paste" && <PasteWindow what={TITLES[table]} columns={own.map(said)} rows={d.rows.filter((x) => x.origin === "BOOKS").length} add={open.add} onClose={() => { setOpen(null); focus(); }} onPaste={(lines, overwrite) => paste(lines, !overwrite)} />}
                 {asking}
               </>}>
      {error && <div className="alert err" role="alert">{error}</div>}
      {d.lock && <div className="alert info">{d.lock.reason}</div>}
      {d.ims?.out_of_date && <div className="alert warn row" role="status" data-outdated><span className="grow">{d.ims.out_of_date}</span><Link className="btn sm" to={`/gst/${id}/ims?on=${d.on}`}>Invoice Management System</Link></div>}
      {told.map((x) => <div key={x} className="alert info row" role="status"><span className="grow">{x}</span><button className="btn ghost sm" aria-label="Close this message" onClick={() => setTold((t) => t.filter((y) => y !== x))}>✕</button></div>)}
      {d.begun && d.waiting > 0 && !d.lock && <div className="alert warn row" role="status" data-waiting><span className="grow">{d.waiting} row{s(d.waiting)} left pending in {d.before} after this was opened: not here yet.</span><button className="btn sm primary" disabled={!!busy} onClick={bring}>{before}</button></div>}
      {!told.length && d.brought?.text && <div className="alert info" role="status">{d.brought.text}</div>}
      {d.action === "FETCH" && !d.lock && <div className="alert info row" data-to-fetch><span className="grow">GSTR-2B of {d.period} is not here yet, so there is nothing to match the books with.{d.waiting > 0 && ` ${d.waiting} pending row${s(d.waiting)} of earlier months ${d.waiting === 1 ? "waits" : "wait"} for it.`}</span><button className="btn sm primary" onClick={() => close(onFetch)}>{d.action_label}</button></div>}
      {!notes && <>
        <div className="round-line" role="radiogroup" aria-label="Which rows are shown">
          {steps.map((x) => <button key={x.key} type="button" role="radio" name={x.key} aria-checked={x.key === d.view} disabled={!d.begun} title={d.begun ? `${x.count} row${s(x.count)}${x.open ? `, ${x.open} without an answer` : ""}` : "First GSTR-2B: then the rows are matched"} className={x.key === d.view ? "on" : ""} onMouseDown={(e) => e.preventDefault()} onClick={() => go(x.key)}><i aria-hidden />{x.label}{d.begun && <span className="count">{x.count}</span>}</button>)}
          <span className="others"><button type="button" role="radio" name="others" aria-checked={!!inOthers} disabled={!d.begun} className={inOthers ? "on" : ""} onMouseDown={(e) => e.preventDefault()} onClick={() => go("all")}><i aria-hidden />Others</button>
            <span className="pick-box in-cell"><CellPick name="others-list" label="Others" options={d.others.map((x) => ({ value: x.key, label: x.label }))} value={inOthers?.key ?? ""} disabled={!d.begun} onPick={go} /></span>
            <HelpDot about="the views" text="The first four go through the rows that need a look, each with its own remedy. ITC Available and ITC not Available show what counts and what does not. Others: one side alone, the revised purchase register, what is pending, or all rows." /></span>
          <button type="button" className="btn sm next-view" name="next" disabled={!d.begun} onMouseDown={(e) => e.preventDefault()} onClick={() => go(after)}>Next</button>
        </div>
        <Ignored d={d} busy={!!busy} onPut={(scope, value) => run(() => gst.tolerance(id, on, view, table, scope, value))} />
      </>}
      {d.says && <div className="view-says row" data-says><span>{d.says}</span>{!d.lock && here && here.open > 0 && <button className="btn sm" disabled={!!busy} onClick={async () => { if (await ask(`Set 'ITC Availability' to Yes for ${here.open === 1 ? "the row" : `all ${here.open} rows`} without an answer?`, "What is answered already stays.")) await run(() => gst.answerBlank(id, on, d.view, table, "Y")); focus(); }}>Yes for the {here.open} without an answer</button>}</div>}
      {(seeking || some) && <FilterBar sought={seek} onSeek={setSeek} parties={everyone} who="Suppliers" shown={seen.length} all={d.rows.length} />}
      {block && <div className={q.isPlaceholderData ? "stale" : ""} data-grid={table}>
        <StagingGrid key={view} block={block} tab={d.view} across onChange={change} onActive={onActive} onInsert={() => {}} onDone={() => box.current?.querySelector<HTMLElement>(".win-ok")?.focus()} onStack={setStack} onRemove={remove} onPasteWindow={(add) => setOpen({ kind: "paste", add })} foot={d.summary && <Footer d={d} />} />
        {!block.rows.length && <div className="muted small">No rows here.</div>}</div>}
      {!block && <div className="muted">{busy ? "Matching…" : ""}</div>}
      <div className="line-details" role="status">
        {draft && (draft.problem || draft.missing.length > 0) && why(draft) !== error && <div className="alert warn">{why(draft)}</div>}
        {row && row.reason && <div className="alert warn"><b>{row.reason === "TAX" ? "Tax mismatch" : "Invoice details mismatch"}:</b> {row.differs.map(said).join(", ")}. {row.remedy}</div>}
        {decides?.notes.map((n) => <div key={n} className="alert info">{n}</div>)}
        {row && !d.lock && d.begun && (ofBooks?.document || row.can_part || row.apart) && <div className="row">
          {ofBooks?.document && <button className="btn sm" onClick={() => setOpen({ kind: "purchase", row: ofBooks.id })}>Correct the purchase</button>}
          {row.can_part && ofBooks && <button className="btn sm" disabled={!!busy} onClick={() => run(() => gst.tellApart(id, on, d.view, table, ofBooks.id, true))}>Not the same invoice</button>}
          {row.apart && <button className="btn sm" disabled={!!busy} onClick={() => run(() => gst.tellApart(id, on, d.view, table, row.id, false))}>May be matched again</button>}</div>}
      </div>
      {d.summary && <Into d={d} busy={!!busy} onComplete={async (done) => { if (done ? !d.open || await ask("Complete it all the same?", `${d.open} row${s(d.open!)} without an answer. Rows of the books count, those of GSTR-2B do not.`) : await ask("Take the result out of GSTR-3B again?")) await run(() => gst.complete(id, on, d.view, table, done)); }} />}
      <div className="recon-links muted small">
        <span>{d.fetched_said || "GSTR-2B: not fetched yet"}</span>{d.fetched && !d.lock && <button type="button" className="link" title="GSTR-2B changes when the portal makes it anew. What is answered here stays" onClick={() => close(onFetch)}>Fetch again</button>}
        <span>Purchases in the books: {booksCount || "none yet"}</span>
        {d.begun && !d.lock && d.before && <button type="button" className="link" name="pending" disabled={!!busy} title={`They came over from ${d.before} when this was opened for the first time. This brings those that were left pending there since`} onClick={bring}>{before}</button>}
        {d.begun && <button type="button" className="link" onClick={() => setOpen({ kind: "log" })}>What was changed</button>}
        <button type="button" className="link" onClick={() => setOpen({ kind: "about" })}>What is compared with what</button>
      </div>
    </GstWindow>
  );
}

/** The difference in tax that is nothing. Typed here, it holds for the scope that is chosen beside it. */
export function Ignored({ d, busy, yearly, onPut }: { d: { tolerance: Tolerance; lock: unknown }; busy: boolean; /** not for one return: a year has many */ yearly?: boolean; onPut: (scope: string, value: string | null) => Promise<boolean> }) {
  const t = d.tolerance;
  const [scope, setScope] = useState("client");
  const [text, setText] = useState(t.value);
  useEffect(() => setText(t.value), [t.value, t.scope]);
  const own = t.chain.find((c) => c.scope === t.scope), broader = [...t.chain].reverse().find((c) => c !== own);
  const send = () => { if (text.trim() !== t.value) onPut(scope, text.trim()).then((ok) => ok || setText(t.value)); };
  return (
    <form className="ignored" onSubmit={(e) => { e.preventDefault(); send(); }}>
      <label>Ignore Tax difference up to Rs. <input className="input num" name="tolerance" inputMode="decimal" disabled={!!d.lock} value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === "Escape" && text !== t.value) { e.preventDefault(); e.stopPropagation(); setText(t.value); } }} /></label>
      <span className={`badge${t.differs ? " warn" : ""}`} data-scope={t.scope}>{t.scope_label}</span>
      {text.trim() !== t.value && <><select className="select" aria-label="For whom this holds" value={scope} onChange={(e) => setScope(e.target.value)}>{FOR.filter(([v]) => !yearly || v !== "return").map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select><button className="btn sm primary" disabled={busy}>Set</button></>}
      {text.trim() === t.value && broader && !d.lock && (t.scope === "client" || t.scope === "return") && <button type="button" className="btn sm" disabled={busy} onClick={() => onPut(t.scope, null)}>Back to the {broader.label} ({broader.value})</button>}
    </form>
  );
}

/** The lines below the rows, inside the table: what the credit comes to for each kind of tax. */
export function Footer({ d }: { d: Recon | YearWindow }) {
  const n = d.summary!;
  return (
    <table className="itc-foot">
      <thead><tr><th scope="col">ITC Available <HelpDot about="the lines below" text={[...n.defaults, n.note].filter(Boolean).join(" ")} /></th>{n.columns.map((c) => <th key={c.name} scope="col" className="num">{c.label}</th>)}</tr></thead>
      <tbody>{n.rows.map((x) => <tr key={x.key} data-line={x.key} className={x.kind}><th scope="row">{x.kind === "less" ? `- ${x.label}` : x.label}</th>{n.columns.map((c) => <td key={c.name} className="num">{x.kind === "heading" ? "" : inr(x.values[c.name], { paise: true }) || "0.00"}</td>)}</tr>)}
        <tr className="footnote"><td colSpan={n.columns.length + 1} data-footnote>{n.footnote}{n.unanswered > 0 && ` (${n.unanswered} now)`}</td></tr></tbody>
    </table>
  );
}

/** What the difference is made of, and the step into GSTR-3B. */
function Into({ d, busy, onComplete }: { d: Recon; busy: boolean; onComplete: (done: boolean) => void }) {
  const n = d.summary!;
  return (
    <div className="recon-into">
      {n.parts.length > 0 && <details><summary>What the difference is made of</summary><table className="itc-foot"><tbody>{n.parts.map((x) => <tr key={x.key} data-line={`part-${x.key}`}><th scope="row">{x.label}</th>{n.columns.map((c) => <td key={c.name} className="num">{inr(x.values[c.name]) || "0"}</td>)}</tr>)}</tbody></table></details>}
      <span className="grow" />
      <span data-line="total">{n.total.label}: <b>{n.columns.filter((c) => Number(n.total.values[c.name])).map((c) => `${c.label} ${inr(n.total.values[c.name])}`).join(", ") || "nil"}</b></span>
      {d.completed_at ? <><span className="badge ok" title={`Completed on ${dmyTime(d.completed_at)}${d.completed_by && ` by ${d.completed_by}`}. It is in GSTR-3B and follows every change made here.`}>In GSTR-3B</span>{!d.lock && <button className="btn sm" disabled={busy} onClick={() => onComplete(false)}>Take it out of GSTR-3B</button>}</>
        : !d.lock && <button className="btn sm primary" name="complete" disabled={busy} onClick={() => onComplete(true)}>Complete: put it into GSTR-3B</button>}
    </div>
  );
}
