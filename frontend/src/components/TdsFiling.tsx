// The way of a finished return to the department, in five steps. CA Mitra gives the file and the values to choose; a person uploads, verifies
// and submits on the portal, and brings the receipt back. After that: what the department says, and what is asked for at TRACES.
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import { ApiError } from "../api";
import { dmy, dmyTime, errorText, inr, today } from "../format";
import { tds } from "../tdsApi";
import type { Header } from "../tdsApi";
import { filing } from "../tdsFilingApi";
import type { Do, Facts, FilingPage, Receipt, Step } from "../tdsFilingApi";
import { Copy } from "./TdsBits";
import { FileDrop } from "./TdsImportBits";
import TdsRequests from "./TdsRequests";

type Run = (step: () => Promise<unknown>) => Promise<boolean>;
/** One thing at a time: busy while it runs, what went wrong, and afterwards everything that hangs on the return is read again. */
export function useRun(ret: number) {
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false), [error, setError] = useState<{ text: string; code: string } | null>(null);
  const run: Run = async (step) => {
    setBusy(true); setError(null);
    try { await step(); await qc.invalidateQueries({ queryKey: ["tds-return", ret] }); return true; }
    catch (x) { setError({ text: errorText(x), code: x instanceof ApiError ? x.code ?? "" : "" }); return false; }
    finally { setBusy(false); }
  };
  return { busy, error, setError, run };
}
export const Failed = ({ error }: { error: { text: string; code: string } | null }) => (error ? <div ref={(el) => el?.scrollIntoView({ block: "nearest" })} className="alert err" role="alert" data-code={error.code}>{error.text}</div> : null);

export default function TdsFiling({ head, onTab }: { head: Header; onTab: (tab: string) => void }) {
  const ret = head.id, q = useQuery({ queryKey: ["tds-return", ret, "filing"], queryFn: () => filing.page(ret), staleTime: 0 });
  const { busy, error, setError, run } = useRun(ret);
  const d = q.data;
  if (q.error) return <div className="alert err">{errorText(q.error)}</div>;
  if (!d) return <div className="muted">Looking at the return…</div>;
  const act = (what: Do) => run(() => filing.do(ret, what));
  return (
    <div className="stack tds-filing">
      <Failed error={error} />
      {d.nil ? <section className="card stack"><h3>Declared nil</h3><p>No return is filed for this quarter. The declaration is made on the portal.</p></section> : <>
        {d.locked && <Filed d={d} head={head} onTab={onTab} onFail={(x) => setError({ text: errorText(x), code: "" })} />}
        <section className="card stack" data-part="steps">
          <div className="row wrap"><h3>The way to the portal</h3><span className="grow" />{d.fee && <span className="small minus">{d.fee.days} days late. Late fee {inr(d.fee.fee)}{Number(d.fee.left) ? `, not paid yet ${inr(d.fee.left)}` : ", paid"}</span>}</div>
          <ol className="way">{d.steps.map((s, i) => <StepLine key={s.key} s={s} n={i + 1} d={d} head={head} busy={busy} act={act} run={run} onTab={onTab} onFail={(x) => setError({ text: errorText(x), code: "" })} />)}</ol>
        </section>
        {d.elsewhere && d.can.FILE && <Elsewhere d={d} ret={ret} busy={busy} run={run} />}
        {d.locked && <Said d={d} ret={ret} busy={busy} run={run} />}
        {d.locked && d.status !== "REJECTED" && <TdsRequests d={d} head={head} busy={busy} run={run} />}
        {d.locked && d.status !== "REJECTED" && <Correct d={d} head={head} />}
      </>}
    </div>
  );
}

const yes = (v: boolean | null) => (v === null ? "Not known yet" : v ? "Yes" : "No");
export const ThreeFacts = ({ f }: { f: Facts }) => (
  <dl className="file-totals" data-facts>{([["Accepted?", f.accepted, f.accepted === false], ["Processed?", f.processed, false], ["With defaults?", f.defaults, f.defaults === true]] as [string, boolean | null, boolean][])
    .map(([k, v, bad]) => <div key={k} className={bad ? "minus" : ""}><dt>{k}</dt><dd>{yes(v)}</dd></div>)}</dl>
);

/** A filed return: its numbers, its papers, and the three facts. */
function Filed({ d, head, onTab, onFail }: { d: FilingPage; head: Header; onTab: (tab: string) => void; onFail: (x: unknown) => void }) {
  return (
    <section className="card stack" data-part="filed">
      <div className="row wrap"><h3>Filed{d.filed_on && ` on ${dmy(d.filed_on)}`}</h3><span className="grow" />{d.receipt && <button className="btn sm" disabled={!head.can.PAN} title={d.receipt.name} onClick={() => tds.file(d.receipt!.id).catch(onFail)}>The receipt</button>}</div>
      <div className="row wrap" style={{ gap: "8px 26px" }}>{d.token_no && <span>Token number <span className="copy-pair"><b data-token>{d.token_no}</b><Copy value={d.token_no} what="token number" /></span></span>}
        {d.ack_no && <span>Acknowledgement <span className="copy-pair"><b>{d.ack_no}</b><Copy value={d.ack_no} what="acknowledgement number" /></span></span>}</div>
      <ThreeFacts f={d.facts} />
      {d.defaults > 0 && <div className="alert warn">{d.defaults} {d.defaults === 1 ? "default is" : "defaults are"} open. <button className="link-btn" onClick={() => onTab("defaults")}>Look at them</button></div>}
      <p className="muted small">{d.status === "REJECTED" ? "The department did not take it. What was sent stays here to look at." : "What was filed is locked. It is changed only by a correction."}</p>
    </section>
  );
}

function StepLine({ s, n, d, head, busy, act, run, onTab, onFail }: { s: Step; n: number; d: FilingPage; head: Header; busy: boolean; act: (what: Do) => Promise<boolean>; run: Run; onTab: (tab: string) => void; onFail: (x: unknown) => void }) {
  const now = !s.done && d.steps.slice(0, n - 1).every((x) => x.done);
  const ready = d.status === "READY" && !d.changed, undo = d.can.FILE && ready && s.done && (s.key === "VERIFIED" || (s.key === "UPLOADED" && !d.steps.some((x) => x.key === "VERIFIED" && x.done)));
  return (
    <li className={s.done ? "done" : now ? "now" : ""} data-step={s.key} data-done={s.done}>
      <div className="row wrap"><b>{s.label}</b>{s.done && <span className="badge ok">Done</span>}<span className="muted small">{[s.by, s.at && (s.at.length > 10 ? dmyTime(s.at) : dmy(s.at)), s.done || s.key !== "FILE" ? s.note : ""].filter(Boolean).join(", ")}</span>
        {undo && <button className="link-btn small" disabled={busy} onClick={() => act({ do: "undo", step: s.key })}>Take this mark back</button>}</div>
      {s.key === "FILE" && !s.done && !d.locked && <div className="row wrap"><span>{d.changed ? "The return is not what was approved any more." : s.note}</span><button className="btn sm" onClick={() => onTab("file")}>Go to the return file</button></div>}
      {s.key === "REVIEWED" && !d.locked && <Review d={d} busy={busy} act={act} canAsk={now} />}
      {s.key === "UPLOADED" && ready && <Upload d={d} head={head} done={s.done} busy={busy} act={act} onFail={onFail} />}
      {s.key === "VERIFIED" && now && ready && <form className="row wrap ends" onSubmit={(e) => { e.preventDefault(); act({ do: "verified", how: String(new FormData(e.currentTarget).get("how")) }); }}>
        <label className="field"><span>How it was verified</span><select className="select" name="how" required defaultValue="" disabled={!d.can.FILE}><option value="" disabled>Choose</option>{d.ways.map((w) => <option key={w.value} value={w.value}>{w.label}</option>)}</select></label>
        <button className="btn primary" disabled={busy || !d.can.FILE}>It is verified and submitted</button><span className="muted small">Verified on the portal by the responsible person. No password and no OTP is entered here.</span></form>}
      {s.key === "RECEIPT" && now && ready && (d.can.FILE ? <TakeReceipt ret={d.id} known="" busy={busy} run={run} /> : <p className="muted small">Your role may not save the receipt.</p>)}
    </li>
  );
}

function Review({ d, busy, act, canAsk }: { d: FilingPage; busy: boolean; act: (what: Do) => Promise<boolean>; canAsk: boolean }) {
  const [note, setNote] = useState(""), [more, setMore] = useState(false);
  const send = async (what: Do["do"]) => { if (await act({ do: what, note })) setNote(""); };
  const box = (label: string, hint: string) => <label className="field grow"><span>{label}</span><input className="input" name="note" value={note} maxLength={500} placeholder={hint} onChange={(e) => setNote(e.target.value)} /></label>;
  if (d.status === "DRAFT") return !canAsk ? null : d.can.PREPARE ? (
    <form className="row wrap ends" data-form="ask" onSubmit={(e) => { e.preventDefault(); send("ask"); }}>{box("For the reviewer, if there is something to look at", "")}<button className="btn primary" disabled={busy}>Send for review</button></form>
  ) : <p className="muted small">Somebody who prepares returns sends it for review.</p>;
  const judge = d.can.REVIEW && d.can_approve, waiting = d.status === "REVIEW", sent = d.steps.some((s) => s.key === "VERIFIED" && s.done);
  if (!waiting && (sent || (!judge && !d.can.PREPARE))) return null;
  if (!waiting && !more && !d.changed) return <div><button className="link-btn small" onClick={() => setMore(true)}>Something still has to be changed</button></div>;
  return (
    <div className="stack" style={{ gap: 8 }} data-form="review">
      {waiting && <div>{d.asked && <>Sent by {d.asked.by}, {dmyTime(d.asked.at)}{d.asked.note && <>: <q>{d.asked.note}</q></>}. </>}{d.prepared_by && <>Prepared by {d.prepared_by}.</>}</div>}
      {waiting && d.accepted_warnings.length > 0 && <div><div className="small muted">Warnings that were let stand:</div><ul className="tight small">{d.accepted_warnings.map((w, i) => <li key={i}>{w.text} <b>{w.reason}</b> ({w.by})</li>)}</ul></div>}
      {waiting && !judge && <p className="muted small">A reviewer or partner approves it. Until then it stays as it is.</p>}
      {waiting && judge && d.own && <p className="muted small">You prepared this return, so somebody else approves it.</p>}
      <div className="row wrap ends">
        {judge && box(waiting ? "Note. When it goes back: what is to change" : "What is to change", "")}
        {judge && waiting && !d.own && <button className="btn primary" disabled={busy || d.changed} onClick={() => send("approve")}>Approve</button>}
        {judge && <button className="btn" disabled={busy || !note.trim()} title={note.trim() ? undefined : "First write what is to change"} onClick={() => send("send_back")}>Send back</button>}
        {d.can.PREPARE && <button className="btn" disabled={busy} title="Then it can be changed again, and needs a new approval" onClick={() => act({ do: "take_back" })}>Take it back to draft</button>}
      </div>
    </div>
  );
}

function Upload({ d, head, done, busy, act, onFail }: { d: FilingPage; head: Header; done: boolean; busy: boolean; act: (what: Do) => Promise<boolean>; onFail: (x: unknown) => void }) {
  const may = d.can.FILE && d.can.PAN;
  return (
    <div className="stack" style={{ gap: 10 }}>
      <table className="list tight way-values"><thead><tr><th>On the portal</th><th>Choose or type</th><th /></tr></thead><tbody>{d.values.map((v, i) => <tr key={v.label}><td>{v.label}</td><td><b>{v.value}</b></td>
        <td><Copy what={v.label} value={i === 0 ? async () => (await tds.reveal("tan", head.tan_id)).number : v.value} /></td></tr>)}</tbody></table>
      <div className="row wrap">
        <button className="btn" disabled={!may || !d.package} title={may ? d.package_name : "Your role may not take a file with full PANs to the portal"} onClick={() => filing.package(d.id).catch(onFail)}>Download the ZIP for the portal</button>
        {d.portal.url && <a className="btn" href={d.portal.url} target="_blank" rel="noreferrer">Open the portal</a>}
        {!done && <button className="btn primary" disabled={busy || !d.can.FILE} onClick={() => act({ do: "uploaded" })}>I have uploaded it</button>}</div>
      {!done && <p className="muted small">You sign in on the portal yourself. CA Mitra does not log in there and submits nothing.</p>}
    </div>
  );
}

/** The acknowledgement: read, looked at, saved. Without a PDF the numbers are typed. */
function TakeReceipt({ ret, known, elsewhere, busy, run }: { ret: number; known: string; elsewhere?: boolean; busy: boolean; run: Run }) {
  const qc = useQueryClient();
  const [file, setFile] = useState<File | null>(null), [read, setRead] = useState<Receipt | null>(null), [error, setError] = useState<{ text: string; code: string } | null>(null), [busyHere, setBusy] = useState(false);
  const [v, setV] = useState({ token_no: known, ack_no: "", filed_on: "" });
  const take = async ([f]: File[]) => {
    setBusy(true); setError(null); setRead(null);
    try { const r = await filing.readReceipt(ret, f); setFile(f); setRead(r); setV((o) => ({ token_no: r.found.token_no ?? o.token_no, ack_no: r.found.ack_no ?? "", filed_on: r.found.filed_on ?? "" })); } catch (x) { setError({ text: errorText(x), code: "" }); } finally { setBusy(false); }
  };
  const save = async (go_on: boolean) => {
    setBusy(true); setError(null);
    try { await filing.saveReceipt(ret, { ...v, elsewhere, go_on }, file); } catch (x) { setError({ text: errorText(x), code: x instanceof ApiError ? x.code ?? "" : "" }); setBusy(false); return; }
    setBusy(false); await run(async () => { await qc.invalidateQueries({ queryKey: ["tds-tan"] }); });
  };
  const box = (k: keyof typeof v) => ({ className: "input", name: k, value: v[k], onChange: (e: React.ChangeEvent<HTMLInputElement>) => setV({ ...v, [k]: e.target.value }) });
  return (
    <form className="stack" style={{ gap: 10 }} data-form="receipt" onSubmit={(e) => { e.preventDefault(); save(false); }}>
      {file ? <div className="row wrap"><b>{file.name}</b><button type="button" className="link-btn small" onClick={() => { setFile(null); setRead(null); }}>Another file</button></div>
        : <FileDrop label="Choose the acknowledgement" hint="The PDF the portal gives after the submission. Its numbers are read from it." accept=".pdf" busy={busyHere} onFiles={take} />}
      {read && <div className={`small ${read.why || !read.found.token_no ? "minus" : "muted"}`}>{read.why || (read.found.token_no ? `Read from the file${read.form ? `: Form ${read.form}${read.quarter ? `, Q${read.quarter}` : ""} ${read.fy}` : ""}. Compare it with the PDF, then save.` : "The numbers could not be read. Type them from the PDF.")}</div>}
      <div className="row wrap ends"><label className="field"><span>Token number (RRR), 15 digits</span><input {...box("token_no")} required inputMode="numeric" maxLength={15} /></label>
        <label className="field"><span>Acknowledgement number</span><input {...box("ack_no")} maxLength={40} /></label>
        <label className="field"><span>Filed on</span><input {...box("filed_on")} type="date" required max={today()} /></label>
        <button className="btn primary" disabled={busy || busyHere}>Save and lock the return</button></div>
      {error && <div className="alert err" role="alert" data-code={error.code}>{error.text}{error.code === "maybe_other_receipt" && <> <button type="button" className="btn sm" disabled={busyHere} onClick={() => save(true)}>It is the right one, save it</button></>}</div>}
    </form>
  );
}

function Elsewhere({ d, ret, busy, run }: { d: FilingPage; ret: number; busy: boolean; run: Run }) {
  return (
    <details className="card" data-part="elsewhere"><summary>This return was filed already, without CA Mitra</summary>
      <div className="stack" style={{ marginTop: 10 }}><p className="muted small">Then only its token number and its date are entered here. The return is locked with what it contains now, so first compare it with what was filed.</p>
        <TakeReceipt ret={ret} known={d.token_known} elsewhere busy={busy} run={run} /></div></details>
  );
}

/** What the department says about it, by hand or from the list of TRACES, and how it went so far. */
function Said({ d, ret, busy, run }: { d: FilingPage; ret: number; busy: boolean; run: Run }) {
  const nav = useNavigate(), traces = d.links.TRACES, [picked, setPicked] = useState("");
  const enter = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const box = e.currentTarget, f = new FormData(box), v = (k: string) => String(f.get(k) ?? "");
    run(() => filing.status(ret, { status: v("status"), on: v("on"), note: v("note") })).then((ok) => { if (ok) { box.reset(); setPicked(""); } });
  };
  return (
    <section className="card stack" data-part="status">
      <div className="row wrap"><h3>What the department says</h3><span className="grow" />{d.look_on && <span className={d.look_now ? "badge warn" : "muted small"} data-look={d.look_now}>{d.look_now ? "Look at TRACES now" : `Look at TRACES from ${dmy(d.look_on)}`}</span>}
        {traces && <a className="btn sm" href={traces.url} target="_blank" rel="noreferrer">Open TRACES</a>}<Link className="btn sm" to={`/tds/status`}>All filed returns</Link></div>
      {d.again && d.can.PREPARE && <div className="alert err row wrap"><span className="grow">It was rejected, so for the department it was never filed. Put it right and file it again.</span><button className="btn sm" disabled={busy} onClick={() => run(async () => { nav(`/tds/returns/${(await filing.again(ret)).id}?tab=file`); })}>Begin again from this return</button></div>}
      {d.can.PREPARE && <form className="row wrap ends" data-form="status" onSubmit={enter}>
        <label className="field"><span>TRACES says</span><select className="select" name="status" required value={picked} onChange={(e) => setPicked(e.target.value)}><option value="" disabled>Choose</option>{d.said.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}</select></label>
        <label className="field"><span>Since</span><input className="input" type="date" name="on" max={today()} min={d.filed_on ?? undefined} /></label>
        <label className="field grow"><span>{picked === "REJECTED" ? "The reason, as the portal gives it" : "Remark"}</span><input className="input" name="note" maxLength={400} required={picked === "REJECTED"} /></label>
        <button className="btn" disabled={busy}>Save</button></form>}
      <div className="grid-scroll"><table className="list tight" data-history><thead><tr><th>Status</th><th>Since</th><th>Remark</th><th>Entered</th></tr></thead><tbody>{d.events.map((e, i) => <tr key={i}><td className="nowrap">{e.label}</td><td className="nowrap">{e.on && dmy(e.on)}</td><td>{e.note}</td><td className="muted small nowrap">{dmyTime(e.at)}{e.by && `, ${e.by}`}</td></tr>)}</tbody></table></div>
    </section>
  );
}

/** The beginning of a correction: only from the consolidated file, because that is what the department has. aim: where to go in it. */
export function StartCorrection({ ret, onStarted, onCancel }: { ret: number; onStarted: (id: number) => void; onCancel?: () => void }) {
  const [file, setFile] = useState<File | null>(null), [password, setPassword] = useState(""), [error, setError] = useState<{ text: string; code: string } | null>(null), [busy, setBusy] = useState(false);
  const start = async (f: File, go_on = false) => {
    setFile(f); setBusy(true); setError(null);
    try { onStarted((await filing.correct(ret, f, { password, go_on })).id); } catch (x) { setError({ text: errorText(x), code: x instanceof ApiError ? x.code ?? "" : "" }); } finally { setBusy(false); }
  };
  return (
    <div className="stack" style={{ gap: 10 }} data-form="correct">
      <FileDrop label={file ? "Choose another file" : "Choose the consolidated file"} hint="The latest one from TRACES for this quarter (.tds, or the ZIP as it comes)." accept=".tds,.zip,.txt" busy={busy} onFiles={([f]) => { setPassword(""); start(f); }} />
      {error && <div className={`alert ${error.code === "password" ? "info" : "err"}`} role="alert" data-code={error.code}>{error.text}
        {error.code === "other_token" && file && <> <button type="button" className="btn sm" disabled={busy} onClick={() => start(file, true)}>Go on with this file</button></>}</div>}
      {error?.code === "password" && file && <form className="row wrap ends" onSubmit={(e) => { e.preventDefault(); start(file); }}>
        <label className="field"><span>Password of the ZIP</span><input className="input" name="password" value={password} required autoFocus autoComplete="off" onChange={(e) => setPassword(e.target.value)} /></label><button className="btn primary" disabled={busy}>Open it</button>
        <span className="muted small">It is used once and not kept.</span></form>}
      {onCancel && <div><button type="button" className="btn" onClick={onCancel}>Cancel</button></div>}
    </div>
  );
}

function Correct({ d, head }: { d: FilingPage; head: Header }) {
  const nav = useNavigate(), qc = useQueryClient(), [open, setOpen] = useState(false);
  const last = head.chain[head.chain.length - 1];
  return (
    <section className="card stack" data-part="correct">
      <div className="row wrap"><h3>Correct this return</h3><span className="grow" />{d.limit?.text && <span className={`small ${d.limit.over ? "minus" : "muted"}`}>{d.limit.text}</span>}</div>
      {!d.correct && last.id !== d.id ? <p>{last.label} follows this one. <Link to={`/tds/returns/${last.id}?tab=${last.locked ? "filing" : "changes"}`}>Open it</Link></p>
        : d.no_correction ? <p>{d.no_correction}</p>
          : !d.can.PREPARE ? <p className="muted small">Your role may not begin a correction.</p>
            : open ? <StartCorrection ret={d.id} onCancel={() => setOpen(false)} onStarted={(id) => { qc.invalidateQueries({ queryKey: ["tds-return", d.id] }); nav(`/tds/returns/${id}?tab=changes`); }} />
              : <div className="row wrap"><button className="btn" onClick={() => setOpen(true)}>Start a correction</button><span className="muted small">It starts from the latest consolidated file. If you do not have it, ask for it above, on TRACES.</span></div>}
    </section>
  );
}
