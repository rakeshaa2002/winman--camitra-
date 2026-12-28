// What the department found wrong in a filed return: read from the Justification Report or typed, each line with one plain sentence and
// what can be done about it. Every amount, link and proposal comes from the server.
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { dmy, errorText, inr } from "../format";
import { tds } from "../tdsApi";
import type { Header } from "../tdsApi";
import { filing } from "../tdsFilingApi";
import type { DefaultAction, DefaultLine, DefaultRow, DefaultsPage } from "../tdsFilingApi";
import { Copy } from "./TdsBits";
import { Failed, StartCorrection, useRun } from "./TdsFiling";
import { FileDrop } from "./TdsImportBits";

type Open = { id: number; what: DefaultAction | "SETTLE" } | null;
/** Where in the correction the matter is put right. */
const PLACE = (r: DefaultRow, what: DefaultAction) => (what === "CHALLAN" ? { tab: "challans", row: r.challan?.id ?? null, field: Object.keys((r.details.differs as object | undefined) ?? {})[0] ?? "" } : what === "PAN" ? { tab: "payees", row: r.payee?.id ?? null, field: "pan" } : { tab: "deductions", row: null, field: "" });

export default function TdsDefaults({ head, onTab }: { head: Header; onTab: (tab: string) => void }) {
  const ret = head.id, nav = useNavigate(), qc = useQueryClient(), q = useQuery({ queryKey: ["tds-return", ret, "defaults"], queryFn: () => filing.defaults(ret), staleTime: 0 });
  const { busy, error, setError, run } = useRun(ret);
  const [found, setFound] = useState<{ lines: DefaultLine[]; net: string | null; file: File | null } | null>(null), [open, setOpen] = useState<Open>(null), [reading, setReading] = useState(false);
  const d = q.data;
  if (q.error) return <div className="alert err">{errorText(q.error)}</div>;
  if (!d) return <div className="muted">Loading…</div>;
  const can = d.can.PREPARE, next = head.chain[head.chain.length - 1], begun = next.id !== ret && !next.locked ? next : null;
  const read = async ([f]: File[]) => { setReading(true); setError(null); try { setFound({ ...(await filing.readDefaults(ret, f)), file: f }); } catch (x) { setError({ text: errorText(x), code: "" }); } finally { setReading(false); } };
  const to = (id: number, r: DefaultRow, what: DefaultAction) => { const p = PLACE(r, what); nav(`/tds/returns/${id}?tab=${p.tab}`, { state: { aim: p.row === null ? null : { row: p.row, field: p.field } } }); };
  const act = (r: DefaultRow, what: DefaultAction) => (what !== "PAY" && begun ? to(begun.id, r, what) : setOpen(open?.id === r.id && open.what === what ? null : { id: r.id, what }));
  const settle = (r: DefaultRow, note: string) => run(() => filing.settle(r.id, note)).then((ok) => ok && setOpen(null));
  return (
    <div className="stack tds-defaults">
      <Failed error={error} />
      {d.rows.length > 0 && <section className="card stack" data-part="sum">
        <div className="row wrap"><h3>Open defaults</h3><span className="grow" />{d.file && <button className="btn sm" disabled={!d.can.PAN} title={d.file.name} onClick={() => tds.file(d.file!.id).catch((x) => setError({ text: errorText(x), code: "" }))}>The report</button>}</div>
        <dl className="file-totals">{d.by_kind.map((k) => <div key={k.kind}><dt>{k.label}</dt><dd>{inr(k.amount)}</dd></div>)}<div><dt>Net payable, rounded</dt><dd className="big" data-net={d.net}>{inr(d.net) || "0"}</dd></div></dl>
        {d.differs && <div className="alert warn">The report itself gives {inr(d.said_net ?? "")} as the net amount. A line may be missing here. Compare it with the report.</div>}
        {d.note && <p className="muted small">{d.note}</p>}
      </section>}
      {d.rows.length > 0 && <section className="card stack" data-part="lines">{d.rows.map((r) => (
        <article key={r.id} className={`default-line${r.settled ? " settled" : ""}`} data-kind={r.kind} data-default={r.id}>
          <div className="row wrap"><b>{r.label}</b><span className="grow" /><b className="num">{inr(r.amount)}</b></div>
          <div>{r.text}</div>
          {(r.challan || r.payee) && <div className="muted small">{r.challan && <>Challan of {dmy(r.challan.date)}, BSR {r.challan.bsr || "none"}, serial number {r.challan.serial_no || "none"}, {inr(r.challan.total)}. </>}{r.payee && <>{r.payee.name}, {r.payee.pan}</>}</div>}
          {r.settled ? <div className="row wrap"><span className="badge ok">Settled</span><span>{r.settled}</span>{can && <button className="link-btn small" disabled={busy} onClick={() => settle(r, "")}>Open it again</button>}</div>
            : can && <div className="row wrap">{r.actions.map((a, i) => <button key={a.value} className={`btn sm${i ? "" : " primary"}`} aria-expanded={open?.id === r.id && open.what === a.value} onClick={() => act(r, a.value)}>{a.label}</button>)}
              <button className="btn sm" onClick={() => setOpen({ id: r.id, what: "SETTLE" })}>It is settled…</button></div>}
          {open?.id === r.id && open.what === "PAY" && <Pay r={r} d={d} head={head} />}
          {open?.id === r.id && open.what === "SETTLE" && <form className="row wrap ends" onSubmit={(e) => { e.preventDefault(); settle(r, String(new FormData(e.currentTarget).get("note"))); }}>
            <label className="field grow"><span>How it was settled</span><input className="input" name="note" required autoFocus maxLength={300} placeholder="For example: paid with challan 00417 on 12-07-2026" /></label><button className="btn primary" disabled={busy}>Save</button><button type="button" className="btn" onClick={() => setOpen(null)}>Cancel</button></form>}
          {open?.id === r.id && open.what !== "PAY" && open.what !== "SETTLE" && <div className="stack"><p>This is put right in a correction of the return. It starts from the consolidated file of TRACES.</p>
            {next.id !== ret ? <p>{next.label} was filed after this one. Go on from there.</p> : <StartCorrection ret={ret} onCancel={() => setOpen(null)} onStarted={(id) => { qc.invalidateQueries({ queryKey: ["tds-return", ret] }); to(id, r, open.what as DefaultAction); }} />}</div>}
        </article>))}</section>}
      {found ? <Look key={found.file?.name ?? "typed"} found={found} d={d} busy={busy} onCancel={() => setFound(null)} onSave={(lines) => run(() => filing.saveDefaults(ret, lines, found.net, found.file)).then((ok) => ok && setFound(null))} />
        : can && <section className="card stack" data-part="bring"><h3>{d.rows.length ? "A newer report" : "Bring in the Justification Report"}</h3>
          <FileDrop label="Choose the report" hint="The Excel or CSV file from TRACES, or its ZIP. A PDF is not read: type its amounts." accept=".xlsx,.xls,.csv,.zip,.txt" busy={reading} onFiles={read} />
          <div className="row wrap"><button className="btn" onClick={() => setFound({ lines: [{ kind: "", amount: "", challan: null, deduction: null, details: {} }], net: null, file: null })}>Type the amounts</button>
            <span className="muted small">{d.rows.length ? "It takes the place of the open lines. What was settled stays." : "The report is not here yet?"} {!d.rows.length && <button className="link-btn small" onClick={() => onTab("filing")}>Note that it was asked for</button>}</span></div></section>}
    </div>
  );
}

/** The lines before they are saved: read from the report, or typed. */
function Look({ found, d, busy, onSave, onCancel }: { found: { lines: DefaultLine[]; net: string | null; file: File | null }; d: DefaultsPage; busy: boolean; onSave: (lines: DefaultLine[]) => void; onCancel: () => void }) {
  const [lines, setLines] = useState(found.lines);
  const set = (i: number, v: Partial<DefaultLine>) => setLines(lines.map((x, n) => (n === i ? { ...x, ...v } : x)));
  const more = (x: DefaultLine) => [x.details.reason, x.details.name, x.details.pan, x.details.bsr && `BSR ${x.details.bsr}`, x.details.serial_no && `no. ${x.details.serial_no}`, x.details.date].filter(Boolean).join(", ");
  return (
    <form className="card stack" data-part="look" onSubmit={(e) => { e.preventDefault(); onSave(lines); }}>
      <div className="row wrap"><h3>{found.file ? `In ${found.file.name}` : "The amounts of the report"}</h3><span className="grow" />{found.net !== null && <span>Net payable in the report: <b>{inr(found.net)}</b></span>}</div>
      <div className="grid-scroll"><table className="list tight"><thead><tr><th>Type</th><th className="num">Amount</th><th>Challan</th><th>From the report</th><th /></tr></thead><tbody>{lines.map((x, i) => <tr key={i}>
        <td><select className="select" aria-label={`Type, line ${i + 1}`} required value={x.kind} onChange={(e) => set(i, { kind: e.target.value })}><option value="" disabled>Choose</option>{d.kinds.map((k) => <option key={k.value} value={k.value}>{k.label}</option>)}</select></td>
        <td className="num"><input className="input num" aria-label={`Amount, line ${i + 1}`} inputMode="decimal" required style={{ width: 120 }} value={x.amount} onChange={(e) => set(i, { amount: e.target.value })} /></td>
        <td><select className="select" aria-label={`Challan, line ${i + 1}`} value={x.challan ?? ""} onChange={(e) => set(i, { challan: Number(e.target.value) || null })}><option value="">None in particular</option>{d.challans.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}</select></td>
        <td className="small">{more(x)}</td><td className="acts"><button type="button" className="btn sm" aria-label={`Leave out line ${i + 1}`} disabled={lines.length === 1} onClick={() => setLines(lines.filter((_, n) => n !== i))}>Leave out</button></td></tr>)}</tbody></table></div>
      <div className="row wrap"><button type="button" className="btn" onClick={() => setLines([...lines, { kind: "", amount: "", challan: null, deduction: null, details: {} }])}>Another line</button><span className="grow" />
        <button type="button" className="btn" onClick={onCancel}>Cancel</button><button className="btn primary" disabled={busy}>Save these defaults</button></div>
    </form>
  );
}

function Pay({ r, d, head }: { r: DefaultRow; d: DefaultsPage; head: Header }) {
  const pay = d.links.EPAY, value = (label: string, shown: string, v: string | (() => Promise<string>)) => <div key={label}><dt>{label}</dt><dd><span className="copy-pair">{shown}<Copy value={v} what={label} /></span></dd></div>;
  return (
    <div className="proof stack" data-pay={r.id}>
      <dl className="file-totals">{value("TAN", head.tan, async () => (await tds.reveal("tan", head.tan_id)).number)}{value("Year", head.fy, head.fy)}{value("Amount", inr(r.amount), r.amount)}{d.pay_as && value("Type of payment", `${d.pay_as.value} ${d.pay_as.label}`, d.pay_as.value)}</dl>
      <div className="row wrap">{pay && <a className="btn" href={pay.url} target="_blank" rel="noreferrer">Open the payment page</a>}<span className="muted small">You pay there yourself. Afterwards enter the challan in a correction, or note here how it was settled.</span></div>
    </div>
  );
}
