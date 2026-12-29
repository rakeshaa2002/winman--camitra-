// A table of the purchases of a whole year against GSTR-2A or GSTR-2B: the window of the monthly reconciliation, with the rate
// beside the value. Nothing is answered here. What stands in the columns of the credit was said in the month of the purchase;
// from a row one gets there.
import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { dmy, errorText, inr } from "../format";
import { gst } from "../gstApi";
import type { StagedBlock, YearWindow } from "../gstApi";
import { CellPick } from "./CellList";
import { Footer, Ignored, asLine } from "./GstPurchases";
import { HelpDot } from "./GstRows";
import { PartyList } from "./GstSchedule";
import { FilterBar, Help, NOTHING, matches, partiesOf } from "./GstToolbar";
import type { Around, Sought } from "./GstToolbar";
import GstWindow, { Tool, ToolMenu } from "./GstWindow";
import StagingGrid from "./StagingGrid";

const KEYS: [string, string][] = [["↑ ↓ ← →", "from cell to cell"], ["Ctrl+C", "copies what is marked, also into Excel"], ["Alt+Page Down", "the next table"], ["Esc or F12", "close"]];
const HOW = ["Nothing is typed here. 'ITC Availability', the credit and the remark come from the month of the purchase: choose the row, then 'Open' below the table.", "Which documents belong to the year goes by their own date."];
const s = (n: number) => (n === 1 ? "" : "s");

export default function GstYearly({ reg, which, on, part, around, onFetch, onMonth, onClose }: {
  reg: number; which: string; on: string; /** B2B, B2B RC or the notes */ part: string; around?: Around; onFetch: () => void; /** the same table in the month of a purchase */ onMonth: (on: string, table: string) => void; onClose: () => void;
}) {
  const qc = useQueryClient();
  const [view, setView] = useState(""), key = ["gst-yearly", reg, which, on, part, view];
  const q = useQuery({ queryKey: key, queryFn: () => gst.yearWindow(reg, which, on, part, view), staleTime: 0, gcTime: 0, refetchOnWindowFocus: false, placeholderData: (old) => (old?.part === part && old.key === which ? old : undefined) });
  const d = q.data;
  const [seek, setSeek] = useState<Sought>(NOTHING), [seeking, setSeeking] = useState(false), [help, setHelp] = useState(false), [parties, setParties] = useState(false);
  const [at, setAt] = useState<string | null>(null), [error, setError] = useState(""), [busy, setBusy] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const focus = () => setTimeout(() => (box.current?.querySelector<HTMLElement>(".staging") ?? box.current)?.focus({ preventScroll: true }), 40);
  useEffect(() => { if (d) focus(); }, [!d, d?.view]); // eslint-disable-line react-hooks/exhaustive-deps
  const some = seek.text.trim() !== "" || seek.party !== "";
  const seen = useMemo(() => {
    const all = d?.rows ?? [];
    if (!some) return all;
    const hit = new Set(all.filter((x) => (!seek.party || [x.cells.supplier_gstin, x.cells.supplier_name].includes(seek.party)) && matches([...Object.values(x.cells), dmy(x.cells.doc_date)], seek.text)).map((x) => x.id));
    return all.filter((x) => hit.has(x.id) || (x.partner !== null && hit.has(x.partner)));
  }, [d, some, seek]);
  const block = useMemo<StagedBlock | null>(() => (d ? { key: d.view, title: d.title, editable: false, formulas: false, sides: true, bare: true, side_label: "", fixed: d.fixed, columns: d.columns, rows: seen.map(asLine).map((r) => ({ ...r, asked: [] })), total: some ? {} : d.total } : null), [d, seen, some]);
  const doing = async (call: () => Promise<unknown>) => { setBusy(true); setError(""); try { await call(); return true; } catch (e) { setError(errorText(e)); return false; } finally { setBusy(false); } };

  if (!d) return <GstWindow ref={box} name={`${which}-${part}`} title="Annual Reconciliation" help={null} helpOpen={false} onHelp={() => undefined} notes={[]} onOk={onClose}><div className={q.error ? "alert err" : "muted"}>{q.error ? errorText(q.error) : "Loading…"}</div></GstWindow>;

  const notes = part === "NOTES", steps = [...d.steps, ...d.views], inOthers = d.others.find((x) => x.key === d.view);
  const order = [...steps.map((x) => x.key), "all"], after = order[(Math.max(order.indexOf(inOthers ? "all" : d.view), -1) + 1) % order.length];
  const row = d.rows.find((x) => x.key === at), mate = row && d.rows.find((x) => x.id === row.partner), decides = row?.open ? row : mate ?? row, month = row?.month ?? mate?.month;
  const everyone = partiesOf(d.rows, (x) => ({ gstin: x.cells.supplier_gstin, name: x.cells.supplier_name, doc: x.id }));
  const said = (name: string) => d.columns.find((c) => c.name === name)?.label ?? name;
  return (
    <GstWindow ref={box} name={`${which}-${part}`} title={d.title} sub={`${d.name} Annual Reconciliation, FY ${d.fy}`} busy={busy} helpOpen={help} onHelp={() => setHelp(!help)} around={around} notes={[d.said]} onOk={onClose}
               help={<Help keys={KEYS} columns={d.columns} notes={[...HOW, ...(d.summary?.defaults ?? [])]} />}
               tools={<>
                 <ToolMenu icon="excel" label="Excel" entries={[{ label: "Export data only", go: () => doing(() => gst.yearExcel(reg, which, on, part, d.view)), off: d.rows.length ? undefined : "No rows here", said: "The rows of this view" }]} />
                 <Tool icon="filter" label="Filter" pressed={seeking} onClick={() => { setSeeking(!seeking); if (seeking) setSeek(NOTHING); }} />
                 <Tool icon="party" label="Party list" title="Suppliers in this table" onClick={() => setParties(true)} />
               </>}
               over={parties && <PartyList who="Suppliers" of={everyone} onClose={() => { setParties(false); focus(); }} onPick={(p) => { setParties(false); setSeeking(true); setSeek({ text: "", party: p }); }} />}>
      {error && <div className="alert err" role="alert">{error}</div>}
      {d.missing.length > 0 && <div className="alert info row" data-to-fetch><span className="grow">{d.missing.slice(0, 3).join(" ")}{d.missing.length > 3 && ` And ${d.missing.length - 3} more.`} What is missing shows as a difference.</span><button className="btn sm primary" onClick={onFetch}>Download {d.name}</button></div>}
      {!notes && <>
        <div className="round-line" role="radiogroup" aria-label="Which rows are shown">
          {steps.map((x) => <button key={x.key} type="button" role="radio" name={x.key} aria-checked={x.key === d.view} title={`${x.count} row${s(x.count)}`} className={x.key === d.view ? "on" : ""} onMouseDown={(e) => e.preventDefault()} onClick={() => setView(x.key)}><i aria-hidden />{x.label}<span className="count">{x.count}</span></button>)}
          <span className="others"><button type="button" role="radio" name="others" aria-checked={!!inOthers} className={inOthers ? "on" : ""} onMouseDown={(e) => e.preventDefault()} onClick={() => setView("all")}><i aria-hidden />Others</button>
            <span className="pick-box in-cell"><CellPick name="others-list" label="Others" options={d.others.map((x) => ({ value: x.key, label: x.label }))} value={inOthers?.key ?? ""} onPick={setView} /></span>
            <HelpDot about="the views" text="The first four go through the rows by how they match. ITC Available and ITC not Available show what was answered in the months. Others: one side alone, the revised purchase register, what is pending, or all rows." /></span>
          <button type="button" className="btn sm next-view" name="next" onMouseDown={(e) => e.preventDefault()} onClick={() => setView(after)}>Next</button>
        </div>
        <Ignored d={{ tolerance: d.tolerance, lock: null }} yearly busy={busy} onPut={(scope, value) => doing(async () => { qc.setQueryData(key, await gst.yearTolerance(reg, which, on, part, view, scope, value)); })} />
      </>}
      {d.says && <div className="view-says row" data-says><span>{d.says}</span></div>}
      {(seeking || some) && <FilterBar sought={seek} onSeek={setSeek} parties={everyone} who="Suppliers" shown={seen.length} all={d.rows.length} />}
      {block && <div className={q.isPlaceholderData ? "stale" : ""} data-grid={`${which}-${part}`}>
        <StagingGrid key={view} block={block} tab={d.view} across onChange={async () => false} onActive={(r) => setAt(r?.key ?? null)} onInsert={() => {}} onDone={() => box.current?.querySelector<HTMLElement>(".win-ok")?.focus()} foot={d.summary && <Footer d={d} />} />
        {!block.rows.length && <div className="muted small">{d.none ? `No document of ${d.name} is here for this year.` : "No rows here."}</div>}
        {d.more > 0 && <div className="muted small">{d.more} more rows are in the Excel file.</div>}</div>}
      <div className="line-details" role="status">
        {row?.reason && <div className="alert warn"><b>{row.reason === "TAX" ? "Tax mismatch" : "Invoice details mismatch"}:</b> {row.differs.map(said).join(", ")}.</div>}
        {decides?.notes.map((n) => <div key={n} className="alert info">{n}</div>)}
        {month && <div className="row"><button className="btn sm" name="month" onClick={() => onMonth(month.on, notes ? "P_NOTES" : part === "RC" ? "P_RC" : "P_B2B")}>Open {month.label}</button><span className="muted small">There the purchase is corrected and its credit answered.</span></div>}
      </div>
      {d.summary && <Below d={d} />}
    </GstWindow>
  );
}

/** What was taken in the months, and what nobody took yet. */
function Below({ d }: { d: YearWindow }) {
  const n = d.summary!;
  return n.parts.length ? <div className="recon-into"><table className="itc-foot"><tbody>{n.parts.map((x) => <tr key={x.key} data-line={`part-${x.key}`}><th scope="row">{x.label}</th>{n.columns.map((c) => <td key={c.name} className="num">{inr(x.values[c.name], { paise: true }) || "0.00"}</td>)}</tr>)}</tbody></table></div> : null;
}
