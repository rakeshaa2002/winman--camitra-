// One schedule of a GST return in its window: its tables, the summary by HSN where there is one, and adding to the masters
// without leaving the row. OK, F12 or Esc saves and closes, the way F11 opened it.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "../api";
import { dayText, dmy, errorText, inr } from "../format";
import { gst } from "../gstApi";
import type { Block, GridRow, HsnCheck, ListEntry, Schedule, Suggested, Values } from "../gstApi";
import CellGrid from "./CellGrid";
import type { AskMaster, GridHandle, Saved } from "./CellGrid";
import GstAmend from "./GstAmend";
import { HsnAgainst, HsnNotes, SeriesHint, hsnSays } from "./GstSummary";
import { FilterBar, asSaid, Help, NOTHING, matches, partiesOf, useBackKeys } from "./GstToolbar";
import type { Around, Sought } from "./GstToolbar";
import GstWindow, { Tool, ToolMenu, useAsk } from "./GstWindow";
import { Where } from "./InvoicePick";
import MasterForm from "./MasterForm";
import PasteWindow from "./PasteWindow";

const KEYS: [string, string][] = [["Tab or Enter", "the next cell, and after the last one the next row"], ["↑ ↓", "the row above or below"], ["F4 or Alt+↓", "open the list of the cell; type to narrow it down"], ["F2", "edit what is in the cell"], ["F3", "add to the Customer, Supplier or Goods/Services List"], ["Ctrl+Z / Ctrl+Y", "undo, do again"], ["Ctrl+Del", "delete the row"], ["Shift+F10", "the menu of the row: insert, cut, copy, paste"], ["Ctrl+V", "paste rows copied in Excel"], ["Alt+Page Up / Page Down", "the table before, the table after"], ["F12 or Esc", "save and close"]];
const HOW = ["A row is saved when you leave it. There is always one empty row at the end to type in.", "Click the grey cell at the left of a row to choose it; with Shift or Ctrl several.", "White: can be typed. Grey: locked or worked out. Pale yellow: the row came from the portal, or the portal has it.", "Undo takes back what you did yourself in this table, step by step, for a day. It does not go over what somebody else changed since, over an import, or over what went to the portal."];
const said = (r: GridRow) => [r.values.doc_no, r.values.counterparty_name, r.values.description].filter(Boolean).join(", ") || "this row";
const partyOf = (r: GridRow) => ({ gstin: String(r.values.counterparty_gstin ?? ""), name: String(r.values.counterparty_name ?? ""), doc: r.row_id ?? "" });
const same = (a: Block, b: Block) => a.columns.map((c) => c.name + c.label).join() === b.columns.map((c) => c.name + c.label).join();

export default function GstSchedule({ reg, form, on, ret, scheduleKey, month, around, onClose, onChanged, onImported, onFetch, onKept, onFiling }: {
  reg: number; form: string; on: string; ret: number; scheduleKey: string; month?: string; /** the tables beside it */ around?: Around; onClose: () => void; onChanged: () => void; onImported: (id: number) => void; onFetch: () => void;
  /** a record of what was deleted, to be shown */ onKept: (id: number) => void; /** where the upload and the portal's answer are */ onFiling?: () => void;
}) {
  const qc = useQueryClient();
  const key = ["gst-schedule", ret, scheduleKey, month ?? ""];
  const where = useMemo(() => ({ ret, table: scheduleKey }), [ret, scheduleKey]);
  const q = useQuery({ queryKey: key, queryFn: () => gst.schedule(ret, scheduleKey, month), gcTime: 0, staleTime: 0, refetchOnWindowFocus: false });
  const s = q.data;
  const box = useRef<HTMLDivElement>(null), file = useRef<HTMLInputElement>(null);
  const grids = useRef<(GridHandle | null)[]>([]);
  const used = useRef(0); // the grid the cursor was in last: the one a button is about
  const { ask, asking } = useAsk();
  const [problem, setProblem] = useState("");
  const [warnings, setWarnings] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [master, setMaster] = useState<AskMaster | null>(null);
  const [first, setFirst] = useState<{ text: string; again: () => void; no: () => void } | null>(null); // the portal should be read before this
  const [amend, setAmend] = useState<Block | null>(null);
  const [help, setHelp] = useState(false);
  const [aim, setAim] = useState<string[]>([]); // what the button Delete is about, for each grid
  const [seek, setSeek] = useState<Sought>(NOTHING);
  const [seeking, setSeeking] = useState(false);
  const [list, setList] = useState(false); // the customers or suppliers of the table
  const [paste, setPaste] = useState<{ b: Block; add: boolean } | null>(null);
  const [codes, setCodes] = useState<HsnCheck | null>(null);
  const [gone, setGone] = useState<{ text: string; kept: number | null; /** nothing is gone: it only says what was done */ plain?: boolean } | null>(null);
  /** What a delete did. A set of rows is shown by itself, as the record of what is gone; one row only says so. */
  const told = (now: Schedule, several: boolean) => {
    const d = now.done;
    if (!d || (!d.deleted && !d.marked)) return;
    const n = (k: number) => `${k} row${k === 1 ? "" : "s"}`;
    setGone({ kept: d.kept ?? null, text: [d.deleted ? `${n(d.deleted)} deleted. A record of what was deleted is kept.` : "", d.marked ? `${n(d.marked)} marked 'Delete': the portal has ${d.marked === 1 ? "it" : "them"}, so ${d.marked === 1 ? "it stays" : "they stay"} here until an upload has told the portal and the portal has done it.` : ""].filter(Boolean).join(" ") });
    if (several && d.kept) onKept(d.kept);
  };
  const line = useRef<Promise<unknown>>(Promise.resolve()); // one after the other: an older answer never overwrites a newer
  useEffect(() => { const t = setTimeout(() => { if (s && !s.lock && (!box.current?.contains(document.activeElement) || document.activeElement === box.current)) grids.current[0]?.focus(); else if (!box.current?.contains(document.activeElement)) box.current?.focus(); }, 0); return () => clearTimeout(t); }, [!s]); // eslint-disable-line react-hooks/exhaustive-deps

  const run = useCallback((call: () => Promise<Schedule>, anyway?: () => Promise<Schedule>, quiet = false): Promise<Saved & { now?: Schedule }> => {
    const taken = (now: Schedule) => { qc.setQueryData(key, now); setProblem(""); setWarnings(now.done?.warnings ?? []); setCodes(null); onChanged(); return { ok: true, now, row_id: now.done?.row_id, line_no: now.done?.line_no }; };
    const refused = (e: unknown) => { const text = errorText(e); if (!quiet) setProblem(text); return { ok: false, text }; };
    const next = line.current.then(async () => {
      setBusy(true);
      try { return taken(await call()); } catch (e) {
        if (!(e instanceof ApiError && e.code === "fetch_first" && anyway)) return refused(e);
        return await new Promise<Saved>((done) => setFirst({ text: e.message, no: () => { setFirst(null); done({ ok: false, text: e.message }); }, again: () => { setFirst(null); anyway().then((now) => done(taken(now)), (x) => done(refused(x))); } }));
      } finally { setBusy(false); }
    });
    line.current = next;
    return next;
  }, [ret, scheduleKey, month]); // eslint-disable-line react-hooks/exhaustive-deps

  const save = async (b: Block, row: GridRow | null, values: Values): Promise<Saved> => {
    const there = row && row.row_id !== null ? row : null;
    // a row that is always there, or that the sales give, becomes one of its own when it is typed in
    const own: Values = !row ? values : row.name ? { place_of_supply: row.values.place_of_supply, taxable_value: row.values.taxable_value, igst: row.values.igst, ...values, over: true } : { ...values, supply_kind: row.values.supply_kind };
    const add = (anyway: boolean) => gst.add(ret, scheduleKey, b.key, own, month, anyway);
    const done = await run(() => (there ? gst.change(ret, scheduleKey, b.key, there, values, month) : add(false)), there ? undefined : () => add(true), true);
    if (done.ok && !there) setSeek(NOTHING); // a new row is always in sight
    return done;
  };
  const settled = async () => { let ok = true; for (const g of grids.current) if (g) ok = (await g.flush()) && ok; await line.current; return ok; };
  const back = async (redo: boolean) => {
    await settled(); // a cell that is still open is saved first, and is then what is taken back
    await run(async () => { const x = await gst.undo(ret, scheduleKey, redo); const now = await gst.schedule(ret, scheduleKey, month); setGone({ kept: null, plain: true, text: `${redo ? "Done again" : "Undone"}: ${asSaid(x.said)}.` }); return now; });
    grids.current[used.current]?.focus();
  };
  const keys = useBackKeys(back, () => busy);
  const checkCodes = async () => { await settled(); await run(async () => { const now = await gst.hsnCheck(ret); const table = await gst.schedule(ret, scheduleKey, month); setTimeout(() => setCodes(now), 0); return table; }); };
  const fromExcel = async (table: string, f: File) => {
    const take = async (anyway: boolean) => onImported((await gst.takeIn(reg, { kind: "GST_EXCEL", form, on, origin: "FILE", group: "", label: "", hint: "", accept: "", several: false, typed: false, parts: [] }, [{ file: f }], { table, anyway })).id);
    try { await take(false); } catch (e) {
      if (!(e instanceof ApiError) || e.code !== "fetch_first") { setProblem(errorText(e)); return; }
      setFirst({ text: e.message, no: () => setFirst(null), again: () => { setFirst(null); take(true).catch((x) => setProblem(errorText(x))); } });
    }
  };
  const remove = async (b: Block, rows: GridRow[], chosen = false) => {
    const there = rows.filter((r) => r.on_portal).length, here = rows.length - there, one = rows.length === 1;
    const more = [one ? `${said(rows[0])}${rows[0].of > 1 && !rows[0].on_portal ? `, tax rate ${Number(rows[0].values.gst_rate)}` : ""}.` : `${rows.length} rows.`, here ? "Undo brings back what is only here, for a day. A record of it is kept." : "", there ? `${one ? "The portal has it: it stays" : `The portal has ${there}: they stay`} here, marked 'Delete', until an upload has told the portal and the portal has deleted ${one ? "it" : "them"}.` : ""].filter(Boolean).join("\n");
    if (!chosen && !(await ask("Do you want to delete the selected rows?", more))) { grids.current[used.current]?.focus(); return; }
    await run(async () => { const now = one ? await gst.remove(ret, scheduleKey, b.key, rows[0], month) : await gst.removeMany(ret, scheduleKey, b.key, [...new Set(rows.map((r) => r.row_id!))], month); told(now, !one); return now; });
    grids.current[used.current]?.focus();
  };
  const close = async (then: () => void = onClose) => {
    if (!(await settled())) {
      const why = grids.current.map((g) => g?.open()).find(Boolean) ?? "";
      if (!(await ask("A row is not saved. Close without it?", why, "Yes", "No"))) { grids.current[used.current]?.focus(); return; }
      grids.current.forEach((g) => g?.drop());
    }
    then();
  };
  const added = (e: { id: number; [f: string]: unknown }) => {
    const a = master!;
    const of: ListEntry = a.kind === "items" ? { value: e.id, label: String(e.description), hsn: String(e.hsn_code), rate: String(Number(e.gst_rate)), unit: String(e.uqc ?? "") } : { value: String(e.gstin), label: String(e.name), state: String(e.state_code) };
    qc.setQueryData<Schedule>(key, (old) => old && { ...old, lists: { ...old.lists, [a.kind]: [...(old.lists[a.kind] ?? []), of].sort((x, y) => x.label.localeCompare(y.label)) } });
    qc.invalidateQueries({ queryKey: ["gst-master", s!.client, a.kind] });
    setMaster(null);
    a.done(of);
  };
  const useSeries = (x: Suggested) => { const b = s!.blocks[0]; run(() => gst.add(ret, scheduleKey, b.key, { nature: x.nature, from_no: x.from_no, to_no: x.to_no, total: x.total }, month)); };
  const addRest = (b: Block) => async (gst_rate: string, item_id: string, quantity: string) => (await run(() => gst.hsnRest(ret, { side: b.compare!.side, gst_rate, item_id, quantity }))).ok;
  const pasted = async (b: Block, columns: string[], lines: string[][], overwrite: boolean) => {
    let left: Awaited<ReturnType<typeof gst.paste>>["refused"] = [];
    const send = (anyway: boolean) => async () => { const x = await gst.paste(ret, scheduleKey, { grid: b.key, columns, lines, overwrite, anyway }, month); left = x.refused; const n = x.taken; setGone({ kept: x.kept ?? null, plain: true, text: `${n} row${n === 1 ? "" : "s"} pasted.${left.length ? ` ${left.length} not taken: ${left.length === 1 ? "it stands in the table in red, with the reason under it" : "they stand in the table in red, with the reason under them"}.` : ""}` }); return x.now; };
    await run(send(false), send(true));
    return left;
  };

  // blocks with the same columns are one table, with a line for the name of each
  const tables = useMemo(() => { const out: Block[][] = []; for (const b of s?.blocks ?? []) { const l = out[out.length - 1]; if (l && same(l[0], b)) l.push(b); else out.push([b]); } return out; }, [s?.blocks]);
  const withParty = !!s?.blocks.some((b) => b.columns.some((c) => c.name === "counterparty_gstin")), who = s?.blocks.some((b) => b.table === "INW") ? "Suppliers" : "Customers";
  const tooled = withParty && (scheduleKey === "B2B" || s?.blocks.some((b) => b.table === "INW")); // Filter and Party list: B2B sales and all purchases
  const some = seek.text.trim() !== "" || seek.party !== "";
  const shown = (b: Block): Block => {
    if (!some) return b;
    const hit = new Set(b.rows.filter((r) => (!seek.party || [partyOf(r).gstin, partyOf(r).name].includes(seek.party)) && matches([...Object.values(r.values), dmy(String(r.values.doc_date ?? "")), dayText(String(r.values.doc_date ?? ""))], seek.text)).map((r) => r.row_id));
    return { ...b, rows: b.rows.filter((r) => hit.has(r.row_id)) }; // every rate of an invoice stays with it
  };
  const everyone = useMemo(() => partiesOf(s?.blocks.flatMap((b) => b.rows) ?? [], partyOf), [s?.blocks]);
  const beside = around && { ...around, go: (to: string) => { close(() => around.go(to)); } };
  const locked = !!s?.lock;
  const sheet = s?.blocks.find((b) => b.excel);
  const out = (how: "data" | "filled" | "empty") => settled().then(() => gst.excel(reg, form, on, sheet!.key, how)).catch((e) => setProblem(errorText(e)));
  const addUpYear = async () => {
    if (s!.blocks[0].rows.length && !(await ask("Add up the HSN of the filed GSTR-1 of the year?", "The rows entered here by hand are replaced; a record of them is kept."))) return;
    await settled();
    await run(async () => { const n = await gst.hsnFromReturns(ret); setGone({ kept: null, plain: true, text: `${n.rows} row${n.rows === 1 ? "" : "s"} added up from the filed GSTR-1 of the year.` }); return gst.schedule(ret, scheduleKey, month); });
  };
  /** The outward HSN summary of the year is a request of its own at the portal, so it has its own download icon. */
  const ofBlock = (b: Block) => (form === "GSTR9" && b.key === "HSN_OUT" ? <ToolMenu small icon="download" name="hsn-year" label="Download the HSN-wise summary of outward supplies" disabled={busy} entries={[
    { label: "Import to software", go: onFetch, off: locked ? "This return is locked" : undefined, said: "The portal makes this summary by itself, apart from the other tables" },
    { label: "Add up the filed GSTR-1 of the year", go: addUpYear, off: locked ? "This return is locked" : undefined, said: "Without the portal: from the returns kept here" }]} /> : null);
  const target = aim[used.current] ?? "";
  const tries = useCallback(async (b: Block, values: Values) => (await gst.tryRow(ret, scheduleKey, b.key, values, month)).values, [ret, scheduleKey, month]);
  const notes = [...(s?.blocks.flatMap((b) => [...b.notes, ...(b.amends ? [`${b.table === "B2C" || b.table === "ADV" ? "The last column says which period is amended. A row with it" : "The last two columns say what is amended. A row with them"} filled in is an amendment: it restates the whole ${b.table === "ECO" ? "amount of that operator and period" : b.table === "B2C" || b.table === "ADV" ? "state and period, every rate" : "document, every rate"}, as it should have been filed.`] : [])]) ?? []), ...(s?.notes ?? []), ...(s?.hidden.map((h) => `${h.label} ${h.value_label}, so its column is hidden (${h.scope_label}).`) ?? [])];
  return (
    <GstWindow ref={box} name={scheduleKey} title={s?.label ?? "Schedule"} sub={s ? (s.month ? `${s.month}, in the return for ${s.period}` : s.period) : ""} busy={busy} steps={s?.steps} onBack={s ? back : undefined} around={beside} helpOpen={help} onHelp={() => setHelp(!help)} notes={[...new Set([...(s?.summary ? hsnSays(s.summary) : []), ...notes])]} onOk={() => close()}
               onKeyDown={(e) => keys.key(e)} onFocusCapture={keys.onFocusCapture}
               help={<Help keys={KEYS} columns={s?.blocks.flatMap((b) => b.columns)} notes={HOW} />}
               tools={s && <>
                 {sheet && <ToolMenu icon="excel" label="Excel" entries={[
                   { label: "Export data only", go: () => out("data") }, { label: "Export format", sub: [{ label: "With data", go: () => out("filled") }, { label: "Without data", go: () => out("empty") }] },
                   { label: "Paste from Excel", ...(locked || !sheet.can_add ? { off: "This return is locked" } : { sub: [{ label: "Overwrite", go: () => setPaste({ b: sheet, add: false }) }, { label: "Add to existing rows", go: () => setPaste({ b: sheet, add: true }) }] }) },
                   { label: "", line: true }, { label: "Import an Excel file…", go: () => file.current?.click(), off: locked ? "This return is locked" : undefined, said: "You see every line before it goes in" }]} />}
                 <Tool icon="delete" label="Delete" disabled={busy || !target} title={target ? `Delete ${target} (Ctrl+Del)` : "Click a row first"} onClick={() => grids.current[used.current]?.remove()} />
                 {tooled && <><Tool icon="filter" label="Filter" pressed={seeking} onClick={() => { setSeeking(!seeking); if (seeking) setSeek(NOTHING); }} /><Tool icon="party" label="Party list" title={`${who} in this table`} onClick={() => setList(true)} /></>}
                 {scheduleKey === "HSN" && <Tool icon="check" name="hsn" label="Validate HSN" disabled={busy} title="Looks up every code of the summary, its digits, its unit, and whether anything is missing" onClick={checkCodes} />}
               </>}
               over={<>
                 {first && <div className="overlay ask-over" onMouseDown={(e) => e.stopPropagation()}>
                   <div className="modal small-modal stack" style={{ gap: 12 }} role="alertdialog" aria-label="Fetch first" onKeyDown={(e) => { e.stopPropagation(); if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); first.no(); } }}>
                     <h2>Fetch first</h2><div>{first.text}</div>
                     <div className="row"><button className="btn" onClick={first.no}>Cancel</button><span className="grow" /><button className="btn" onClick={first.again}>Enter it all the same</button><button className="btn primary" autoFocus onClick={() => { first.no(); onFetch(); }}>Fetch what the portal holds</button></div>
                   </div></div>}
                 {amend && <div onMouseDown={(e) => e.stopPropagation()}><GstAmend ret={ret} table={amend.table ?? amend.key} schedule={scheduleKey} title={amend.title || s?.label || ""} onClose={() => setAmend(null)} onDone={(w) => { setAmend(null); setWarnings(w); q.refetch(); onChanged(); }} /></div>}
                 {master && s && <div onMouseDown={(e) => e.stopPropagation()}><MasterForm client={s.client} kind={master.kind} start={master.kind === "items" ? { description: master.typed } : { name: master.typed }} onSaved={added} onCancel={() => { setMaster(null); grids.current[used.current]?.focus(); }} /></div>}
                 {paste && <PasteWindow what={paste.b.title || s?.label || ""} columns={paste.b.columns.filter((c) => !c.read_only && c.kind !== "action" && !c.extra).map((c) => c.label)} rows={new Set(paste.b.rows.filter((r) => r.row_id !== null && !r.on_portal).map((r) => r.row_id)).size} add={paste.add} onClose={() => { setPaste(null); grids.current[used.current]?.focus(); }}
                                         onPaste={async (rows, overwrite) => { const b = s!.blocks.find((x) => x.key === paste.b.key)!; setPaste(null); await settled(); grids.current[tables.findIndex((t) => t.some((x) => x.key === b.key))]?.pasteInto(b.key, rows, overwrite); }} />}
                 {list && <PartyList who={who} of={everyone} onClose={() => { setList(false); grids.current[used.current]?.focus(); }} onPick={(id) => { setList(false); setSeeking(true); setSeek({ text: "", party: id }); }} />}
                 {asking}
               </>}>
      <input ref={file} type="file" hidden accept=".xlsx" aria-label={`Excel file for ${s?.label ?? ""}`} onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f && sheet) fromExcel(sheet.key, f); }} />
      {q.isLoading && <div className="muted">Loading…</div>}
      {q.error && !s && <div className="alert err">{errorText(q.error)}</div>}
      {s?.lock && <div className="alert info row"><span className="grow">{s.lock.reason}</span>{s.lock.code === "waiting" && onFiling && <button className="btn sm primary" onClick={onFiling}>{s.lock.by_hand ? "Enter the portal's answer" : "Check now"}</button>}</div>}
      {gone && <div className={`alert ${gone.plain ? "info" : "warn"} row`} role="status"><span className="grow">{gone.text}</span>{gone.kept && <button className="btn sm" onClick={() => onKept(gone.kept!)}>Open the record</button>}<button className="btn sm ghost" aria-label="Dismiss" onClick={() => setGone(null)}>✕</button></div>}
      {problem && <div className="alert err" role="alert">{problem}</div>}
      {s?.read_only && <div className="red-line" data-read-only>{s.read_only}</div>}
      {s?.to_fetch && !s.lock && <div className="alert warn row"><span className="grow">What the portal holds for this period has not been fetched. It enters invoices with an IRN by itself.</span><button className="btn sm primary" onClick={onFetch}>Fetch what the portal holds</button></div>}
      {codes && <Codes of={codes} onClose={() => setCodes(null)} />}
      {s?.series && <SeriesHint of={s.series} busy={busy} onUse={useSeries} />}
      {(seeking || some) && s && <FilterBar sought={seek} onSeek={setSeek} parties={everyone} who={who} shown={s.blocks.reduce((n, b) => n + shown(b).rows.length, 0)} all={s.blocks.reduce((n, b) => n + b.rows.length, 0)} />}
      {s?.blocks.some((b) => b.can_amend) && <div className="row">{s.blocks.filter((b) => b.can_amend).map((b) => <button key={b.key} className="btn sm" onClick={() => setAmend(b)}>Amend a filed one{s.blocks.length > 1 && b.title ? `: ${b.title}` : ""}…</button>)}</div>}
      <Where.Provider value={where}>
        {s && tables.map((t, i) => (
          <section key={t[0].key} data-grid={t.map((b) => b.key).join(" ")} onFocusCapture={() => { used.current = i; }} onMouseDownCapture={() => { used.current = i; }}>
            <CellGrid ref={(g) => { grids.current[i] = g; }} tools={ofBlock} blocks={t.map(shown)} lists={s.lists} last={s.last} busy={busy} locked={locked} part={some} onSave={save} onRemove={remove} onKeep={(b, r) => run(() => gst.keep(ret, scheduleKey, b.key, r, month))} onKnown={(b, no) => gst.known(ret, scheduleKey, b.key, no).catch(() => ({ found: false }))}
                      onMaster={setMaster} onTry={tries} onPaste={pasted} onPasteWindow={(b, add) => setPaste({ b, add })} onTarget={(what) => setAim((a) => { const n = [...a]; n[i] = what; return n; })} />
            {t.map((b) => b.compare && <HsnAgainst key={b.key} of={b.compare} items={s.lists.items ?? []} title={b.title || s.label} locked={locked} busy={busy} onAdd={addRest(b)} onNew={(done) => setMaster({ kind: "items", typed: "", done })} />)}
          </section>))}
      </Where.Provider>
      {warnings.map((w) => <div key={w} className="alert warn" role="status">{w}</div>)}
      {s?.summary && <HsnNotes of={s.summary} />}
    </GstWindow>
  );
}

/** Everybody the table has rows of. A click shows only theirs. */
export function PartyList({ who, of, onPick, onClose }: { who: string; of: { id: string; label: string; rows: number }[]; onPick: (id: string) => void; onClose: () => void }) {
  return (
    <div className="overlay ask-over" onMouseDown={onClose}>
      <div className="modal small-modal stack" role="dialog" aria-label="Party list" style={{ gap: 10 }} onMouseDown={(e) => e.stopPropagation()} onKeyDown={(e) => { e.stopPropagation(); if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); onClose(); } }}>
        <h2>Party list</h2>
        <div className="muted small">{who} with rows in this table. Choose one to see only those rows.</div>
        <div className="party-list">{of.map((p, i) => <button key={p.id} type="button" autoFocus={!i} onClick={() => onPick(p.id)}><span>{p.label}</span><span className="muted small">{p.rows}</span></button>)}{!of.length && <span className="muted">Nobody yet.</span>}</div>
        <div className="row"><span className="grow" /><button className="btn" autoFocus={!of.length} onClick={onClose}>Close</button></div>
      </div>
    </div>
  );
}

/** "Validate HSN": the codes with something wrong first. */
function Codes({ of, onClose }: { of: HsnCheck; onClose: () => void }) {
  const rows = [...of.rows].sort((a, b) => Number(b.wrong.length > 0) - Number(a.wrong.length > 0));
  return (
    <section className="stack hsn-check" data-hsn-check>
      <div className={`alert ${of.ok ? "info" : "warn"} row`} role="status"><span className="grow"><b>{of.said}</b>{of.also.map((x) => <div key={x}>{x}</div>)}</span><button className="btn sm ghost" aria-label="Close the check" onClick={onClose}>✕</button></div>
      {rows.length > 0 && <table className="statement">
        <thead><tr><th>HSN</th><th>What the list says</th><th>Supplies to</th><th className="num">Rate of Tax</th><th className="num">Taxable Value</th><th>Where from</th><th>Result</th></tr></thead>
        <tbody>{rows.map((r, i) => <tr key={i} className={r.wrong.length ? "bad" : ""}><td>{r.code}</td><td>{r.said}</td><td>{r.supplied_to}</td><td className="num">{Number(r.gst_rate)}%</td><td className="num">{inr(r.taxable_value)}</td><td>{r.origin}</td><td>{r.wrong.length ? r.wrong.map((w) => <div key={w}>{w}</div>) : "Right"}</td></tr>)}</tbody></table>}
    </section>
  );
}
