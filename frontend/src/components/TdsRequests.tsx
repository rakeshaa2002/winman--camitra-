// What was asked for at TRACES about one filed return, and the proof TRACES wants before it gives anything: one challan of the return with
// up to three PANs and their amounts. The person asks there; here stands what was asked, when to look again, and the values to copy.
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { dmy, errorText, inr, today } from "../format";
import { told } from "../tdsApi";
import type { Header } from "../tdsApi";
import { filing } from "../tdsFilingApi";
import type { Asked, FilingPage } from "../tdsFilingApi";
import { Copy } from "./TdsBits";

type Run = (step: () => Promise<unknown>) => Promise<boolean>;
const TONE: Record<string, string> = { waiting: "warn", ready: "teal", done: "ok" };

/** what: said where only one kind of file is asked for, as with the certificates. */
export default function TdsRequests({ d, head, busy, run, what }: { d: Pick<FilingPage, "id" | "can" | "requests" | "can_ask_for" | "filed_on">; head: Header; busy: boolean; run: Run; what?: string }) {
  const [asking, setAsking] = useState(false), [proof, setProof] = useState(false), can = d.can.PREPARE;
  const open = new Set(d.requests.filter((r) => r.open).map((r) => r.source));
  const line = (r: Asked) => (
    <tr key={r.id} data-request={r.source} data-status={r.status}><td>{r.source_label}</td>
      <td>{can && r.open ? <NumberBox key={r.reference} r={r} busy={busy} run={run} /> : r.reference}</td>
      <td className="nowrap">{dmy(r.asked_on)}<div className="muted small">{r.by}</div></td>
      <td><span className={`badge ${TONE[r.status] ?? ""}`}>{r.status_label}</span>{r.look_on && <div className={`small ${r.look_now ? "minus" : "muted"}`}>{r.look_now ? "Look now whether it is ready" : `Look from ${dmy(r.look_on)}`}</div>}</td>
      <td className="acts">{can && r.open && <>{r.status === "waiting" && <button className="btn sm" disabled={busy} onClick={() => run(() => filing.changeAsked(r.id, { status: "ready" }))}>It is ready</button>}
        <button className="btn sm" disabled={busy} onClick={() => run(() => filing.changeAsked(r.id, { status: "done" }))}>Downloaded</button><button className="btn sm" disabled={busy} onClick={() => run(() => filing.changeAsked(r.id, { status: "cancelled" }))}>Cancel</button></>}</td></tr>
  );
  return (
    <section className="card stack" data-part="requests">
      <div className="row wrap"><h3>Asked for at TRACES</h3><span className="grow" /><button className="btn" aria-expanded={proof} onClick={() => setProof(!proof)}>{proof ? "Close the proof" : "The proof TRACES asks for"}</button>
        {can && !asking && <button className="btn" disabled={!!what && d.can_ask_for.every((c) => open.has(c.value))} onClick={() => setAsking(true)}>{what ? `I asked for the ${what}…` : "I asked for a file…"}</button>}</div>
      {asking && <form className="row wrap ends" data-form="request" onSubmit={(e) => { e.preventDefault(); const f = new FormData(e.currentTarget), v = (k: string) => String(f.get(k) ?? ""); run(() => filing.ask(d.id, { source: v("source"), reference: v("reference"), on: v("on") })).then((ok) => ok && setAsking(false)); }}>
        <label className="field"><span>What was asked for</span><select className="select" name="source" required defaultValue={what ? d.can_ask_for[0].value : ""} autoFocus><option value="" disabled>Choose</option>{d.can_ask_for.map((c) => <option key={c.value} value={c.value} disabled={open.has(c.value)}>{c.label}</option>)}</select></label>
        <label className="field"><span>Request number</span><input className="input" name="reference" maxLength={60} placeholder="TRACES shows it at once" /></label>
        <label className="field"><span>On</span><input className="input" type="date" name="on" required defaultValue={today()} max={today()} min={d.filed_on ?? undefined} /></label>
        <button className="btn primary" disabled={busy}>Save</button><button type="button" className="btn" onClick={() => setAsking(false)}>Cancel</button></form>}
      {proof && <Proof ret={d.id} head={head} can={head.can.PAN} />}
      {d.requests.length ? <div className="grid-scroll"><table className="list tight"><thead><tr><th>What</th><th>Request number</th><th>Asked on</th><th>How far</th><th /></tr></thead><tbody>{d.requests.map(line)}</tbody></table></div>
        : what ? <p className="muted small">Not asked for yet. Ask for the {what} on TRACES, then note it here: CA Mitra says when to look again.</p> : <p className="muted small">Nothing was asked for yet. A Justification Report says why there are defaults, a consolidated file is needed for a correction, and the certificates come from there too.</p>}
    </section>
  );
}

function NumberBox({ r, busy, run }: { r: Asked; busy: boolean; run: Run }) {
  const [v, setV] = useState(r.reference);
  return <form className="row" style={{ gap: 6, flexWrap: "nowrap" }} onSubmit={(e) => { e.preventDefault(); run(() => filing.changeAsked(r.id, { reference: v })); }}>
    <input className="input" aria-label={`Request number, ${r.source_label}`} style={{ width: 130 }} value={v} maxLength={60} onChange={(e) => setV(e.target.value)} />{v !== r.reference ? <button className="btn sm" disabled={busy}>Save</button> : v && <Copy value={v} what="request number" />}</form>;
}

function Proof({ ret, head, can }: { ret: number; head: Header; can: boolean }) {
  const [challan, setChallan] = useState<number | null>(null), [full, setFull] = useState(false);
  const q = useQuery({ queryKey: ["tds-proof", ret, challan, full], queryFn: () => filing.proof(ret, challan, full), staleTime: 0, gcTime: 0, placeholderData: (old) => old });
  const p = q.data, c = p?.challan;
  if (q.error) return <div className="alert err">{errorText(q.error)}</div>;
  if (!p) return <div className="muted">Looking for a challan…</div>;
  if (!c) return <div className="alert info">{p.none}</div>;
  const value = (label: string, v: string, shown = v) => <div key={label}><dt>{label}</dt><dd><span className="copy-pair">{shown}<Copy value={v} what={label} /></span></dd></div>;
  return (
    <div className="proof stack" data-proof={c.id} data-full={p.full}>
      <div className="row wrap"><span className="muted small">Exactly as in Form {p.form}, Q{p.quarter} {p.fy}. Every value can be copied into the page of TRACES.</span><span className="grow" />
        {p.others.length > 1 && <label className="row small nowrap">Challan <select className="select" aria-label="Challan of the proof" value={c.id} onChange={(e) => setChallan(Number(e.target.value))}>{p.others.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select></label>}</div>
      <dl className="file-totals">{[...(p.token_no ? [value("Token number", p.token_no)] : []), value("BSR code", c.bsr), value("Date of deposit", dmy(c.date)), value("Challan serial number", c.serial_no), value("Challan amount", c.total, inr(c.total, { paise: true }))]}</dl>
      <table className="list tight"><thead><tr><th>Name</th><th>PAN</th><th className="num">{told(head, "Tax deducted")}</th></tr></thead><tbody>{c.pairs.map((x) => <tr key={x.pan}><td>{x.name}{x.rows > 1 && <span className="muted small"> ({x.rows} payments under this challan, this is the first)</span>}</td>
        <td><span className="copy-pair">{x.pan}{p.full && <Copy value={x.pan} what={`PAN of ${x.name}`} />}</span></td><td className="num"><span className="copy-pair">{inr(x.amount, { paise: true })}<Copy value={x.amount} what={`amount of ${x.name}`} /></span></td></tr>)}</tbody></table>
      {p.note && <div className="small">{p.note}</div>}
      {!p.full && <div>{can ? <button className="btn sm" onClick={() => setFull(true)}>Show the full PANs, to copy them</button> : <span className="muted small">Your role may not see full PANs.</span>}</div>}
    </div>
  );
}
