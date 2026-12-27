// The salary of the year, one row for each employee. The tax comes from the income tax engine of the server; behind a figure stand
// the same windows as in a return.
import { useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { errorText, inr } from "../format";
import type { GridRow, Values } from "../gstApi";
import { tds } from "../tdsApi";
import type { Header } from "../tdsApi";
import GstGrid, { rowKey } from "./GstGrid";
import type { Aim } from "./GstGrid";
import ScheduleDrawer from "./ScheduleDrawer";
import type { ScheduleTarget } from "./ScheduleDrawer";
import { rowErrors } from "./TdsBits";
import TdsPaste from "./TdsPaste";

const ON_PAGE = ["left", "more"];

export default function TdsSalary({ head, aim }: { head: Header; aim: Aim | null }) {
  const ret = head.id, qc = useQueryClient(), nav = useNavigate();
  const q = useQuery({ queryKey: ["tds-table", ret, "salary"], queryFn: () => tds.salaries(ret), staleTime: 0 });
  const [error, setError] = useState<{ row: string; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [text, setText] = useState("");
  const [marked, setMarked] = useState(false);
  useEffect(() => { if (aim) { setText(""); setMarked(false); } }, [aim]);
  const [paste, setPaste] = useState<{ lines: string[][]; from: string } | null>(null);
  const [done, setDone] = useState("");
  const [drawer, setDrawer] = useState<{ comp: number; target: ScheduleTarget } | null>(null);
  /** Waits for the table only: the totals and the list of what is to correct follow, while the next row is typed already. */
  const refresh = () => { qc.invalidateQueries({ queryKey: ["tds-return", ret] }); return qc.invalidateQueries({ queryKey: ["tds-table", ret] }); };
  const d = q.data;
  const rows = useMemo(() => {
    const t = text.trim().toLowerCase();
    return (d?.block.rows ?? []).filter((r) => (!t || ["name", "employee_id", "designation"].some((k) => String(r.values[k] ?? "").toLowerCase().includes(t))) && (!marked || !!r.remarks?.length));
  }, [d, text, marked]);
  if (q.error) return <div className="alert err">{errorText(q.error)}</div>;
  if (!d) return <div className="muted">Loading…</div>;
  if (d.not_loaded) return <div className="alert warn" role="status" data-not-loaded>{d.not_loaded}</div>;
  const block = { ...d.block, rows }, can = d.block.can_add, some = rows.length !== d.block.rows.length;

  const save = async (row: GridRow | null, values: Values): Promise<boolean> => {
    setBusy(true); setError(null); setDone("");
    try {
      if (row) await tds.changeSalary(ret, row.row_id!, values); else await tds.addSalaries(ret, [values]);
      await refresh();
      return true;
    } catch (x) {
      setError({ row: row ? rowKey(block, row) : "new", text: rowErrors(x).rows["0"]?.message ?? errorText(x) });
      return false;
    } finally { setBusy(false); }
  };
  const remove = async (gone: GridRow[]) => {
    const who = gone.length === 1 ? `of ${gone[0].values.name}` : `of ${gone.length} employees`;
    if (!window.confirm(`Take the salary ${who} for ${head.fy} out? Everything entered for it goes. The employee and the deductions stay.`)) return;
    setBusy(true); setError(null);
    try { for (const r of gone) await tds.removeSalary(ret, r.row_id!); } catch (x) { setError({ row: rowKey(block, gone[0]), text: errorText(x) }); }
    await refresh();
    setBusy(false);
  };
  const cell = async (row: GridRow, name: string) => {
    const c = d.block.columns.find((x) => x.name === name), who = row.row_id!, there = !!row.facts?.salary;
    setError(null);
    if (!there && !can) { setError({ row: rowKey(block, row), text: "No salary is entered for this employee." }); return; }
    try {
      const s = there ? await tds.salary(ret, who) : await tds.openSalary(ret, who);
      const window_ = c?.opens ? s.windows[c.opens] : null;
      if (window_ && !ON_PAGE.includes(name)) setDrawer({ comp: s.computation, target: { row_id: window_, title: `${s.name}: ${c!.label}` } });
      else nav(`/tds/returns/${ret}/salary/${who}${c?.opens && !(c.opens in s.windows) ? `?go=${encodeURIComponent(JSON.stringify({ place: { node_key: c.opens } }))}` : ""}`);
    } catch (x) { setError({ row: rowKey(block, row), text: errorText(x) }); }
  };
  const sum = (k: string) => inr(rows.reduce((n, r) => n + Number(r.values[k] ?? 0), 0).toFixed(0)) || "0";

  return (
    <div className="stack tds-table salary-table" data-table="salary">
      <div className="row filters-line">
        <input className="input search" aria-label="Search in this table" placeholder="Search" value={text} onChange={(e) => setText(e.target.value)} />
        <label className="row small nowrap"><input type="checkbox" checked={marked} onChange={(e) => setMarked(e.target.checked)} />Only rows with a warning</label>
        {some && <button className="btn sm" onClick={() => { setText(""); setMarked(false); }}>Show all</button>}
        <span className="grow" />
        {can && d.block.rows.some((r) => r.facts?.salary) && <button className="btn sm" disabled={busy} title="After a rate or a limit of the income tax was changed" onClick={async () => { setBusy(true); setError(null); try { const { worked } = await tds.salariesAgain(ret); await refresh(); setDone(`${worked} ${worked === 1 ? "salary" : "salaries"} worked out again.`); } catch (x) { setDone(errorText(x)); } setBusy(false); }}>Work out again</button>}
      </div>
      {d.note && <div className="alert info">{d.note}</div>}
      {done && <div className="alert info" role="status">{done}</div>}
      <GstGrid aim={aim} block={block} lists={d.lists} busy={busy} part={some} local error={error} onSave={save} onRemove={(r) => remove([r])} onRemoveMany={remove} onKeep={() => undefined} onKnown={async () => ({ found: false })} onMaster={() => undefined} onDirty={() => undefined}
               onCell={cell} onPasteRows={can ? (lines, from) => setPaste({ lines, from }) : undefined} />
      <div className="sum-strip" role="status">
        <span>Net tax <b>{sum("net_tax")}</b></span><span>TDS here <b>{sum("here")}</b></span><span>Still to deduct <b>{sum("left")}</b></span><span>Employees <b>{some ? `${rows.length} of ${d.block.rows.length}` : rows.length}</b></span>
        <span className="grow" /><span className="muted small">{can ? "Type a total, or click … beside it for the details. Rows copied from Excel can be pasted." : head.locked ? "This return is filed. It is changed by a correction return." : "Ready to file: take it back to draft to change something."}</span>
      </div>
      {paste && <TdsPaste lines={paste.lines} from={paste.from} columns={d.block.columns} what="employees" onClose={() => setPaste(null)}
                          onSave={async (list) => { const saved = await tds.addSalaries(ret, list); await refresh(); setPaste(null); setDone(`${saved.saved.length} rows saved.`); }} />}
      {drawer && <ScheduleDrawer compId={drawer.comp} target={drawer.target} onSheet={() => { refresh(); }} onClose={() => { setDrawer(null); refresh(); }} />}
    </div>
  );
}
