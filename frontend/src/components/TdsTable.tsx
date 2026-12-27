// One of the three tables of a return: deductees, challans, deductions. The server says which columns there are and works out the tax.
import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "../api";
import { errorText, inr } from "../format";
import type { GridRow, Value, Values } from "../gstApi";
import { tds } from "../tdsApi";
import type { Header, TableName } from "../tdsApi";
import GstGrid, { rowKey } from "./GstGrid";
import type { Aim } from "./GstGrid";
import { rowErrors } from "./TdsBits";
import { BankPanel, PanPanel } from "./TdsCheckPanels";
import TdsPaste from "./TdsPaste";
import { ChallanPanel, PayeePanel } from "./TdsPanels";

const GUIDE: Record<TableName, string> = {
  payees: "One row for each person. Rows copied from Excel can be pasted into the table.",
  challans: "One row for each challan. Click a balance to see where the challan is used.",
  deductions: "One row for each payment. The tax fills by itself. Rows copied from Excel can be pasted into the table.",
};
interface Filter { text: string; challan: string; code: string; marked: boolean }
const NONE: Filter = { text: "", challan: "", code: "", marked: false };
const LOOSE = "none";

export default function TdsTable({ head, what, aim }: { head: Header; what: TableName; aim: Aim | null }) {
  const ret = head.id, qc = useQueryClient();
  const q = useQuery({ queryKey: ["tds-table", ret, what], queryFn: () => tds.table(ret, what), staleTime: 0 });
  const [error, setError] = useState<{ row: string; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [paste, setPaste] = useState<{ lines: string[][]; from: string } | null>(null);
  const [done, setDone] = useState<{ text: string; undo?: number[] } | null>(null);
  const [filter, setFilter] = useState<Filter>(NONE);
  const [open, setOpen] = useState<{ id: number; what: "payee" | "use" | "codes" } | null>(null);
  const [join, setJoin] = useState<{ id: number; same: number; name: string } | null>(null);
  const [checking, setChecking] = useState(false);
  const pans = useQuery({ queryKey: ["tds-return", ret, "check", ""], queryFn: () => tds.check(ret), staleTime: 0, enabled: checking && what === "payees" }).data;
  useEffect(() => { if (aim) setFilter(NONE); }, [aim]); // the row it points to must be there
  const again = useRef<Values>({}); // what the next new row begins with: one enters the payments of one challan together

  const put = (more: Partial<Filter>) => setFilter((f) => ({ ...f, ...more }));
  /** Waits for the table only: the totals and the list of what is to correct follow, while the next row is typed already. */
  const refresh = () => { qc.invalidateQueries({ queryKey: ["tds-return", ret] }); return qc.invalidateQueries({ queryKey: ["tds-table", ret] }); };
  const d = q.data;
  const rows = useMemo(() => {
    if (!d) return [];
    const t = filter.text.trim().toLowerCase();
    return d.block.rows.filter((r) => (!t || Object.values(r.values).some((v) => String(v ?? "").toLowerCase().includes(t))) && (!filter.challan || (filter.challan === LOOSE ? !r.facts?.challan : String(r.facts?.challan) === filter.challan))
      && (!filter.code || r.facts?.code === filter.code) && (!filter.marked || r.remarks?.some((x) => x.level !== "note")));
  }, [d, filter]);
  if (q.error) return <div className="alert err">{errorText(q.error)}</div>;
  if (!d) return <div className="muted">Loading…</div>;
  const block = { ...d.block, rows, start: { ...d.block.start, ...again.current } };
  const some = rows.length !== d.block.rows.length;

  const save = async (row: GridRow | null, values: Values): Promise<boolean> => {
    const key = row ? rowKey(block, row) : "new";
    setBusy(true); setError(null); setDone(null);
    try {
      if (what === "deductions") {
        const saved = await tds.addRows(ret, what, [row ? { id: row.row_id, ...values } : values]);
        if (saved.changed?.length) setDone({ text: `${saved.changed.length} other ${saved.changed.length === 1 ? "row" : "rows"} of the same payee changed with it: they share the limit of the year.` });
        if (!row) again.current = Object.fromEntries(["challan", "paid_on", "code"].filter((k) => values[k]).map((k) => [k, values[k]]));
      } else if (!row) await tds.addRows(ret, what, [values]);
      else if (what === "payees") await tds.changePayee(row.row_id!, values);
      else await tds.changeChallan(ret, row.row_id!, values);
      await refresh();
      return true;
    } catch (x) {
      const one = rowErrors(x).rows["0"], body = one ?? (x instanceof ApiError ? x.body : {});
      if (row && body.code === "same_pan") setJoin({ id: row.row_id!, same: Number(body.same), name: String(body.same_name) });
      setError({ row: key, text: one?.message ?? errorText(x) });
      return false;
    } finally { setBusy(false); }
  };
  const remove = async (gone: GridRow[]) => {
    const ids = gone.map((r) => r.row_id!);
    if (ids.length > 1 && !window.confirm(`Delete ${ids.length} rows?`)) return;
    setBusy(true); setError(null); setDone(null);
    try {
      if (what === "deductions") await tds.removeDeductions(ret, ids);
      else for (const id of ids) await (what === "payees" ? tds.removePayee(id) : tds.removeChallan(ret, id));
    } catch (x) { setError({ row: rowKey(block, gone[0]), text: errorText(x) }); }
    await refresh();
    setBusy(false);
  };
  const savePasted = async (list: Values[]) => {
    const saved = await tds.addRows(ret, what, list);
    await refresh();
    setPaste(null);
    setDone({ text: `${saved.saved.length} rows saved.${saved.new_payees?.length ? ` ${saved.new_payees.length} new ${head.words.deductee.toLowerCase()}${saved.new_payees.length === 1 ? "" : "s"}.` : ""}`, undo: what === "deductions" ? saved.saved : undefined });
  };
  const cell = (row: GridRow, name: string) => setOpen({ id: row.row_id!, what: name === "more" ? "payee" : name === "codes" ? "codes" : "use" });
  const held = what === "deductions" && filter.challan && filter.challan !== LOOSE ? d.lists.challans.find((c) => String(c.value) === filter.challan) : undefined;
  const sum = (k: string) => rows.reduce((n, r) => n + Number(r.values[k] ?? 0), 0).toFixed(2);
  const partial = what === "deductions" ? d.block.rows.filter((r) => r.values.reason === "A" && String(r.values.why).includes("over its limit") && r.editable.length) : [];

  return (
    <div className="stack tds-table" data-table={what}>
      <div className="row filters-line">
        <input className="input search" aria-label="Search in this table" placeholder="Search" value={filter.text} onChange={(e) => put({ text: e.target.value })} />
        {what === "deductions" && <>
          <select className="select" aria-label="Challan" value={filter.challan} onChange={(e) => put({ challan: e.target.value })}><option value="">Every challan</option><option value={LOOSE}>No challan yet{head.totals.no_challan ? ` (${head.totals.no_challan})` : ""}</option>{d.lists.challans.filter((c) => c.value).map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}</select>
          <select className="select" aria-label={head.words.code} value={filter.code} onChange={(e) => put({ code: e.target.value })}><option value="">Every {head.words.code.toLowerCase()}</option>{[...new Map(d.block.rows.map((r) => [r.facts?.code as string, r.values.code as string]))].map(([code, label]) => <option key={code} value={code}>{label}</option>)}</select>
        </>}
        <label className="row small nowrap"><input type="checkbox" checked={filter.marked} onChange={(e) => put({ marked: e.target.checked })} />Only rows with a warning</label>
        {some && <button className="btn sm" onClick={() => setFilter(NONE)}>Show all</button>}
        <span className="grow" />
        {what !== "deductions" && d.block.can_add && d.block.rows.length > 0 && <button className="btn sm" onClick={() => setChecking(true)}>{what === "payees" ? "Check PANs…" : "Check with the bank…"}</button>}
        {what === "deductions" && d.block.can_add && d.block.rows.length > 0 && <button className="btn sm" disabled={busy} title="After a rate, a limit or a certificate was changed. Rows with a typed rate or tax stay as they are" onClick={async () => { setBusy(true); setError(null); try { const x = await tds.again(ret); setDone({ text: x.changed.length ? `${x.changed.length} rows changed.` : "Nothing changed: every row is right already." }); await refresh(); } catch (e) { setDone({ text: errorText(e) }); } setBusy(false); }}>Work out the tax again</button>}
      </div>
      {done && <div className="alert info row" role="status"><span className="grow">{done.text}</span>{done.undo && <button className="btn sm" onClick={async () => { await tds.removeDeductions(ret, done.undo!); setDone({ text: "The pasted rows are gone again." }); await refresh(); }}>Undo</button>}<button className="btn sm ghost" aria-label="Close this note" onClick={() => setDone(null)}>✕</button></div>}
      {join && <div className="alert warn row"><span className="grow">{join.name} has this PAN already. Are the two one person? Then everything goes over to one record.</span><button className="btn sm primary" onClick={async () => { try { await tds.join(join.same, join.id); setDone({ text: "Joined." }); } catch (x) { setDone({ text: errorText(x) }); } setJoin(null); setError(null); await refresh(); }}>Join the two</button><button className="btn sm" onClick={() => setJoin(null)}>No</button></div>}
      {partial.map((r) => <div key={r.row_id} className="alert warn row"><span className="grow">{String(r.values.name)}: the certificate covers only a part of this payment. The return file wants one row for each rate.</span><button className="btn sm" onClick={async () => { await tds.split(ret, r.row_id!); await refresh(); }}>Split into two rows</button></div>)}
      <GstGrid block={block} lists={d.lists} busy={busy} part={some} local aim={aim} error={error} onSave={save} onRemove={(r) => remove([r])} onRemoveMany={remove} onKeep={() => undefined} onKnown={async () => ({ found: false })} onMaster={() => undefined} onDirty={() => undefined}
               onCell={cell} onPasteRows={d.block.can_add ? (lines, from) => setPaste({ lines, from }) : undefined}
               onTry={what === "deductions" ? async (v: Record<string, Value>) => (v.amount && v.paid_on && (v.deductee || v.name || v.pan) ? tds.tryOut(ret, v) : {}) : undefined} />
      <div className="sum-strip" role="status">
        {held ? <><span>Challan amount <b>{inr(held.deposited)}</b></span><span>Used <b>{inr(held.used)}</b></span><span className={String(held.balance).startsWith("-") ? "minus" : ""}>Balance <b>{inr(held.balance) || "0"}</b></span></>
          : what === "challans" ? <><span>Deposited <b>{inr(head.totals.deposited) || "0"}</b></span><span>Used <b>{inr(head.totals.used) || "0"}</b></span><span className={head.totals.balance.startsWith("-") ? "minus" : ""}>Balance <b>{inr(head.totals.balance) || "0"}</b></span></>
          : what === "deductions" ? <><span>Amount <b>{inr(sum("amount")) || "0"}</b></span><span>Tax <b>{inr(sum("tax")) || "0"}</b></span></> : null}
        <span>{d.block.title} <b>{some ? `${rows.length} of ${d.block.rows.length}` : rows.length}</b></span>
        <span className="grow" /><span className="muted small">{d.block.can_add ? GUIDE[what] : head.locked ? "This return is filed. It is changed by a correction return." : "Ready to file: take it back to draft to change something."}</span>
      </div>
      {paste && <TdsPaste lines={paste.lines} from={paste.from} columns={d.block.columns} what={d.block.title.toLowerCase()} onSave={savePasted} onClose={() => setPaste(null)} />}
      {checking && what === "payees" && pans && <PanPanel head={head} service={pans.service} summary={pans.pan_summary} onClose={() => setChecking(false)} onChanged={refresh} />}
      {checking && what === "challans" && <BankPanel head={head} onClose={() => setChecking(false)} onChanged={refresh} />}
      {open?.what === "payee" && <PayeePanel head={head} id={open.id} codes={d.lists.codes} onClose={() => setOpen(null)} onChanged={refresh} />}
      {open && open.what !== "payee" && <ChallanPanel head={head} id={open.id} codes={d.lists.codes ?? []} split={open.what === "codes"} can={d.block.can_add} onClose={() => setOpen(null)} onChanged={refresh} />}
    </div>
  );
}
