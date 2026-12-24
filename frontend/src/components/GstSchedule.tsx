// One schedule of a GST return: its tables, the summary by HSN where there is one, and adding to the masters without
// leaving the row. F12 or Esc closes it, the way F11 opened it.
import { useCallback, useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "../api";
import { errorText, inr } from "../format";
import { gst } from "../gstApi";
import type { Block, GridRow, HsnSummary, ListEntry, Schedule } from "../gstApi";
import GstAmend from "./GstAmend";
import GstExcel from "./GstExcel";
import GstGrid, { rowKey } from "./GstGrid";
import type { AskMaster } from "./GstGrid";
import MasterForm from "./MasterForm";

export default function GstSchedule({ reg, form, on, ret, scheduleKey, month, onClose, onChanged, onImported, onFetch, onKept, onFiling }: {
  reg: number; form: string; on: string; ret: number; scheduleKey: string; month?: string; onClose: () => void; onChanged: () => void; onImported: (id: number) => void; onFetch: () => void;
  /** a record of what was deleted, to be shown */ onKept: (id: number) => void; /** where the upload and the portal's answer are */ onFiling?: () => void;
}) {
  const qc = useQueryClient();
  const key = ["gst-schedule", ret, scheduleKey, month ?? ""];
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
  const [gone, setGone] = useState<{ text: string; kept: number | null } | null>(null);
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
        setError(null); setWarnings(now.done?.warnings ?? []);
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
    return run(b.key, row ? rowKey(b, row) : "new", () => (there ? gst.change(ret, scheduleKey, b.key, there, values, month) : add(false)), there ? undefined : () => add(true));
  };
  const fromExcel = async (table: string, file: File) => {
    const take = async (anyway: boolean) => onImported((await gst.takeIn(reg, { kind: "GST_EXCEL", form, on, origin: "FILE", group: "", label: "", hint: "", accept: "", several: false, typed: false, parts: [] }, [{ file }], { table, anyway })).id);
    try { await take(false); } catch (e) {
      if (!(e instanceof ApiError) || e.code !== "fetch_first") throw e;
      setFirst({ text: e.message, no: () => setFirst(null), again: () => { setFirst(null); take(true).catch((x) => setProblem(errorText(x))); } });
    }
  };
  const remove = (b: Block, r: GridRow) => {
    const what = [r.values.doc_no, r.values.counterparty_name, r.values.description].filter(Boolean).join(", ") || "this row";
    if (confirm(`Delete ${what}${r.of > 1 ? `, tax rate ${Number(r.values.gst_rate)}%` : ""}?${r.on_portal || r.shade === "yellow" ? "\nThe portal has it. It stays here, marked 'Delete', until an upload has told the portal and the portal has deleted it." : "\nIt cannot be brought back. A record of it is kept."}`))
      run(b.key, rowKey(b, r), async () => { const now = await gst.remove(ret, scheduleKey, b.key, r, month); told(now, false); return now; });
  };
  const removeMany = (b: Block, rows: GridRow[]) => {
    const there = rows.filter((r) => r.on_portal).length, here = rows.length - there;
    const said = [here ? `${here} that ${here === 1 ? "is" : "are"} only here ${here === 1 ? "is" : "are"} deleted for good.` : "", there ? `${there} that the portal has ${there === 1 ? "is" : "are"} marked 'Delete' and ${there === 1 ? "stays" : "stay"} until the portal has deleted ${there === 1 ? "it" : "them"}.` : ""].filter(Boolean).join("\n");
    if (confirm(`Delete ${rows.length} rows?\n${said}\nA record of what is deleted is kept and opened.`))
      run(b.key, "", async () => { const now = await gst.removeMany(ret, scheduleKey, b.key, rows.map((r) => r.row_id!), month); told(now, true); return now; });
  };
  const close = async () => {
    (document.activeElement as HTMLElement | null)?.blur?.(); // saves the field that is still open
    await new Promise((done) => setTimeout(done, 0));
    if (!(await line.current)) { line.current = Promise.resolve(true); box.current?.focus(); return; }
    if (dirty.current && !confirm("The new row is not saved yet. Close without it?")) return;
    onClose();
  };
  const added = (e: { id: number; [f: string]: unknown }) => {
    const a = ask!;
    const of: ListEntry = a.kind === "items" ? { value: e.id, label: String(e.description), hsn: String(e.hsn_code), rate: String(Number(e.gst_rate)), unit: String(e.uqc ?? "") } : { value: String(e.gstin), label: String(e.name), state: String(e.state_code) };
    qc.setQueryData<Schedule>(key, (old) => old && { ...old, lists: { ...old.lists, [a.kind]: [...(old.lists[a.kind] ?? []), of].sort((x, y) => x.label.localeCompare(y.label)) } });
    qc.invalidateQueries({ queryKey: ["gst-master", s!.client, a.kind] });
    setAsk(null);
    a.done(of);
  };
  return (
    <div className="overlay" onMouseDown={close}>
      <div className="drawer full-drawer" ref={box} tabIndex={-1} role="dialog" aria-label={s?.label ?? "Schedule"} onMouseDown={(e) => e.stopPropagation()}
           onKeyDown={(e) => { if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); if (!e.repeat) close(); } else if (e.key === "F11") e.preventDefault(); }}>
        <div className="drawer-head">
          <h2 className="grow">{s?.label ?? "Schedule"} {s && <span className="muted small">Table {s.ref} · {s.month ? `${s.month}, in the return for ${s.period}` : s.period}</span>}</h2>
          <span className={`saving${busy ? " on" : ""}`} role="status">{busy ? "Saving…" : ""}</span>
          <button className="btn ghost" onClick={close} aria-label="Close">✕</button>
        </div>
        <div className="drawer-body stack" style={{ gap: 14 }}>
          {q.isLoading && <div className="muted">Loading…</div>}
          {q.error && !s && <div className="alert err">{errorText(q.error)}</div>}
          {s?.lock && <div className="alert info row"><span className="grow">{s.lock.reason}</span>{s.lock.code === "waiting" && onFiling && <button className="btn sm primary" onClick={onFiling}>{s.lock.by_hand ? "Enter the portal's answer" : "Check now"}</button>}</div>}
          {gone && <div className="alert warn row" role="status"><span className="grow">{gone.text}</span>{gone.kept && <button className="btn sm" onClick={() => onKept(gone.kept!)}>Open the record</button>}<button className="btn sm ghost" aria-label="Dismiss" onClick={() => setGone(null)}>✕</button></div>}
          {problem && <div className="alert err" role="alert">{problem}</div>}
          {s?.to_fetch && !s.lock && <div className="alert warn row"><span className="grow">What the portal holds for this period has not been fetched. It enters invoices with an IRN by itself.</span><button className="btn sm primary" onClick={onFetch}>Fetch what the portal holds</button></div>}
          {form === "GSTR9" && scheduleKey === "HSN" && s && <div className="row"><button className="btn sm" disabled={!!s.lock || busy} onClick={() => { if (!s.blocks.some((b) => b.rows.length) || confirm("Add up the HSN of the filed GSTR-1 of the year? The rows entered here by hand are replaced; a record of them is kept.")) run("", "", async () => { const n = await gst.hsnFromReturns(ret); setFilled(`${n.rows} row${n.rows === 1 ? "" : "s"} added up from the filed GSTR-1 of the year.`); return gst.schedule(ret, scheduleKey, month); }); }}>Fill from the returns of the year</button><span className="muted small grow">{filled || "Adds up the HSN of the filed GSTR-1 of the year. The portal's own summary is fetched by itself, with Import…"}</span></div>}
          {s?.blocks.map((b) => (
            <section key={b.key} data-grid={b.key}>
              {(b.title || s.blocks.length > 1 || b.excel || b.can_amend) && <div className="row grid-top"><h3 className="grid-title grow">{(b.title || s.blocks.length > 1) && <>{b.title} <span className="muted small">Table {b.ref}</span></>}</h3>
                {b.can_amend && <button className="btn sm" onClick={() => setAmend(b)}>Amend a filed one…</button>}
                {b.excel && <GstExcel reg={reg} form={form} on={on} table={b.key} what={b.title || s.label} locked={!!s.lock} onError={setProblem} onImport={(f) => fromExcel(b.key, f)} />}</div>}
              <GstGrid block={b} lists={s.lists} busy={busy} error={error?.grid === b.key ? error : null} onSave={(r, v) => save(b, r, v)} onRemove={(r) => remove(b, r)} onRemoveMany={(rows) => removeMany(b, rows)} onKeep={(r) => run(b.key, rowKey(b, r), () => gst.keep(ret, scheduleKey, b.key, r, month))}
                       onKnown={(no) => gst.known(ret, scheduleKey, b.key, no).catch(() => ({ found: false }))} onMaster={setAsk} onDirty={(d) => { dirty.current = d; }} />
              {b.amends && <div className="muted small amend-note">The last two columns say what is amended. A row with them filled in is an amendment: it restates the whole {b.table === "B2C" ? "state and period, every rate" : "document, every rate"}, as it should have been filed.</div>}
              {b.notes.map((n) => <div key={n} className="muted small">{n}</div>)}
            </section>
          ))}
          {warnings.map((w) => <div key={w} className="alert warn" role="status">{w}</div>)}
          {s?.summary && <Summary of={s.summary} hidden={s.hidden.map((h) => h.key)} />}
          {s && (s.notes.length > 0 || s.hidden.length > 0) && <ul className="statement-notes">{s.notes.map((n) => <li key={n}>{n}</li>)}{s.hidden.map((h) => <li key={h.key}>{h.label} {h.value_label}, so its column is hidden ({h.scope_label}).</li>)}</ul>}
        </div>
        <div className="drawer-foot">
          <div className="help-keys grow"><span><span className="kbd">Enter</span> save the row</span><span><span className="kbd">↑ ↓</span> other row</span><span><span className="kbd">Ctrl+Del</span> or right-click: delete</span><span><span className="kbd">F12</span> or <span className="kbd">Esc</span> close</span>
            {s?.blocks.some((b) => b.rows.some((r) => r.shade === "yellow")) && <span><i className="swatch sent" /> on the portal: what identifies it is locked</span>}</div>
          <button className="btn" onClick={close}>Close</button>
        </div>
      </div>
      {first && <div className="overlay" onMouseDown={(e) => e.stopPropagation()}>
        <div className="modal small-modal stack" style={{ gap: 12 }} role="alertdialog" aria-label="Fetch first" onKeyDown={(e) => { e.stopPropagation(); if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); first.no(); } }}>
          <h2>Fetch first</h2><div>{first.text}</div>
          <div className="row"><button className="btn" onClick={first.no}>Cancel</button><span className="grow" /><button className="btn" onClick={first.again}>Enter it all the same</button><button className="btn primary" autoFocus onClick={() => { first.no(); onFetch(); }}>Fetch what the portal holds</button></div>
        </div></div>}
      {amend && <div onMouseDown={(e) => e.stopPropagation()}><GstAmend ret={ret} table={amend.table ?? amend.key} title={amend.title || s?.label || ""} onClose={() => setAmend(null)}
                                                                     onDone={(said) => { setAmend(null); setWarnings(said); q.refetch(); onChanged(); }} /></div>}
      {ask && s && <div onMouseDown={(e) => e.stopPropagation()}><MasterForm client={s.client} kind={ask.kind} start={ask.kind === "items" ? { description: ask.typed } : { name: ask.typed }} onSaved={added} onCancel={() => setAsk(null)} /></div>}
    </div>
  );
}

/** What the invoices give by HSN code. Nothing is typed here: the goods come from the master. */
function Summary({ of, hidden }: { of: HsnSummary; hidden: string[] }) {
  const rest = Number(of.difference);
  if (!of.portal_text) return ( // the annual return: no invoices of its own
    <section className="stack hsn-summary">
      {rest !== 0 && <div className="alert warn">Rs {inr(of.difference, { abs: true })} of the turnover in table 5N is {rest > 0 ? "not in this summary yet" : "too much in this summary"}.</div>}
      <div className={of.short.length ? "alert warn" : "muted small"}>{of.short.length ? `HSN ${of.short.join(", ")}: shorter than ${of.digits} digits. ` : ""}{of.digits_why}</div>
    </section>
  );
  const igst = !hidden.includes("show_igst"), cess = !hidden.includes("show_cess");
  return (
    <section className="stack hsn-summary">
      <h3 className="grid-title">From the invoices <span className="muted small">made from the goods and services of the master; nothing to type</span></h3>
      <table className="statement">
        <thead><tr>{of.apart && <th>Supplies to</th>}<th>Description</th><th>HSN</th><th>Unit of measurement</th><th className="num">Total Quantity</th><th className="num">Taxable Value</th><th className="num">Rate of Tax</th>{igst && <th className="num">IGST</th>}<th className="num">Central Tax</th><th className="num">State Tax</th>{cess && <th className="num">Cess</th>}</tr></thead>
        <tbody>
          {of.lines.map((x) => (
            <tr key={`${x.supplied_to}${x.hsn_code}${x.uqc}${x.gst_rate}`}>{of.apart && <td>{x.supplied_to_label}</td>}<td>{x.description}</td><td>{x.hsn_code}</td><td>{x.uqc}</td><td className="num">{x.is_service ? "" : String(Number(x.quantity))}</td><td className="num">{inr(String(x.taxable_value))}</td><td className="num">{Number(x.gst_rate)}%</td>
              {igst && <td className="num">{inr(String(x.igst))}</td>}<td className="num">{inr(String(x.cgst))}</td><td className="num">{inr(String(x.sgst))}</td>{cess && <td className="num">{inr(String(x.cess))}</td>}</tr>
          ))}
          {!of.lines.length && <tr><td colSpan={11} className="muted">Nothing yet. Choose the goods or service in the invoices and it is added up here.</td></tr>}
        </tbody>
      </table>
      {rest !== 0 && <div className="alert warn">Rs {inr(of.difference, { abs: true })} of the taxable value of this return is {rest > 0 ? "not in the summary yet" : "too much in the summary"}.{of.without > 0 && ` ${of.without} line${of.without === 1 ? "" : "s"} of invoices ${of.without === 1 ? "has" : "have"} no goods or service from the master.`} {rest > 0 && "Choose them in the invoices, or add the rest by hand above."}</div>}
      <div className={of.short.length ? "alert err" : "muted small"}>{of.short.length ? `HSN ${of.short.join(", ")}: at least ${of.digits} digits are needed. ` : `At least ${of.digits} digits of the HSN code. `}{of.digits_why}</div>
      <div className="muted small">{of.portal_text}</div>
    </section>
  );
}
