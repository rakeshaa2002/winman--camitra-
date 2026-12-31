// The payment sheet of one TAN for one month: what to type at the portal, challan by challan, and what became of each challan.
// Nothing is paid here. A person opens the portal, makes the challan there and pays it at the bank.
import { useState } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams, useSearchParams } from "react-router-dom";
import PageHead from "../components/PageHead";
import { Copy, Demo, Masked } from "../components/TdsBits";
import { dmy, errorText, inr, today } from "../format";
import { tds } from "../tdsApi";
import { out } from "../tdsFileApi";
import type { PayGroup, Payment, PaySheet } from "../tdsFileApi";

const money = (v: string) => inr(v) || "0", some = (v: string) => Number(v) !== 0;
/** As the portal wants it typed: no commas, no empty paise. */
const plain = (v: string) => v.replace(/\.00$/, "");
const TONE: Record<Payment["state"], string> = { GENERATED: "indigo", PAID: "ok", EXPIRED: "err" };
const days = (n: number) => `${n} day${n === 1 ? "" : "s"}`;
const left = (n: number) => (n < 0 ? `${days(-n)} late` : n === 0 ? "today is the last day" : `${days(n)} left`);
const TAXES = ["tax", "surcharge", "cess", "interest"] as const, NAMES = { tax: "Tax", surcharge: "Surcharge", cess: "Cess", interest: "Interest" };

/** An amount with its copy button. */
const Amount = ({ v, what }: { v: string; what: string }) => <span className="copy-pair"><span>{money(v)}</span>{some(v) && <Copy value={plain(v)} what={what} />}</span>;

export default function TdsPay() {
  const id = Number(useParams().id), qc = useQueryClient();
  const [at, setAt] = useSearchParams();
  const month = at.get("month") ?? "";
  const q = useQuery({ queryKey: ["tds-pay", id, month], queryFn: () => out.sheet(id, month), staleTime: 0, placeholderData: keepPreviousData, retry: false });
  const tan = useQuery({ queryKey: ["tds-tan", id, undefined], queryFn: () => tds.tan(id), staleTime: 60_000 });
  const [error, setError] = useState(""), [notes, setNotes] = useState<string[]>([]);
  const d = q.data, t = tan.data;
  const go = (to: string) => { setError(""); setNotes([]); setAt({ month: to }); };
  if (q.error || tan.error) return <div className="stack"><div className="alert err">{errorText(q.error ?? tan.error)}</div><div><Link className="btn" to={`/tds/firm/${id}`}>Back to the forms</Link></div></div>;
  if (!d || !t) return <div className="muted">Working it out…</div>;
  const refresh = () => Promise.all([q.refetch(), qc.invalidateQueries({ queryKey: ["tds-return"] }), qc.invalidateQueries({ queryKey: ["tds-table"] })]);
  /** Runs a step and shows the sheet as it is afterwards. */
  const work = async (step: () => Promise<string[] | void>) => { setError(""); setNotes([]); try { setNotes((await step()) ?? []); await refresh(); return true; } catch (x) { setError(errorText(x)); await q.refetch(); return false; } };
  const open = d.made.filter((p) => p.state !== "PAID"), done = d.made.filter((p) => p.state === "PAID");
  return (
    <div className="stack tds-pay" data-month={d.month}>
      <PageHead title={<>Payment sheet {t.demo && <Demo />}</>} way={<><Link to="/tds/firm">TDS and TCS</Link><span>/</span><Link to={`/tds/firm/${id}?fy=${d.fy}`}>{t.client_name}</Link></>}
                said={<>TAN <Masked number={t.tan} what="tan" id={id} can={d.can.PAN} />{t.branch && `, ${t.branch}`}. What has to be paid for the tax deducted in the month, ready to copy into the portal.</>}>
        <select className="select" aria-label="Year" value={d.fy} onChange={(e) => { const y = Number(e.target.value.slice(0, 4)), end = `${y + 1}-03`, now = today().slice(0, 7); go(now < end ? now : end); }}>{d.years.map((y) => <option key={y.fy} value={y.fy}>{y.label}</option>)}</select>
        <select className="select" aria-label="Month" value={d.month} onChange={(e) => go(e.target.value)}>{d.months.map((m) => <option key={m.value} value={m.value}>{m.label}{some(m.open) ? `: ${money(m.open)} open` : ""}</option>)}</select>
        {d.portal.url && <a className="btn primary" href={d.portal.url} target="_blank" rel="noopener noreferrer">Open {d.portal.label}</a>}
      </PageHead>
      {error && <div className="alert err" role="alert">{error}</div>}
      {notes.length > 0 && <div className="alert ok" role="status">{notes.map((n) => <div key={n}>{n}</div>)}</div>}
      <h2>To pay for {d.label}{d.groups.length > 0 && <>: <span data-total>{money(d.total)}</span></>}</h2>
      {!d.groups.length && <div className="card muted">{open.length ? "Every challan of this month is made. Enter the receipt when it is paid." : d.paid.length ? "Everything deducted in this month is paid." : "No tax was deducted in this month."}</div>}
      {d.groups.map((g) => <Group key={g.key} g={g} d={d} tan={id} onMade={(crn, made_on) => work(async () => { await out.generated(id, { month: d.month, key: g.key, crn, made_on }); return ["The challan is noted. Enter the receipt here when it is paid."]; })} />)}
      {d.groups.length > 0 && <p className="muted small">Interest is counted up to {dmy(d.as_on)}, today. If it is paid later, open this sheet again on that day. Whole rupees, rounded up.</p>}
      {d.spare.length > 0 && d.groups.length > 0 && <div className="alert info">Before you pay: {d.spare.length === 1 ? "a challan of this quarter has" : "challans of this quarter have"} room. {d.spare.map((s, i) => <span key={s.id}>{i > 0 && ", "}<Link to={`/tds/returns/${s.return}?tab=challans`}>{dmy(s.date)}, no. {s.serial_no}</Link>: {money(s.balance)}</span>)}.</div>}
      {open.length > 0 && <><h2>Made at the portal, not paid yet</h2>{open.map((p) => <Made key={p.id} p={p} can={d.can.PREPARE}
        onPaid={(x) => work(async () => ["The challan is entered, and its deductions stand under it.", ...(await out.paid(p.id, x)).notes])}
        onForget={() => window.confirm(`Take this challan of ${money(p.total)} away? Do this only if it was not paid. Its deductions are then due again.`) && work(async () => { await out.forget(p.id); })} />)}</>}
      {d.paid.length > 0 && <section><h2>Paid</h2><div className="table-wrap"><table className="list"><thead><tr><th>Date</th><th>BSR code</th><th>Serial no.</th><th>Reference (CRN)</th><th className="num">Challan</th><th className="num">Tax of this month</th><th className="num">Rows</th></tr></thead>
        <tbody>{d.paid.map((c) => <tr key={c.id}><td className="nowrap">{dmy(c.date)}</td><td>{c.bsr}</td><td>{c.serial_no}</td><td>{done.find((p) => p.challan?.id === c.id)?.crn}</td><td className="num">{money(c.total)}</td><td className="num">{money(c.here)}</td><td className="num">{c.count}</td></tr>)}</tbody></table></div></section>}
    </div>
  );
}

/** One challan to be made at the portal. */
function Group({ g, d, tan, onMade }: { g: PayGroup; d: PaySheet; tan: number; onMade: (crn: string, made_on: string) => Promise<boolean> }) {
  const [form, setForm] = useState(false), [busy, setBusy] = useState(false);
  const shown = TAXES.filter((k) => k === "tax" || some(g[k])), soon = g.days_left !== null && g.days_left <= 3;
  return (
    <section className="card stack pay-group" data-group={g.key}>
      <div className="row wrap"><h3>Form {g.form}: {g.title}</h3><span className="grow" />{g.due && <span className={`badge ${g.days_left! < 0 ? "err" : soon ? "warn" : ""}`}>Due {dmy(g.due)}, {left(g.days_left!)}</span>}</div>
      <dl className="pay-heads">
        <div><dt>TAN</dt><dd>{d.can.PAN ? <span className="copy-pair"><span>The TAN of the client</span><Copy value={async () => (await tds.reveal("tan", tan)).number} what="TAN" /></span> : "The TAN of the client"}</dd></div>
        <div><dt>Major head</dt><dd><span className="copy-pair"><span>{g.major_head}</span><Copy value={g.major_head} what="major head" /></span><span className="muted small">{g.major_label}</span></dd></div>
        <div><dt>Type of payment</dt><dd><span className="copy-pair"><span>{g.minor_head}</span><Copy value={g.minor_head} what="type of payment" /></span><span className="muted small">{g.minor_label}</span></dd></div>
        <div><dt>Total of the challan</dt><dd className="big"><Amount v={g.total} what="total" /></dd></div>
      </dl>
      <div className="grid-scroll"><table className="list pay-table"><thead><tr><th>{d.words.code}</th><th>For</th><th className="num">Rows</th>{shown.map((k) => <th key={k} className="num">{NAMES[k]}</th>)}<th className="num">Total</th></tr></thead>
        <tbody>{g.lines.map((x) => <tr key={x.code} data-code={x.code}><td><span className="copy-pair"><b>{x.label}</b><Copy value={x.label} what={`${d.words.code} ${x.label}`} /></span></td><td className="small">{x.name}</td><td className="num">{x.count || ""}</td>{shown.map((k) => <td key={k} className="num"><Amount v={x[k]} what={`${NAMES[k]} of ${x.label}`} /></td>)}<td className="num"><Amount v={x.total} what={`total of ${x.label}`} /></td></tr>)}
          {some(g.fee) && <tr data-code="fee"><td colSpan={3 + shown.length}>Late fee, section {d.words.late_fee}</td><td className="num"><Amount v={g.fee} what="late fee" /></td></tr>}
          {g.lines.length > 1 && <tr className="strong"><td colSpan={3}>Together</td>{shown.map((k) => <td key={k} className="num"><Amount v={g[k]} what={`${NAMES[k]} together`} /></td>)}<td className="num"><Amount v={g.total} what="total of all codes" /></td></tr>}</tbody></table></div>
      {d.can.PREPARE && (form ? <form className="row wrap ends" onSubmit={async (e) => { e.preventDefault(); const f = new FormData(e.currentTarget); setBusy(true); if (await onMade(String(f.get("crn") ?? ""), String(f.get("made_on")))) setForm(false); setBusy(false); }}>
        <label className="field"><span>Reference number of the challan (CRN)</span><input className="input" name="crn" maxLength={20} autoFocus placeholder="From the portal" /></label>
        <label className="field"><span>Made on</span><input className="input" type="date" name="made_on" required defaultValue={today()} max={today()} /></label>
        <button className="btn primary" disabled={busy}>Save</button><button type="button" className="btn" onClick={() => setForm(false)}>Cancel</button></form>
        : <div className="row"><button className="btn" onClick={() => setForm(true)}>I made this challan at the portal</button></div>)}
    </section>
  );
}

/** A challan that was made and waits for its receipt. */
function Made({ p, can, onPaid, onForget }: { p: Payment; can: boolean; onPaid: (x: { date: string; bsr: string; serial_no: string }) => Promise<boolean>; onForget: () => unknown }) {
  const [form, setForm] = useState(false), [busy, setBusy] = useState(false);
  return (
    <section className="card stack" data-payment={p.state}>
      <div className="row wrap"><span className={`badge ${TONE[p.state]}`}>{p.state_label}</span><b>{money(p.total)}</b><span>Form {p.form}, {p.lines.map((x) => x.label).join(", ") || "late fee"}, major head {p.major_head}</span>
        {p.crn && <span className="copy-pair"><span>CRN {p.crn}</span><Copy value={p.crn} what="CRN" /></span>}<span className="grow" />
        <span className={`small${p.state === "EXPIRED" ? " minus" : " muted"}`}>Made {dmy(p.made_on)}, {p.state === "EXPIRED" ? `it could be paid until ${dmy(p.valid_until)}` : `can be paid until ${dmy(p.valid_until)} (${left(p.days_left)})`}</span></div>
      {p.state === "EXPIRED" && <div className="small">If it was paid in time, enter the receipt. If not, take it away and make a new one: the interest may have grown.</div>}
      {can && (form ? <form className="row wrap ends" onSubmit={async (e) => { e.preventDefault(); const f = new FormData(e.currentTarget), v = (k: string) => String(f.get(k) ?? "").trim(); setBusy(true); if (!(await onPaid({ date: v("date"), bsr: v("bsr"), serial_no: v("serial_no") }))) setBusy(false); else setForm(false); }}>
        <label className="field"><span>Date of payment</span><input className="input" type="date" name="date" required autoFocus min={p.made_on} max={p.valid_until < today() ? p.valid_until : today()} /></label>
        <label className="field"><span>BSR code</span><input className="input" name="bsr" required inputMode="numeric" maxLength={7} placeholder="7 digits" /></label>
        <label className="field"><span>Serial number</span><input className="input" name="serial_no" required inputMode="numeric" maxLength={5} placeholder="Up to 5 digits" /></label>
        <button className="btn primary" disabled={busy}>Save the receipt</button><button type="button" className="btn" onClick={() => setForm(false)}>Cancel</button></form>
        : <div className="row"><button className="btn" onClick={() => setForm(true)}>It is paid: enter the receipt</button><button className="btn" onClick={onForget}>It was not paid</button></div>)}
    </section>
  );
}
