// The certificates of one filed return. TRACES makes them; here they are asked for, taken in, signed and given to the payees. For a salary the
// employer adds Part B. A person signs with their own DSC program, and a person confirms the list before anything is sent.
import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ApiError } from "../api";
import { dmy, dmyTime, errorText, inr, today } from "../format";
import { tds, told } from "../tdsApi";
import type { Header } from "../tdsApi";
import { certs } from "../tdsCertsApi";
import type { CertLine, CertPage, CertState, Found, FoundAction, FoundFile } from "../tdsCertsApi";
import { EmptyRow } from "./PageHead";
import TdsCertSend from "./TdsCertSend";
import { Failed, useRun } from "./TdsFiling";
import { FileDrop } from "./TdsImportBits";
import TdsRequests from "./TdsRequests";

type Run = (step: () => Promise<unknown>) => Promise<boolean>;
const TONE: Record<CertState, string> = { NEEDED: "", REQUESTED: "warn", READY: "teal", DOWNLOADED: "indigo", SIGNED: "indigo", SENT: "ok", NO_PAN: "err" };
const WRONG = "WRONG";

export default function TdsCertificates({ head }: { head: Header }) {
  const ret = head.id, q = useQuery({ queryKey: ["tds-return", ret, "certificates"], queryFn: () => certs.page(ret), staleTime: 0 });
  const { busy, error, setError, run } = useRun(ret);
  const d = q.data;
  if (q.error) return <div className="alert err">{errorText(q.error)}</div>;
  if (!d) return <div className="muted">Looking for the certificates…</div>;
  if (d.why) return <section className="card"><p>{d.why}</p></section>;
  const none = !d.lines.length;
  return (
    <div className="stack tds-certs" data-certificates={d.needed}>
      <Failed error={error} />
      <section className="card stack">
        <div className="row wrap"><h3>Form {d.form}, {d.salary ? `for ${head.fy}` : `Q${head.quarter} ${head.fy}`}</h3><span className="grow" />{d.links.TRACES && <a className="btn" href={d.links.TRACES.url} target="_blank" rel="noreferrer">Open TRACES</a>}</div>
        {none ? <p>{told(head, "No tax was deducted in this return, so nobody gets a certificate.")}</p> : <dl className="file-totals">
          <div><dt>To give</dt><dd data-needed>{d.needed}</dd></div><div><dt>Given</dt><dd>{d.counts.SENT ?? 0}</dd></div>
          {d.due && <div className={d.overdue ? "minus" : ""}><dt>Last day</dt><dd>{dmy(d.due)}</dd></div>}{d.overdue > 0 && <div className="minus"><dt>Overdue</dt><dd data-overdue>{d.overdue}</dd></div>}</dl>}
        {d.correction && <p className="muted small">{d.correction} counts here. Ask TRACES again for the payees it changed.</p>}
        {!none && d.not_processed && <p className="muted small">TRACES gives certificates only after it has processed the return. It is not marked as processed here yet.</p>}
      </section>
      {!none && <><TdsRequests d={d} head={head} busy={busy} run={run} what="certificates" />
        {d.can.PREPARE && <Bring d={d} run={run} />}
        <Lines d={d} busy={busy} run={run} onFail={(x) => setError({ text: errorText(x), code: "" })} /></>}
    </div>
  );
}

// ---------------------------------------------------------------- taking them in

const DOES: Record<FoundAction, [string, string, string]> = {
  new: ["Will be filed", "Filed", "ok"], again: ["Replaces the one here", "Replaced", "indigo"], same: ["Is here already", "Is here already", ""], doubt: ["Look at it", "Look at it", "warn"], nobody: ["No such payee", "Left out", "err"], bad: ["Not taken", "Left out", "err"],
};
const matched = (m: Record<string, number>) => Object.entries(m).map(([k, n]) => `${n} ${k}`).join(", ");

function Bring({ d, run }: { d: CertPage; run: Run }) {
  const [files, setFiles] = useState<File[]>([]), [got, setGot] = useState<Found | null>(null), [password, setPassword] = useState(""), [asks, setAsks] = useState(false), [doubts, setDoubts] = useState(false), [busy, setBusy] = useState(false), [error, setError] = useState("");
  const look = async (f: File[], word: string) => {
    setBusy(true); setError(""); setGot(null); setDoubts(false); setFiles(f);
    try { setGot(await certs.look(d.id, f, word)); setAsks(false); } catch (x) { if (x instanceof ApiError && x.code === "password") setAsks(true); setError(x instanceof ApiError && x.code === "password" && !word ? "" : errorText(x)); } finally { setBusy(false); }
  };
  const save = async () => { setBusy(true); setError(""); let done: Found | null = null, why = ""; await run(async () => { try { done = await certs.save(d.id, files, password, doubts); } catch (x) { why = errorText(x); } }); if (done) setGot(done); setError(why); setBusy(false); };
  const n = got ? got.count.new + got.count.again + (doubts ? got.count.doubt : 0) : 0, left = got ? got.count.nobody + got.count.bad : 0;
  const line = (x: FoundFile, i: number) => <tr key={i} data-action={x.action}><td>{x.name}</td><td>{x.payee_name}<div className="muted small">{x.pan}</div></td><td>{x.number}{x.parts && <div className="muted small">Part {x.parts.split("").join(" and ")}</div>}</td><td className="num">{x.tax === null ? "" : inr(x.tax)}</td>
    <td>{x.signed ? "Yes" : ""}</td><td className={x.matching.U || x.matching.O ? "minus" : ""}>{matched(x.matching)}</td><td><span className={`badge ${DOES[x.action][2]}`}>{DOES[x.action][got?.saved ? 1 : 0]}</span>{x.why && <div className="small">{x.why}</div>}</td></tr>;
  return (
    <section className="card stack" data-part="bring">
      <h3>Take them in</h3>
      <FileDrop label="Choose the certificates" hint={`The PDFs made with the PDF tool of TRACES, or a ZIP of them, and later the signed ones. Whose each one is, is read in the file, not in its name.`} accept=".pdf,.zip" busy={busy} onFiles={(f) => look(f, password)} />
      {asks && <form className="row wrap ends" data-form="password" onSubmit={(e) => { e.preventDefault(); look(files, password); }}><label className="field"><span>Password of the ZIP</span><input className="input" type="password" autoComplete="off" autoFocus value={password} onChange={(e) => setPassword(e.target.value)} /></label>
        <button className="btn primary" disabled={busy || !password}>Open it</button><span className="muted small">TRACES says on its page how it is made up. It is not kept.</span></form>}
      {error && <div className="alert err" role="alert">{error}</div>}
      {got && <>
        <div className={`alert ${got.saved ? "ok" : "info"}`} data-saved={got.saved}>{got.saved ? `${got.count.new + got.count.again === 1 ? "1 certificate" : `${got.count.new + got.count.again} certificates`} filed${left ? `, ${left} left out` : ""}.` : `${got.files.length} ${got.files.length === 1 ? "certificate" : "certificates"} read. Nothing is saved yet.`}</div>
        <div className="grid-scroll"><table className="list tight"><thead><tr><th>File</th><th>Payee</th><th>Number</th><th className="num">Tax</th><th>Signed</th><th title="F final, U unmatched, P provisional, O overbooked">Challans</th><th>What happens</th></tr></thead><tbody>{got.files.map(line)}</tbody></table></div>
        {got.missing.length > 0 && <div className="small" data-missing={got.missing.length}><b>Without a certificate:</b> {got.missing.slice(0, 12).join(", ")}{got.missing.length > 12 && ` and ${got.missing.length - 12} more`}.</div>}
        {!got.saved && <div className="row wrap">{got.count.doubt > 0 && <label className="row small"><input type="checkbox" checked={doubts} onChange={(e) => setDoubts(e.target.checked)} /> I looked at the doubtful {got.count.doubt === 1 ? "one" : got.count.doubt}. Take {got.count.doubt === 1 ? "it" : "them"} too</label>}
          <button className="btn primary" disabled={busy || !n} onClick={save}>{n ? `File ${n} ${n === 1 ? "certificate" : "certificates"}` : "Nothing to file"}</button><button className="btn" disabled={busy} onClick={() => { setGot(null); setFiles([]); }}>Cancel</button></div>}
      </>}
    </section>
  );
}

// ---------------------------------------------------------------- the payees

function Lines({ d, busy, run, onFail }: { d: CertPage; busy: boolean; run: Run; onFail: (x: unknown) => void }) {
  const [show, setShow] = useState(""), [ticked, setTicked] = useState<ReadonlySet<number>>(new Set()), [sending, setSending] = useState<number[] | null>(null), [giving, setGiving] = useState(false), [taking, setTaking] = useState(false);
  const wrong = (x: CertLine) => x.notes.some((n) => n.level === "error"), lines = useMemo(() => d.lines.filter((x) => !show || (show === WRONG ? wrong(x) : x.state === show)), [d.lines, show]);
  const chips = [["", "All", d.lines.length], ...d.states.map((s) => [s.value, s.label, d.counts[s.value] ?? 0]), ["NO_PAN", "No PAN", d.counts.NO_PAN ?? 0], [WRONG, "To look at", d.lines.filter(wrong).length]] as [string, string, number][];
  const can = (x: CertLine) => x.state !== "NO_PAN", chosen = lines.filter((x) => ticked.has(x.id) && can(x)), of = chosen.length ? chosen : lines, one = (n: number) => (n === 1 ? "certificate" : "certificates");
  const toSign = of.filter((x) => x.state === "DOWNLOADED"), toSend = of.filter((x) => x.state === "SIGNED" || (chosen.length > 0 && x.state === "SENT")), all = lines.filter(can);
  const tick = (ids: number[], on: boolean) => setTicked((old) => { const next = new Set(old); ids.forEach((i) => (on ? next.add(i) : next.delete(i))); return next; });
  const sign = async () => { setTaking(true); try { await certs.toSign(d.id, toSign.map((x) => x.id)); } catch (x) { onFail(x); } finally { setTaking(false); } };
  return (
    <section className="card stack" data-part="payees">
      <div className="row wrap filter-chips" role="group" aria-label="Show">{chips.filter(([k, , n]) => !k || n || k === show).map(([k, label, n]) => <button key={k} className={`chip-btn${k === show ? " on" : ""}${k === WRONG || k === "NO_PAN" ? " bad" : ""}`} aria-pressed={k === show} data-show={k} onClick={() => setShow(k)}>{label}<span className="count">{n}</span></button>)}</div>
      <div className="row wrap" data-part="actions"><span className="muted small">{chosen.length ? `${chosen.length} ticked` : "Nothing ticked: a button means all that are shown"}</span><span className="grow" />
        {d.can.PREPARE && <button className="btn" disabled={busy || taking || !toSign.length || !d.can.PAN} title={d.can.PAN ? "A ZIP with the PDFs. Sign them with your own DSC program, and bring them back" : "Your role may not take out files with full PANs"} onClick={sign}>{taking ? "Putting them together…" : `Take out to sign${toSign.length ? ` (${toSign.length})` : ""}`}</button>}
        {d.can.SEND && <button className="btn" disabled={busy || !chosen.length} title={chosen.length ? undefined : "First tick the payees"} aria-expanded={giving} onClick={() => setGiving(!giving)}>Given in another way…</button>}
        {d.can.SEND && <button className="btn primary" disabled={busy || !toSend.length} title={toSend.length ? undefined : "Only signed certificates are sent"} onClick={() => setSending(toSend.map((x) => x.id))}>Send by e-mail{toSend.length ? ` (${toSend.length})` : ""}…</button>}</div>
      {!d.can.SEND && <p className="muted small">Sending is for those with the right to send certificates.</p>}
      {giving && chosen.length > 0 && <form className="row wrap ends" data-form="given" onSubmit={async (e) => { e.preventDefault(); const f = new FormData(e.currentTarget); if (await run(() => certs.given(d.id, chosen.map((x) => x.id), String(f.get("how")), String(f.get("on"))))) { setGiving(false); setTicked(new Set()); } }}>
        <label className="field grow"><span>How they were given</span><input className="input" name="how" required maxLength={180} autoFocus placeholder="On paper, signed" /></label><label className="field"><span>On</span><input className="input" type="date" name="on" required defaultValue={today()} max={today()} /></label>
        <button className="btn primary" disabled={busy}>Note {chosen.length} {one(chosen.length)} as given</button><button type="button" className="btn" onClick={() => setGiving(false)}>Cancel</button></form>}
      <div className="table-wrap"><table className="list cert-table"><thead><tr><th className="pick"><input type="checkbox" aria-label="Tick all" disabled={!all.length} checked={all.length > 0 && all.every((x) => ticked.has(x.id))} onChange={(e) => tick(all.map((x) => x.id), e.target.checked)} /></th>
        <th>{d.salary ? "Employee" : "Payee"}</th><th className="num">Tax</th><th>Certificate</th>{d.salary && <th>Part B</th>}<th>E-mail</th><th>Given</th><th /></tr></thead>
        <tbody>{lines.map((x) => <Payee key={x.id} x={x} d={d} busy={busy} run={run} onFail={onFail} ticked={ticked.has(x.id)} onTick={(on) => tick([x.id], on)} />)}{!lines.length && <EmptyRow span={d.salary ? 8 : 7} title="Nobody here">Choose another group above.</EmptyRow>}</tbody></table></div>
      {sending && <TdsCertSend ret={d.id} ids={sending} onClose={(sent) => { setSending(null); if (sent) { setTicked(new Set()); void run(async () => undefined); } }} />}
    </section>
  );
}

function Payee({ x, d, busy, run, onFail, ticked, onTick }: { x: CertLine; d: CertPage; busy: boolean; run: Run; onFail: (x: unknown) => void; ticked: boolean; onTick: (on: boolean) => void }) {
  const here = x.file !== null || x.part_b_file !== null, last = x.sendings[0], open = (id: number) => tds.file(id).catch(onFail);
  const challans = matched(x.matching);
  return (
    <tr data-payee={x.id} data-state={x.state}><td className="pick"><input type="checkbox" aria-label={`Tick ${x.name}`} disabled={x.state === "NO_PAN"} checked={ticked && x.state !== "NO_PAN"} onChange={(e) => onTick(e.target.checked)} /></td>
      <td className="lead">{x.name}<div className="muted small">{x.pan || "no PAN"}</div>{x.notes.map((n, i) => <div key={i} className={`small${n.level === "error" ? " minus" : ""}`}>{n.text}</div>)}</td>
      <td className="num">{inr(x.tax)}</td>
      <td><span className={`badge ${TONE[x.state]}`}>{x.label}</span>{x.number && <div className="muted small">No. {x.number}</div>}{challans && <div className={`small ${x.matching.U || x.matching.O ? "minus" : "muted"}`} title="How TRACES matched the challans: F final, U unmatched, P provisional, O overbooked">Challans {challans}</div>}</td>
      {d.salary && <td>{x.part_b && <><span className={`badge ${x.part_b.state === "SIGNED" ? "ok" : x.part_b.state === "NONE" ? "err" : ""}`}>{x.part_b.label}</span>{x.part_b.why && <div className="small">{x.part_b.why}</div>}{x.part_b.state === "DRAFT" && !x.part_b_file && <div><button className="link-btn small" disabled={!d.can.PAN} onClick={() => certs.draft(d.id, x.id).catch(onFail)}>Look at the draft</button></div>}</>}</td>}
      <td>{x.state === "NO_PAN" ? "" : d.can.PREPARE ? <Address key={x.email} x={x} busy={busy} run={run} /> : x.email}</td>
      <td className="small">{x.state === "SENT" && <>{x.sent_on && dmy(x.sent_on)}<div className="muted break">{x.sent_to}</div></>}{last && (x.sendings.length > 1 || last.state !== "SENT") && <details><summary>{last.state === "FAILED" ? <span className="minus">Not sent</span> : `${x.sendings.length} times`}</summary>
        <ul className="tight">{x.sendings.map((s, i) => <li key={i}>{dmyTime(s.at)}, {s.by}: {s.way.toLowerCase()}, {s.to}. {s.error || s.label}</li>)}</ul></details>}</td>
      <td className="acts">{x.file !== null && <button className="btn sm" disabled={!d.can.PAN} onClick={() => open(x.file!)}>Open</button>}{x.part_b_file !== null && <button className="btn sm" disabled={!d.can.PAN} onClick={() => open(x.part_b_file!)}>Open Part B</button>}
        {here && x.state !== "SENT" && d.can.PREPARE && <button className="btn sm" disabled={busy} title="It was filed wrongly. The file stays among the files of the return" onClick={() => { if (window.confirm(`Remove the certificate of ${x.name} from this list?`)) void run(() => certs.remove(d.id, x.id)); }}>Remove</button>}
        {x.state === "SENT" && last?.way !== "By e-mail" && d.can.SEND && <button className="btn sm" disabled={busy} onClick={() => run(() => certs.notGiven(d.id, x.id))}>Not given after all</button>}</td></tr>
  );
}

/** The address of the payee, where it is missing or wrong. It is saved with the payee. */
function Address({ x, busy, run }: { x: CertLine; busy: boolean; run: Run }) {
  const [v, setV] = useState(x.email);
  return <form className="row address" onSubmit={(e) => { e.preventDefault(); void run(() => tds.changePayee(x.id, { email: v.trim() })); }}><input className="input" type="email" aria-label={`E-mail of ${x.name}`} value={v} maxLength={75} placeholder="not entered" onChange={(e) => setV(e.target.value)} />{v.trim() !== x.email && <button className="btn sm" disabled={busy}>Save</button>}</form>;
}
