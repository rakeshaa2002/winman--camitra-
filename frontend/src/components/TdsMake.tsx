// The return file: what the official format asks beside the return, the totals to look at, the file itself, and what the official
// checking utility (FVU) said about it. Nothing is sent from here: a person takes the checked file to the portal.
import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "../api";
import { dmy, dmyTime, errorText, inr } from "../format";
import { tds, told } from "../tdsApi";
import type { Header, Screen } from "../tdsApi";
import { out } from "../tdsFileApi";
import type { FileTotals, FileWindow, Make, OpenChallan } from "../tdsFileApi";
import TdsDraft from "./TdsDraft";

type Go = (screen: Screen, row: number | null, field: string) => void;
const TONE: Record<Make["state"], string> = { RUNNING: "indigo", BY_HAND: "warn", WRONG: "err", GOOD: "ok", FAILED: "err" };
const money = (v: string) => inr(v) || "0", some = (v: string) => Number(v) !== 0;
const NEW = "new";

export default function TdsMake({ head, onGo, onList }: { head: Header; onGo: Go; onList: () => void }) {
  const ret = head.id, qc = useQueryClient();
  const q = useQuery({ queryKey: ["tds-return", ret, "file"], queryFn: () => out.window(ret), staleTime: 0 });
  const [error, setError] = useState<{ text: string; code: string; open: OpenChallan[] } | null>(null), [busy, setBusy] = useState(false);
  const d = q.data, last = d?.makes[0];
  const refresh = () => qc.invalidateQueries({ queryKey: ["tds-return", ret] });
  const fail = (x: unknown) => setError({ text: errorText(x), code: x instanceof ApiError ? x.code ?? "" : "", open: x instanceof ApiError && Array.isArray(x.body.open) ? (x.body.open as OpenChallan[]) : [] });
  const work = async (step: () => Promise<unknown>) => { setBusy(true); setError(null); try { await step(); await refresh(); } catch (x) { fail(x); } finally { setBusy(false); } };
  // While the utility is at work, look every second and a half; then everything that hangs on the return is read again.
  const running = last?.state === "RUNNING" ? last.id : 0;
  useEffect(() => {
    if (!running) return;
    const t = setInterval(async () => { try { if ((await out.one(running)).state !== "RUNNING") { clearInterval(t); await refresh(); } } catch (x) { clearInterval(t); fail(x); } }, 1500);
    return () => clearInterval(t);
  }, [running]); // eslint-disable-line react-hooks/exhaustive-deps
  if (q.error) return <div className="alert err">{errorText(q.error)}</div>;
  if (!d) return <div className="muted">Looking at the return…</div>;
  const can = head.can.PREPARE && !head.locked && head.status !== "READY";
  const get = (id: number) => tds.file(id).catch(fail);
  return (
    <div className="stack tds-file">
      <TdsDraft head={head} />
      {error && error.code !== "unused" && <div ref={(el) => el?.scrollIntoView({ block: "nearest" })} className="alert err" role="alert" data-code={error.code}>{error.text}
        {(error.code === "errors" || error.code === "warnings") && <> <button className="link-btn" onClick={onList}>Show the list</button></>}</div>}
      {d.nil ? <section className="card stack" data-part="nil"><h3>Declared nil</h3><div>{d.nil_reason}</div><p className="muted small">No return file is made for this quarter. Declare it on the portal, so that no reminder follows: {d.links.TRACES && <a href={d.links.TRACES.url} target="_blank" rel="noopener noreferrer">open {d.links.TRACES.label}</a>}.</p>
        {can && <div><button className="btn" disabled={busy} onClick={() => work(() => out.notNil(ret))}>Take the declaration back</button></div>}</section>
        : <>
          <Questions key={`${ret}|${d.answers.earlier_token}|${d.csi[0]?.id ?? ""}`} d={d} head={head} can={can} busy={busy || !!running} unused={error?.code === "unused" ? error.open : null} onGo={onGo} onMake={(data, csi) => work(() => out.make(ret, data, csi))} />
          {last && <Outcome m={last} d={d} can={can} busy={busy} onGo={onGo} onGet={get} onResults={(files) => work(() => out.results(last.id, files))} />}
          {d.makes.length > 1 && <details className="card"><summary>Made earlier ({d.makes.length - 1})</summary><table className="list tight"><tbody>{d.makes.slice(1).map((m) => <tr key={m.id}><td className="nowrap">{dmyTime(m.at)}</td><td>{m.by}</td><td><span className={`badge ${TONE[m.state]}`}>{m.state_label}</span></td><td><Files m={m} can={head.can.PAN} onGet={get} /></td></tr>)}</tbody></table></details>}
          {can && !head.totals.rows && !d.totals?.salaries && !head.number && <Nil d={d} head={head} busy={busy} onNil={(reason, note) => work(() => out.nil(ret, reason, note))} />}
        </>}
    </div>
  );
}

const Totals = ({ t, head }: { t: FileTotals; head: Header }) => (
  <dl className="file-totals" data-totals>{([["Challans", String(t.challans)], ["Rows", String(t.rows)], ...(t.salaries ? [["Salaries", String(t.salaries)]] : []), ["Amount paid", money(t.amount)], [told(head, "Tax deducted"), money(t.deducted)], ["Tax deposited", money(t.deposited)],
    ...(some(t.interest) ? [["Interest", money(t.interest)]] : []), ...(some(t.fee) ? [["Fee", money(t.fee)]] : []), ...(some(t.elsewhere) ? [["Used in other returns", money(t.elsewhere)]] : []), ["Not used", money(t.unused)]] as [string, string][])
    .map(([k, v]) => <div key={k} className={k === "Not used" && some(t.unused) ? "minus" : ""}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
);

function Questions({ d, head, can, busy, unused, onGo, onMake }: { d: FileWindow; head: Header; can: boolean; busy: boolean; unused: OpenChallan[] | null; onGo: Go; onMake: (data: Record<string, string>, csi: File | null) => void }) {
  const [earlier, setEarlier] = useState(d.answers.earlier_filed), [token, setToken] = useState(d.answers.earlier_token);
  const [kept, setKept] = useState(d.csi[0] ? String(d.csi[0].id) : NEW), [csi, setCsi] = useState<File | null>(null);
  const [interest, setInterest] = useState(false), [check, setCheck] = useState(false);
  const make = (go_on: boolean) => onMake({ earlier_filed: earlier, earlier_token: earlier === "Y" ? token : "", csi_file: kept === NEW ? "" : kept, with_interest: interest ? "1" : "", with_check: check ? "1" : "", go_on: go_on ? "1" : "" }, kept === NEW ? csi : null);
  if (d.cannot) return <section className="card stack" data-part="make"><h3>Return file, Form {d.form}</h3><div className="alert info">{d.cannot}</div><div><button className="btn primary" disabled>{d.released ? "Make the return file" : d.not_released}</button></div></section>;
  return (
    <section className="card stack" data-part="make">
      <div className="row wrap"><h3>Return file, Form {d.form}</h3><span className="grow" /><span className="muted small">Official format {d.layout}, checking utility FVU {d.checker}</span></div>
      {d.correction && <div data-correction={d.correction.types.map((t) => t.type).join(",")}>{d.correction.types.length > 0 && <>A correction of type {d.correction.types.map((t) => `${t.type} (${t.label})`).join(", ")}. </>}It starts from the consolidated file {d.correction.conso.name}. Only what was changed is in it.</div>}
      {d.totals && <Totals t={d.totals} head={head} />}
      {d.notes.map((n) => <div key={n} className="muted small">{n}</div>)}
      {can && <form className="stack" onSubmit={(e) => { e.preventDefault(); make(false); }}>
        {!d.correction && <fieldset className="ask"><legend>Was a regular return in Form {d.form} filed for an earlier quarter?</legend>
          <label><input type="radio" name="earlier" required checked={earlier === "Y"} onChange={() => setEarlier("Y")} />Yes</label><label><input type="radio" name="earlier" checked={earlier === "N"} onChange={() => setEarlier("N")} />No, this is the first</label>
          {earlier === "Y" && <label className="field"><span>Token number of the last one that was accepted{d.answers.from && token === d.answers.earlier_token && `, from ${d.answers.from}`}</span><input className="input" name="token" required inputMode="numeric" maxLength={20} value={token} onChange={(e) => setToken(e.target.value)} placeholder="15 digits" /></label>}</fieldset>}
        {d.needs_csi && <fieldset className="ask"><legend>Challan file of the bank (CSI)</legend>
          {d.csi.length > 0 && <label className="field"><span>File</span><select className="select" aria-label="Challan file" value={kept} onChange={(e) => setKept(e.target.value)}>{d.csi.map((f) => <option key={f.id} value={f.id}>{f.name}, added {dmyTime(f.at)}</option>)}<option value={NEW}>Another file…</option></select></label>}
          {kept === NEW && <label className="field"><span>{d.csi.length ? "Another file" : "File from the portal"}</span><input className="input" type="file" name="csi" accept=".csi,.txt" onChange={(e) => setCsi(e.target.files?.[0] ?? null)} /></label>}
          <span className="muted small">The utility compares the challans with it. On the portal: e-Pay Tax, Payment History, Challan Status Inquiry file.</span></fieldset>}
        <div className="row wrap"><label className="row small nowrap"><input type="checkbox" checked={interest} onChange={(e) => setInterest(e.target.checked)} />Also the interest report</label><label className="row small nowrap"><input type="checkbox" checked={check} onChange={(e) => setCheck(e.target.checked)} />{told(head, "Also the report of short deductions")}</label></div>
        {unused && <div className="alert warn stack" data-unused><div role="alert"><b>{told(head, "More was deposited than was deducted.")}</b> {told(head, "These challans are not used up. Is a deduction missing, or does it belong to another challan?")}</div>
          <table className="list tight"><thead><tr><th>Date</th><th>BSR code</th><th>Serial no.</th><th className="num">Deposited</th><th className="num">Used</th><th className="num">Not used</th><th /></tr></thead><tbody>{unused.map((c) => <tr key={c.id}><td>{dmy(c.date)}</td><td>{c.bsr}</td><td>{c.serial_no}</td><td className="num">{money(c.deposited)}</td><td className="num">{money(c.used)}</td><td className="num"><b>{money(c.balance)}</b></td><td className="acts"><button type="button" className="btn sm" onClick={() => onGo("challans", c.id, "tax")}>Open</button></td></tr>)}</tbody></table>
          <div><button type="button" className="btn" disabled={busy} onClick={() => make(true)}>Continue: the return is right as it is</button></div></div>}
        <div className="row"><button className="btn primary" disabled={busy}>{busy ? "Working…" : "Make the return file"}</button>{d.checker_missing && <span className="muted small">{d.checker_missing}</span>}</div>
      </form>}
    </section>
  );
}

const Files = ({ m, can, onGet }: { m: Make; can: boolean; onGet: (id: number) => void }) => (
  <div className="row wrap file-row">{m.files.map((f) => <button key={f.id} className="btn sm" data-kind={f.kind} disabled={!can} title={can ? `${f.name}${f.note ? `, ${f.note}` : ""}` : "Your role may not see full PANs"} onClick={() => onGet(f.id)}>{f.kind_label}</button>)}</div>
);

/** The last go: what the utility said, and the files that belong together. */
function Outcome({ m, d, can, busy, onGo, onGet, onResults }: { m: Make; d: FileWindow; can: boolean; busy: boolean; onGo: Go; onGet: (id: number) => void; onResults: (files: File[]) => void }) {
  const [files, setFiles] = useState<File[]>([]);
  const by_hand = can && m.state !== "RUNNING" && m.state !== "GOOD";
  return (
    <section className="card stack" data-part="outcome" data-state={m.state}>
      <div className="row wrap"><h3>The file of {dmyTime(m.at)}</h3><span className={`badge ${TONE[m.state]}`}>{m.state_label}</span><span className="grow" /><span className="muted small">{m.by}</span></div>
      {m.state === "RUNNING" && <div className="job-line" role="status"><span>The official utility (FVU {m.checker}) is checking the file…</span><progress aria-label="Being checked" /></div>}
      {m.said && m.state !== "RUNNING" && <div className={m.state === "GOOD" ? "" : "small"}>{m.said}</div>}
      {m.current === false && m.state !== "RUNNING" && <div className="alert warn">The return has changed since this file was made. Make it again before it is filed.</div>}
      {m.errors.length > 0 && <div className="grid-scroll"><table className="list tight"><thead><tr><th>Where</th><th>Field</th><th>What the utility says</th><th className="num">Line</th><th /></tr></thead><tbody>{m.errors.map((e, i) => <tr key={i} data-fvu={e.code}><td>{e.where}</td><td>{e.field}</td><td>{e.text} {e.code && <span className="muted small">{e.code}</span>}</td><td className="num">{e.line}</td>
        <td className="acts">{(e.row !== null || e.screen === "deductor") && <button className="btn sm" onClick={() => onGo(e.screen, e.row, "")}>Open</button>}</td></tr>)}</tbody></table></div>}
      <Files m={m} can={d.can.PAN} onGet={onGet} />
      {m.state === "GOOD" && m.current !== false && <p className="muted small">The checked file (.fvu) is the one the portal takes. Uploading, signing and submitting is done there by a person.</p>}
      {by_hand && <form className="row wrap ends" onSubmit={(e) => { e.preventDefault(); onResults(files); }}>
        <label className="field grow"><span>Checked on your own computer? Bring back the .fvu, or the errors (.err), with the control totals and statistics</span><input className="input" type="file" name="results" multiple required onChange={(e) => setFiles([...(e.target.files ?? [])])} /></label>
        <button className="btn" disabled={busy || !files.length}>Take over the results</button></form>}
    </section>
  );
}

function Nil({ d, head, busy, onNil }: { d: FileWindow; head: Header; busy: boolean; onNil: (reason: string, note: string) => void }) {
  return (
    <section className="card stack" data-part="nil"><h3>{told(head, "Nothing deducted in this quarter?")}</h3><p className="muted small">Then no return is filed. The reason is noted here, and the quarter counts as done.</p>
      <form className="row wrap ends" onSubmit={(e) => { e.preventDefault(); const f = new FormData(e.currentTarget); onNil(String(f.get("reason")), String(f.get("note") ?? "")); }}>
        <label className="field"><span>Reason</span><select className="select" name="reason" required defaultValue=""><option value="" disabled>Choose</option>{d.nil_reasons.map((r) => <option key={r.value} value={r.value}>{told(head, r.label)}</option>)}</select></label>
        <label className="field grow"><span>Note</span><input className="input" name="note" maxLength={180} /></label><button className="btn" disabled={busy}>Declare nil</button></form></section>
  );
}
