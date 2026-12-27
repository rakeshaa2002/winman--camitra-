// One schedule of a GST return: its tables, the summary by HSN where there is one, and adding to the masters without
// leaving the row. F12 or Esc closes it, the way F11 opened it.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "../api";
import { dmy, errorText, inr } from "../format";
import { gst } from "../gstApi";
import type { Block, GridRow, HsnCheck, ListEntry, Schedule, Suggested } from "../gstApi";
import GstAmend from "./GstAmend";
import GstExcel from "./GstExcel";
import GstGrid, { rowKey } from "./GstGrid";
import type { AskMaster } from "./GstGrid";
import { HsnAgainst, HsnNotes, SeriesHint } from "./GstSummary";
import GstToolbar, { FilterBar, asSaid, Help, NOTHING, matches, partiesOf, useBackKeys } from "./GstToolbar";
import type { Around, Sought } from "./GstToolbar";
import { Where } from "./InvoicePick";
import MasterForm from "./MasterForm";

const KEYS: [string, string][] = [["Enter", "save the row, or add the new one"], ["↑ ↓", "the row above or below"], ["Ctrl+Z", "undo what you did last in this table"], ["Ctrl+Y", "do it again"], ["Ctrl+Del", "delete the row you are in"], ["Alt+Page Up / Page Down", "the table before, the table after"], ["F1", "this help"], ["F12 or Esc", "close"]];
const HOW = ["Undo takes back what you did yourself in this table, step by step, for a day. It does not go over what somebody else changed since, over an import, or over what went to the portal.", "Several tax rates on one invoice: enter the invoice number again with the next rate."];
const said = (r: GridRow) => [r.values.doc_no, r.values.counterparty_name, r.values.description].filter(Boolean).join(", ") || "this row";
const partyOf = (r: GridRow) => ({ gstin: String(r.values.counterparty_gstin ?? ""), name: String(r.values.counterparty_name ?? ""), doc: r.row_id ?? "" });

export default function GstSchedule({ reg, form, on, ret, scheduleKey, month, around, onClose, onChanged, onImported, onFetch, onKept, onFiling }: {
  reg: number; form: string; on: string; ret: number; scheduleKey: string; month?: string; /** the tables beside it */ around?: Around; onClose: () => void; onChanged: () => void; onImported: (id: number) => void; onFetch: () => void;
  /** a record of what was deleted, to be shown */ onKept: (id: number) => void; /** where the upload and the portal's answer are */ onFiling?: () => void;
}) {
  const qc = useQueryClient();
  const key = ["gst-schedule", ret, scheduleKey, month ?? ""];
  const where = useMemo(() => ({ ret, table: scheduleKey }), [ret, scheduleKey]);
  const q = useQuery({ queryKey: key, queryFn: () => gst.schedule(ret, scheduleKey, month), gcTime: 0, staleTime: 0, refetchOnWindowFocus: false });
  const s = q.data;
  const box = useRef<HTMLDivElement>(null);
  const [error, setError] = useState<{ grid: string; row: string; text: string } | null>(null);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [ask, setAsk] = useState<AskMaster | null>(null);
  const [first, setFirst] = useState<{ text: string; again: () => void; no: () => void } | null>(null); // the portal should be read before this
  const [problem, setProblem] = useState("");
  const [amend, setAmend] = useState<Block | null>(null);
  const [filled, setFilled] = useState("");
  const [help, setHelp] = useState(false);
  const [aim, setAim] = useState<{ grid: string; rows: string[] } | null>(null); // what the button Delete is about
  const [seek, setSeek] = useState<Record<string, Sought>>({});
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
  const line = useRef<Promise<boolean>>(Promise.resolve(true)); // one after the other: an older answer never overwrites a newer
  const dirty = useRef(false);
  useEffect(() => { const t = setTimeout(() => { if (!box.current?.contains(document.activeElement) || document.activeElement === box.current) (box.current?.querySelector<HTMLElement>("tr.new-row input") ?? box.current?.querySelector<HTMLElement>(".grid-table tbody tr[tabindex='0']") ?? box.current)?.focus(); }, 0); return () => clearTimeout(t); }, [!s]);

  const run = useCallback((grid: string, row: string, call: () => Promise<Schedule>, anyway?: () => Promise<Schedule>) => {
    const next = line.current.then(async () => {
      setBusy(true);
      try {
        const now = await call();
        qc.setQueryData(key, now);
        setError(null); setWarnings(now.done?.warnings ?? []); setCodes(null);
        onChanged();
        return true;
      } catch (e) {
        if (e instanceof ApiError && e.code === "fetch_first" && anyway) return await new Promise<boolean>((done) => setFirst({ text: e.message, no: () => { setFirst(null); done(false); }, again: () => { setFirst(null); anyway().then((now) => { qc.setQueryData(key, now); setError(null); setWarnings(now.done?.warnings ?? []); onChanged(); done(true); }, (x) => { setError({ grid, row, text: errorText(x) }); done(false); }); } }));
        setError({ grid, row, text: errorText(e) }); return false;
      } finally { setBusy(false); }
    });
    line.current = next;
    return next;
  }, [ret, scheduleKey, month]); // eslint-disable-line react-hooks/exhaustive-deps

  const save = (b: Block, row: GridRow | null, values: Record<string, string | number | boolean | null>) => {
    const there = row && row.row_id !== null ? row : null;
    const add = (anyway: boolean) => gst.add(ret, scheduleKey, b.key, row ? { ...values, supply_kind: row.values.supply_kind } : values, month, anyway);
    return run(b.key, row ? rowKey(b, row) : "new", () => (there ? gst.change(ret, scheduleKey, b.key, there, values, month) : add(false)), there ? undefined : () => add(true)).then((ok) => { if (ok && !there) setSeek((x) => ({ ...x, [b.key]: NOTHING })); return ok; }); // a new row is always in sight
  };
  const back = async (redo: boolean) => {
    (document.activeElement as HTMLElement | null)?.blur?.(); // a field that is still open is saved first, and is then what is taken back
    await new Promise((done) => setTimeout(done, 0));
    await run("", "", async () => { const x = await gst.undo(ret, scheduleKey, redo); const now = await gst.schedule(ret, scheduleKey, month); setGone({ kept: null, plain: true, text: `${redo ? "Done again" : "Undone"}: ${asSaid(x.said)}.` }); return now; });
    box.current?.focus();
  };
  const keys = useBackKeys(back, () => busy || dirty.current);
  const checkCodes = () => run("", "", async () => { const now = await gst.hsnCheck(ret); const table = await gst.schedule(ret, scheduleKey, month); setTimeout(() => setCodes(now), 0); return table; });
  const fromExcel = async (table: string, file: File) => {
    const take = async (anyway: boolean) => onImported((await gst.takeIn(reg, { kind: "GST_EXCEL", form, on, origin: "FILE", group: "", label: "", hint: "", accept: "", several: false, typed: false, parts: [] }, [{ file }], { table, anyway })).id);
    try { await take(false); } catch (e) {
      if (!(e instanceof ApiError) || e.code !== "fetch_first") throw e;
      setFirst({ text: e.message, no: () => setFirst(null), again: () => { setFirst(null); take(true).catch((x) => setProblem(errorText(x))); } });
    }
  };
  const remove = (b: Block, r: GridRow) => {
    if (confirm(`Delete ${said(r)}${r.of > 1 ? `, tax rate ${Number(r.values.gst_rate)}%` : ""}?${r.on_portal || r.shade === "yellow" ? "\nThe portal has it. It stays here, marked 'Delete', until an upload has told the portal and the portal has deleted it." : "\nUndo brings it back within a day. A record of it is kept."}`))
      run(b.key, rowKey(b, r), async () => { const now = await gst.remove(ret, scheduleKey, b.key, r, month); told(now, false); return now; });
  };
  const removeMany = (b: Block, rows: GridRow[]) => {
    const there = rows.filter((r) => r.on_portal).length, here = rows.length - there;
    const said = [here ? `${here} that ${here === 1 ? "is" : "are"} only here ${here === 1 ? "is" : "are"} deleted. Undo brings ${here === 1 ? "it" : "them"} back within a day.` : "", there ? `${there} that the portal has ${there === 1 ? "is" : "are"} marked 'Delete' and ${there === 1 ? "stays" : "stay"} until the portal has deleted ${there === 1 ? "it" : "them"}.` : ""].filter(Boolean).join("\n");
    if (confirm(`Delete ${rows.length} rows?\n${said}\nA record of what is deleted is kept and opened.`))
      run(b.key, "", async () => { const now = await gst.removeMany(ret, scheduleKey, b.key, rows.map((r) => r.row_id!), month); told(now, true); return now; });
  };
  const close = async (then: () => void = onClose) => {
    (document.activeElement as HTMLElement | null)?.blur?.(); // saves the field that is still open
    await new Promise((done) => setTimeout(done, 0));
    if (!(await line.current)) { line.current = Promise.resolve(true); box.current?.focus(); return; }
    if (dirty.current && !confirm("The new row is not saved yet. Close without it?")) return;
    then();
  };
  const added = (e: { id: number; [f: string]: unknown }) => {
    const a = ask!;
    const of: ListEntry = a.kind === "items" ? { value: e.id, label: String(e.description), hsn: String(e.hsn_code), rate: String(Number(e.gst_rate)), unit: String(e.uqc ?? "") } : { value: String(e.gstin), label: String(e.name), state: String(e.state_code) };
    qc.setQueryData<Schedule>(key, (old) => old && { ...old, lists: { ...old.lists, [a.kind]: [...(old.lists[a.kind] ?? []), of].sort((x, y) => x.label.localeCompare(y.label)) } });
    qc.invalidateQueries({ queryKey: ["gst-master", s!.client, a.kind] });
    setAsk(null);
    a.done(of);
  };
  const useSeries = (x: Suggested) => { const b = s!.blocks[0]; save(b, null, { nature: x.nature, from_no: x.from_no, to_no: x.to_no, total: x.total }); };
  const addRest = (b: Block) => (gst_rate: string, item_id: string, quantity: string) => run(b.key, "", () => gst.hsnRest(ret, { side: b.compare!.side, gst_rate, item_id, quantity }));
  const beside = around && { ...around, go: (to: string) => { close(() => around.go(to)); } };
  const aimed = (b: Block) => (aim?.grid === b.key ? b.rows.filter((r) => r.can_delete && aim.rows.includes(`${r.row_id}:${r.line_no}`)) : []);
  const target = s?.blocks.map((b) => ({ b, rows: aimed(b) })).find((x) => x.rows.length);
  const several = (s?.blocks.length ?? 0) > 1;
  const sheets = s?.blocks.filter((b) => b.excel) ?? []; // the two blocks of the HSN-wise summary are one sheet
  const excel = (b?: Block) => b?.excel && <GstExcel key={b.key} reg={reg} form={form} on={on} table={b.key} what={(sheets.length > 1 && b.title) || s!.label} locked={!!s!.lock || (!b.can_add && b.table !== "NIL")} onError={setProblem} onImport={(f) => fromExcel(b.key, f)} />;
  return (
    <div className="overlay" onMouseDown={() => close()}>
      <div className="drawer full-drawer" onFocusCapture={keys.onFocusCapture} ref={box} tabIndex={-1} role="dialog" aria-label={s?.label ?? "Schedule"} onMouseDown={(e) => e.stopPropagation()}
           onKeyDown={(e) => {
             if (keys.key(e)) return;
             if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); if (!e.repeat) { if (help && e.key === "Escape") setHelp(false); else close(); } }
             else if (e.key === "F1") { e.preventDefault(); setHelp((x) => !x); }
             else if (e.altKey && (e.key === "PageUp" || e.key === "PageDown")) { const to = e.key === "PageUp" ? around?.prev : around?.next; e.preventDefault(); if (to && !e.repeat) beside!.go(to.key); }
             else if (e.key === "F11") e.preventDefault(); }}>
        <div className="drawer-head">
          <h2 className="grow">{s?.label ?? "Schedule"} {s && <span className="muted small">Table {s.ref} · {s.month ? `${s.month}, in the return for ${s.period}` : s.period}</span>}</h2>
          <span className={`saving${busy ? " on" : ""}`} role="status">{busy ? "Saving…" : ""}</span>
          <button className="btn ghost" onClick={() => close()} aria-label="Close">✕</button>
        </div>
        {s && <GstToolbar steps={s.steps} busy={busy} onBack={back} around={beside} open={help} onHelp={() => setHelp(!help)} excel={sheets.length > 1 ? undefined : excel(sheets[0])}
                          remove={target ? { what: target.rows.length === 1 ? said(target.rows[0]) : `${target.rows.length} rows`, go: () => (target.rows.length === 1 ? remove(target.b, target.rows[0]) : removeMany(target.b, target.rows)) } : null}
                          help={<Help keys={KEYS} columns={s.blocks.flatMap((b) => b.columns)} notes={HOW} />}>
          {scheduleKey === "HSN" && <button type="button" className="btn sm" data-tool="hsn" disabled={busy} title="Looks up every code of the summary, its digits, its unit, and whether anything is missing" onClick={checkCodes}>Validate HSN</button>}
        </GstToolbar>}
        <div className="drawer-body stack" style={{ gap: 14 }}>
          {q.isLoading && <div className="muted">Loading…</div>}
          {q.error && !s && <div className="alert err">{errorText(q.error)}</div>}
          {s?.lock && <div className="alert info row"><span className="grow">{s.lock.reason}</span>{s.lock.code === "waiting" && onFiling && <button className="btn sm primary" onClick={onFiling}>{s.lock.by_hand ? "Enter the portal's answer" : "Check now"}</button>}</div>}
          {gone && <div className={`alert ${gone.plain ? "info" : "warn"} row`} role="status"><span className="grow">{gone.text}</span>{gone.kept && <button className="btn sm" onClick={() => onKept(gone.kept!)}>Open the record</button>}<button className="btn sm ghost" aria-label="Dismiss" onClick={() => setGone(null)}>✕</button></div>}
          {problem && <div className="alert err" role="alert">{problem}</div>}
          {s?.read_only && !s.lock && <div className="alert info" data-read-only>{s.read_only}</div>}
          {s?.to_fetch && !s.lock && <div className="alert warn row"><span className="grow">What the portal holds for this period has not been fetched. It enters invoices with an IRN by itself.</span><button className="btn sm primary" onClick={onFetch}>Fetch what the portal holds</button></div>}
          {form === "GSTR9" && scheduleKey === "HSN" && s && <div className="row"><button className="btn sm" disabled={!!s.lock || busy} onClick={() => { if (!s.blocks.some((b) => b.rows.length) || confirm("Add up the HSN of the filed GSTR-1 of the year? The rows entered here by hand are replaced; a record of them is kept.")) run("", "", async () => { const n = await gst.hsnFromReturns(ret); setFilled(`${n.rows} row${n.rows === 1 ? "" : "s"} added up from the filed GSTR-1 of the year.`); return gst.schedule(ret, scheduleKey, month); }); }}>Fill from the returns of the year</button><span className="muted small grow">{filled || "Adds up the HSN of the filed GSTR-1 of the year. The portal's own summary is fetched by itself, with Import…"}</span></div>}
          {codes && <Codes of={codes} onClose={() => setCodes(null)} />}
          {s?.series && <SeriesHint of={s.series} busy={busy} onUse={useSeries} />}
          <Where.Provider value={where}>
          {s?.blocks.map((b) => {
            const withParty = b.rows.length > 0 && b.columns.some((c) => c.name === "counterparty_gstin"), sought = (withParty && seek[b.key]) || NOTHING, some = sought !== NOTHING && (sought.text.trim() !== "" || sought.party !== "");
            const hit = new Set(some ? b.rows.filter((r) => (!sought.party || [partyOf(r).gstin, partyOf(r).name].includes(sought.party)) && matches([...Object.values(r.values), dmy(String(r.values.doc_date ?? ""))], sought.text)).map((r) => r.row_id) : []);
            const rows = some ? b.rows.filter((r) => hit.has(r.row_id)) : b.rows; // every rate of an invoice stays with it
            return (
            <section key={b.key} data-grid={b.key}>
              {(b.title || several || b.can_amend) && <div className="row grid-top"><h3 className="grid-title grow">{(b.title || s.blocks.length > 1) && <>{b.title} <span className="muted small">Table {b.ref}</span></>}</h3>
                {b.can_amend && <button className="btn sm" onClick={() => setAmend(b)}>Amend a filed one…</button>}
                {sheets.length > 1 && excel(b)}</div>}
              {withParty && <FilterBar sought={sought} onSeek={(x) => setSeek({ ...seek, [b.key]: x })} parties={partiesOf(b.rows, partyOf)} who={b.table === "INW" ? "Suppliers" : "Customers"} shown={rows.length} all={b.rows.length} />}
              <GstGrid block={some ? { ...b, rows } : b} part={some} onAim={(x) => setAim(x.length ? { grid: b.key, rows: x.map((r) => `${r.row_id}:${r.line_no}`) } : null)} lists={s.lists} busy={busy} error={error?.grid === b.key ? error : null} onSave={(r, v) => save(b, r, v)} onRemove={(r) => remove(b, r)} onRemoveMany={(rows) => removeMany(b, rows)} onKeep={(r) => run(b.key, rowKey(b, r), () => gst.keep(ret, scheduleKey, b.key, r, month))}
                       onKnown={(no) => gst.known(ret, scheduleKey, b.key, no).catch(() => ({ found: false }))} onMaster={setAsk} onDirty={(d) => { dirty.current = d; }} />
              {b.amends && <div className="muted small amend-note">The last two columns say what is amended. A row with them filled in is an amendment: it restates the whole {b.table === "ECO" ? "amount of that operator and period" : b.table === "B2C" || b.table === "ADV" ? "state and period, every rate" : "document, every rate"}, as it should have been filed.</div>}
              {b.notes.map((n) => <div key={n} className="muted small">{n}</div>)}
              {b.compare && <HsnAgainst of={b.compare} items={s.lists.items ?? []} title={b.title || s.label} locked={!!s.lock} busy={busy} onAdd={addRest(b)} onNew={(done) => setAsk({ kind: "items", typed: "", done })} />}
              {error?.grid === b.key && error.row === "" && <div className="alert err" role="alert">{error.text}</div>}
            </section>);
          })}
          </Where.Provider>
          {warnings.map((w) => <div key={w} className="alert warn" role="status">{w}</div>)}
          {s?.summary && <HsnNotes of={s.summary} />}
          {s && (s.notes.length > 0 || s.hidden.length > 0) && <ul className="statement-notes">{s.notes.map((n) => <li key={n}>{n}</li>)}{s.hidden.map((h) => <li key={h.key}>{h.label} {h.value_label}, so its column is hidden ({h.scope_label}).</li>)}</ul>}
        </div>
        <div className="drawer-foot">
          <div className="help-keys grow"><span><span className="kbd">Enter</span> save the row</span><span><span className="kbd">↑ ↓</span> other row</span><span><span className="kbd">Ctrl+Del</span> or right-click: delete</span><span><span className="kbd">F12</span> or <span className="kbd">Esc</span> close</span>
            {s?.blocks.some((b) => b.rows.some((r) => r.shade === "yellow")) && <span><i className="swatch sent" /> on the portal: what identifies it is locked</span>}</div>
          <button className="btn" onClick={() => close()}>Close</button>
        </div>
      </div>
      {first && <div className="overlay" onMouseDown={(e) => e.stopPropagation()}>
        <div className="modal small-modal stack" style={{ gap: 12 }} role="alertdialog" aria-label="Fetch first" onKeyDown={(e) => { e.stopPropagation(); if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); first.no(); } }}>
          <h2>Fetch first</h2><div>{first.text}</div>
          <div className="row"><button className="btn" onClick={first.no}>Cancel</button><span className="grow" /><button className="btn" onClick={first.again}>Enter it all the same</button><button className="btn primary" autoFocus onClick={() => { first.no(); onFetch(); }}>Fetch what the portal holds</button></div>
        </div></div>}
      {amend && <div onMouseDown={(e) => e.stopPropagation()}><GstAmend ret={ret} table={amend.table ?? amend.key} schedule={scheduleKey} title={amend.title || s?.label || ""} onClose={() => setAmend(null)}
                                                                     onDone={(said) => { setAmend(null); setWarnings(said); q.refetch(); onChanged(); }} /></div>}
      {ask && s && <div onMouseDown={(e) => e.stopPropagation()}><MasterForm client={s.client} kind={ask.kind} start={ask.kind === "items" ? { description: ask.typed } : { name: ask.typed }} onSaved={added} onCancel={() => setAsk(null)} /></div>}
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
