// The check before filing: tax deducted against tax due, challans against their deductions, PANs, and interest with the late fee.
// It works itself out again with every change. Everything is worked out by the server.
import { useState } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { dmy, dmyTime, errorText, inr } from "../format";
import { tds, told } from "../tdsApi";
import type { CheckReport, Header, Result, Screen } from "../tdsApi";
import { BankPanel, Differs, MovePanel, PanPanel, ReportPanel, Summary } from "./TdsCheckPanels";
import { PayeePanel } from "./TdsPanels";

type Go = (screen: Screen, row: number | null, field: string) => void;
type Panel = { what: "pans" | "bank" } | { what: "report"; kind: string } | { what: "payee"; id: number } | { what: "move"; row: number; name: string };
const RESULT: Record<Result, [string, string]> = { short: ["Short", "err"], excess: ["Excess", "warn"], right: ["Right", "ok"], by_hand: ["By hand", ""] };
const amount = (v: string | null) => (v === null ? "" : inr(v) || "0"), rate = (v: string | null) => (v === null ? "" : `${Number(v)}%`);
const minus = (v: string) => (v.startsWith("-") ? v.slice(1) : v);
const FIRST = 200;

/** A long table begins with its first rows. */
function Lines<T>({ rows, head, line, none }: { rows: T[]; head: React.ReactNode; line: (x: T) => React.ReactNode; none: string }) {
  const [all, setAll] = useState(false);
  return <div className="grid-scroll"><table className="list tight check-table"><thead>{head}</thead><tbody>{(all ? rows : rows.slice(0, FIRST)).map(line)}{!rows.length && <tr><td colSpan={16} className="muted">{none}</td></tr>}</tbody></table>
    {!all && rows.length > FIRST && <button className="btn sm" onClick={() => setAll(true)}>Show all {rows.length} rows</button>}</div>;
}

export default function TdsCheck({ head, part, onPart, onGo }: { head: Header; part: string; onPart: (part: string) => void; onGo: Go }) {
  const ret = head.id, qc = useQueryClient();
  const [on, setOn] = useState("");
  const q = useQuery({ queryKey: ["tds-return", ret, "check", on], queryFn: () => tds.check(ret, on || undefined), staleTime: 0, placeholderData: keepPreviousData });
  const [panel, setPanel] = useState<Panel | null>(null);
  const [error, setError] = useState(""), [note, setNote] = useState(""), [busy, setBusy] = useState(false), [every, setEvery] = useState(false);
  const refresh = () => Promise.all([qc.invalidateQueries({ queryKey: ["tds-table", ret] }), qc.invalidateQueries({ queryKey: ["tds-return", ret] })]);
  const d = q.data;
  if (q.error) return <div className="alert err">{errorText(q.error)}</div>;
  if (!d) return <div className="muted">Working it out…</div>;
  const can = head.can.PREPARE && !head.locked && head.status !== "READY", salary = head.purpose === "SALARY";
  const run = async (work: () => Promise<unknown>, said = "") => { setBusy(true); setError(""); setNote(""); try { await work(); await refresh(); setNote(said); } catch (x) { setError(errorText(x)); } finally { setBusy(false); } };
  const wrong = (salary ? d.employees : d.deductions).filter((x) => x.result === "short" || x.result === "excess").length;
  const parts = [{ key: "deductions", label: salary ? "Tax of the year" : "Short or excess tax", n: wrong }, { key: "challans", label: "Challans", n: d.challans.filter((c) => c.result === "short" || c.check_state !== "MATCHED").length },
    { key: "pans", label: "PANs", n: d.pans.length }, { key: "interest", label: "Interest and late fee", n: d.interest.lines.filter((x) => Number(x.left) > 0).length + (Number(d.late_fee.left) > 0 ? 1 : 0) }];
  const now = parts.some((p) => p.key === part) ? part : "deductions";
  return (
    <div className="stack tds-check">
      <div className="row wrap">
        <div className="tabs sub" role="tablist" aria-label="Parts of the check">{parts.map((p) => <button key={p.key} role="tab" aria-selected={p.key === now} className={`tab${p.key === now ? " on" : ""}`} onClick={() => { setNote(""); setError(""); setEvery(false); onPart(p.key); }}>{p.label}{p.n > 0 && <span className="count">{p.n}</span>}</button>)}</div>
        <span className="grow" />
        <button className="btn sm" onClick={() => setPanel({ what: "report", kind: now === "interest" ? "interest" : "check" })}>{now === "interest" ? "Interest report" : "Report"}</button>
      </div>
      {error && <div className="alert err" role="alert">{error}</div>}
      {note && <div className="alert ok" role="status">{note}</div>}
      {now === "deductions" && (salary ? <Employees d={d} every={every} onEvery={setEvery} onGo={onGo} /> : <Deductions d={d} head={head} can={can && !busy} every={every} onEvery={setEvery} onGo={onGo} onMove={(row, name) => setPanel({ what: "move", row, name })} onPayee={(id) => setPanel({ what: "payee", id })}
        onCorrect={(id, name, due) => window.confirm(`${name}: the tax becomes ${amount(due)}. Do this only if ${amount(due)} was really ${told(head, "deducted")} and it was typed wrongly here. If less was ${told(head, "deducted")}, the difference has to be paid instead.`) && run(() => tds.correctTax(ret, [id]), "Corrected.")} />)}
      {now === "challans" && <>
        {can && <div className="row"><button className="btn sm" onClick={() => setPanel({ what: "bank" })}>Check with the bank…</button><span className="muted small">With the receipts or a list of payments from the portal. After a challan is changed it counts as not checked.</span></div>}
        <Lines rows={d.challans} none="No challan in this return." head={<tr><th className="num">No.</th><th>Date</th><th>Serial no.</th><th>BSR code</th><th>{head.words.code}</th><th className="num">Deposited</th><th className="num">{told(head, "Deductions")}</th><th className="num">Short</th><th className="num">Not used</th><th>Check with the bank</th><th /></tr>}
               line={(c) => <tr key={c.id} data-challan={c.no} className={c.result === "short" || c.check_state === "PARTLY" || c.check_state === "NOT_FOUND" ? "differs" : ""}>
                 <td className="num">{c.no}</td><td className="nowrap">{dmy(c.date)}</td><td>{c.serial_no}</td><td>{c.bsr}</td><td>{c.code}</td><td className="num">{amount(c.deposited)}</td><td className="num">{amount(c.used)}</td>
                 <td className="num minus">{c.result === "short" ? amount(c.short) : ""}</td><td className="num">{c.result === "excess" ? amount(minus(c.short)) : ""}</td>
                 <td>{c.check_label}{c.checked_at && <span className="muted small"> {dmy(c.checked_at)}</span>}<Differs of={c.differs} /></td>
                 <td className="acts">{can && Object.keys(c.differs).length > 0 && <button className="btn sm" disabled={busy} onClick={() => run(() => tds.markChallan(ret, c.id, { take: true }), "The challan now has what the bank has.")}>Use the bank's value{Object.keys(c.differs).length > 1 ? "s" : ""}</button>}
                   {can && <select className="select sm" aria-label={`Challan ${c.no}: mark by hand`} value="" disabled={busy} onChange={(e) => run(() => tds.markChallan(ret, c.id, { state: e.target.value }))}><option value="" disabled>Mark by hand…</option><option value="MATCHED">I looked: it matches</option><option value="NOT_FOUND">I looked: the bank has none</option>{c.check_state !== "UNCHECKED" && <option value="UNCHECKED">Not checked</option>}</select>}
                   <button className="btn sm" onClick={() => onGo("challans", c.id, "tax")}>Open</button></td></tr>} /></>}
      {now === "pans" && <>
        <div className="row wrap"><Summary of={d.pan_summary} /><span className="grow" />{can && <button className="btn sm" onClick={() => setPanel({ what: "pans" })}>Check PANs…</button>}</div>
        <Lines rows={d.pans} none={d.pan_summary.all ? "Every PAN is valid and belongs to the person named." : "Nobody is in this return yet."} head={<tr><th>Name</th><th>PAN</th><th>Result</th><th>Name in the records</th><th>Checked</th><th className="num">Rows</th><th>What it means</th><th /></tr>}
               line={(p) => <tr key={p.id} data-pan={p.name}><td>{p.name}</td><td className="nowrap">{p.pan}</td><td><span className={`badge ${p.state === "UNCHECKED" ? "" : p.state === "NAME_DIFFERS" ? "warn" : "err"}`}>{p.said}</span></td><td>{p.check_name}</td><td className="small">{p.checked_at ? `${dmy(p.checked_at)}, ${p.source}` : ""}</td><td className="num">{p.rows || ""}</td><td className="small">{p.note}</td>
                 <td className="acts"><button className="btn sm" onClick={() => setPanel({ what: "payee", id: p.id })}>Open</button></td></tr>} /></>}
      {now === "interest" && <Interest d={d} head={head} on={on} onDay={setOn} every={every} onEvery={setEvery} onGo={onGo} />}
      {d.files.length > 0 && <details className="card"><summary>Saved reports ({d.files.length})</summary><table className="list tight"><tbody>{d.files.map((f) => <tr key={f.id}><td>{f.name}</td><td>Version {f.version}</td><td className="muted small">{dmyTime(f.at)}, {f.by}</td><td className="acts"><button className="btn sm" onClick={() => tds.file(f.id).catch((x) => setError(errorText(x)))}>Download</button></td></tr>)}</tbody></table></details>}
      {panel?.what === "pans" && <PanPanel head={head} service={d.service} summary={d.pan_summary} onClose={() => setPanel(null)} onChanged={refresh} />}
      {panel?.what === "bank" && <BankPanel head={head} onClose={() => setPanel(null)} onChanged={refresh} />}
      {panel?.what === "report" && <ReportPanel head={head} kind={panel.kind} onClose={() => setPanel(null)} onChanged={refresh} />}
      {panel?.what === "payee" && <PayeePanel head={head} id={panel.id} onClose={() => setPanel(null)} onChanged={refresh} />}
      {panel?.what === "move" && <MovePanel head={head} row={panel.row} name={panel.name} onClose={() => setPanel(null)} onChanged={refresh} />}
    </div>
  );
}

const Every = ({ on, set, children }: { on: boolean; set: (v: boolean) => void; children: React.ReactNode }) => <label className="row small nowrap"><input type="checkbox" checked={on} onChange={(e) => set(e.target.checked)} />{children}</label>;
const Said = ({ r }: { r: Result }) => <span className={`badge ${RESULT[r][1]}`}>{RESULT[r][0]}</span>;

function Deductions({ d, head, can, every, onEvery, onGo, onMove, onPayee, onCorrect }: { d: CheckReport; head: Header; can: boolean; every: boolean; onEvery: (v: boolean) => void; onGo: Go; onMove: (row: number, name: string) => void; onPayee: (id: number) => void; onCorrect: (id: number, name: string, due: string) => void }) {
  const rows = every ? d.deductions : d.deductions.filter((x) => x.result !== "right");
  return <>
    <div className="row wrap"><span>Short <b className={Number(d.sums.short) ? "minus" : ""}>{amount(d.sums.short)}</b></span><span>Excess <b>{amount(d.sums.excess)}</b></span>{d.sums.by_hand > 0 && <span>Rate by hand <b>{d.sums.by_hand}</b></span>}<span className="grow" /><Every on={every} set={onEvery}>Also the {d.deductions.filter((x) => x.result === "right").length} that are right</Every></div>
    <Lines rows={rows} none={told(head, d.deductions.length ? "Every deduction has the tax that is due." : "No deduction in this return.")} head={<tr><th>{head.words.deductee}</th><th>PAN</th><th>{head.words.code}</th><th className="num">Amount</th><th className="num">Rate used</th><th className="num">{told(head, "Deducted")}</th><th className="num">Rate due</th><th className="num">Tax due</th><th className="num">Short</th><th className="num">Excess</th><th>Result</th><th>Why</th><th /></tr>}
           line={(x) => <tr key={x.id} data-line={x.name} className={x.result === "short" ? "differs" : ""}><td><button className="link-btn" onClick={() => onPayee(x.deductee)}>{x.name}</button></td><td className="nowrap">{x.pan}</td><td>{x.code}</td><td className="num">{amount(x.amount)}</td><td className="num">{rate(x.rate_used)}</td><td className="num">{amount(x.tax)}</td><td className="num">{rate(x.rate_due)}</td><td className="num">{amount(x.tax_due)}</td>
             <td className="num minus">{x.result === "short" ? amount(x.short) : ""}</td><td className="num">{x.result === "excess" ? amount(minus(x.short)) : ""}</td><td><Said r={x.result} /></td><td className="small why">{[x.why, x.note].filter(Boolean).join(". ")}</td>
             <td className="acts">{can && (x.result === "short" || x.result === "excess") && <button className="btn sm" onClick={() => onCorrect(x.id, x.name, x.tax_due!)}>Correct the tax</button>}{can && <button className="btn sm" onClick={() => onMove(x.id, x.name)}>Another challan…</button>}<button className="btn sm" onClick={() => onGo("deductions", x.id, "tax")}>Open</button></td></tr>} />
  </>;
}

function Employees({ d, every, onEvery, onGo }: { d: CheckReport; every: boolean; onEvery: (v: boolean) => void; onGo: Go }) {
  if (d.note) return <div className="alert info">{d.note}</div>;
  const rows = every ? d.employees : d.employees.filter((x) => x.result !== "right");
  return <>
    <div className="row wrap"><span>Short <b className={Number(d.sums.short) ? "minus" : ""}>{amount(d.sums.short)}</b></span><span>Excess <b>{amount(d.sums.excess)}</b></span><span className="grow" /><Every on={every} set={onEvery}>Also the {d.employees.filter((x) => x.result === "right").length} that are right</Every></div>
    <Lines rows={rows} none={d.employees.length ? "For every employee the tax of the year is deducted." : "No salary is entered."} head={<tr><th>Employee</th><th>PAN</th><th className="num">Total income</th><th className="num">Tax of the year</th><th className="num">Deducted here</th><th className="num">Other TDS</th><th className="num">Short</th><th className="num">Excess</th><th>Result</th><th /></tr>}
           line={(x) => <tr key={x.id} data-line={x.name} className={x.result === "short" || !x.salary ? "differs" : ""}><td>{x.name}</td><td className="nowrap">{x.pan}</td><td className="num">{amount(x.income)}</td><td className="num">{amount(x.tax_due)}</td><td className="num">{amount(x.tax)}</td><td className="num">{amount(x.elsewhere)}</td><td className="num minus">{x.result === "short" ? amount(x.short) : ""}</td><td className="num">{x.result === "excess" ? amount(minus(x.short)) : ""}</td>
             <td>{x.salary ? <Said r={x.result} /> : <span className="small">{x.note}</span>}</td><td className="acts"><button className="btn sm" onClick={() => onGo("salary", x.id, "left")}>Open</button></td></tr>} />
  </>;
}

function Interest({ d, head, on, onDay, every, onEvery, onGo }: { d: CheckReport; head: Header; on: string; onDay: (v: string) => void; every: boolean; onEvery: (v: boolean) => void; onGo: Go }) {
  const t = d.interest.total, f = d.late_fee, rows = every ? d.interest.lines : d.interest.lines.filter((x) => Number(x.asked) > 0 || Number(x.actual.total) > 0), ours = d.interest.by === "department";
  return <>
    {d.interest.note && <div className="alert warn">{d.interest.note}</div>}
    <div className="grid-2 fee-cards">
      <section className="card stack"><h3>Interest, section {head.words.late_interest}</h3>
        <table className="list tight"><tbody><tr className={ours ? "" : "strong"}><td>Counted from date to date</td><td className="num" data-sum="actual">{amount(t.actual.total)}</td></tr><tr className={ours ? "strong" : ""}><td>Counted by calendar months, as the department does</td><td className="num" data-sum="department">{amount(t.department.total)}</td></tr>
          <tr><td>Paid with the challans for this quarter</td><td className="num">{amount(t.paid)}</td></tr><tr className="strong"><td>Still to pay</td><td className={`num${Number(t.left) ? " minus" : ""}`} data-sum="left">{amount(t.left)}</td></tr></tbody></table>
        <p className="muted small">{ours ? "What is to pay goes by the department's count: it is the higher one, so no demand follows." : "What is to pay goes by the count from date to date, as your firm has set it."} 1 day of a month counts as the whole month. As on {dmy(d.interest.as_on)}.{Number(t.left) > 0 && " Pay it with a challan and enter it there under Interest for this quarter."}</p></section>
      <section className="card stack"><h3>Late fee, section {head.words.late_fee}</h3>
        <div className="row wrap"><label className="field"><span>{f.filed ? "Filed on" : "If it is filed on"}</span><input className="input" type="date" name="on" disabled={f.filed} value={on || f.on} onChange={(e) => onDay(e.target.value)} /></label><div className="field-shown"><span>Last day</span><b>{f.due ? dmy(f.due) : "-"}</b></div></div>
        <table className="list tight"><tbody><tr><td>{f.days} day{f.days === 1 ? "" : "s"} late{f.days ? `, ${amount(f.per_day)} a day` : ""}</td><td className="num">{amount(f.by_days)}</td></tr><tr><td>Tax in the statement: the fee is never more</td><td className="num">{amount(f.tax)}</td></tr><tr className="strong"><td>Fee</td><td className="num" data-sum="fee">{amount(f.fee)}</td></tr><tr><td>Paid with the challans for this quarter</td><td className="num">{amount(f.paid)}</td></tr><tr className="strong"><td>Still to pay</td><td className={`num${Number(f.left) ? " minus" : ""}`} data-sum="fee-left">{amount(f.left)}</td></tr></tbody></table>
        <p className="muted small">{f.note || (Number(f.left) > 0 ? "It has to be paid before the return is filed. Enter it in the challan under Others for this quarter." : "")}</p></section>
    </div>
    <div className="row"><span className="grow" /><Every on={every} set={onEvery}>Also those paid in time</Every></div>
    <Lines rows={rows} none={told(head, d.interest.lines.length ? "Everything was deducted and paid in time." : "No tax in this return.")} head={<><tr><th rowSpan={2}>{head.words.deductee}</th><th rowSpan={2}>{head.words.code}</th><th rowSpan={2} className="num">Amount</th><th rowSpan={2}>Paid or credited</th><th rowSpan={2}>{told(head, "Deducted")}</th><th rowSpan={2}>Deposited</th><th rowSpan={2} className="num">Tax</th><th colSpan={2} className="mid">Late payment</th><th colSpan={2} className="mid">{told(head, "Late deduction")}</th><th rowSpan={2} className="num">Total</th><th rowSpan={2} className="num">By the department</th><th rowSpan={2} className="num">Paid</th><th rowSpan={2} className="num">Still to pay</th><th rowSpan={2} /></tr>
      <tr><th className="num">Months</th><th className="num">Interest</th><th className="num">Months</th><th className="num">Interest</th></tr></>}
           line={(x) => <tr key={x.id} data-interest={x.name}><td>{x.name}</td><td>{x.code}</td><td className="num">{amount(x.amount)}</td><td className="nowrap">{dmy(x.paid_on)}</td><td className="nowrap">{x.deducted_on ? dmy(x.deducted_on) : ""}</td><td className="nowrap">{x.deposited_on ? dmy(x.deposited_on) : <span className="minus">not yet</span>}</td><td className="num">{amount(x.tax)}</td>
             <td className="num">{x.actual.payment_months}</td><td className="num">{amount(x.actual.payment)}</td><td className="num">{x.actual.deduction_months}</td><td className="num">{amount(x.actual.deduction)}</td><td className="num">{amount(x.actual.total)}</td>
             <td className="num" title={`${x.department.payment_months} and ${x.department.deduction_months} months`}>{amount(x.department.total)}</td><td className="num">{amount(x.paid)}</td><td className={`num${Number(x.left) ? " minus" : ""}`}>{amount(x.left)}</td><td className="acts"><button className="btn sm" onClick={() => onGo("deductions", x.id, "deducted_on")}>Open</button></td></tr>} />
  </>;
}
