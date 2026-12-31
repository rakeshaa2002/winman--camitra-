// The windows about the return itself: the e-Return and its files, 'NIL', revised returns, the paper, certificates, checks of PANs and challans.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError } from "../api";
import { dmy, dmyTime, errorText, inr } from "../format";
import { tds, told } from "../tdsApi";
import type { BankFile, PanFile, Screen } from "../tdsApi";
import { out } from "../tdsFileApi";
import { work, type WorkScreen } from "../tdsWorkApi";
import TdsCertificates from "./TdsCertificates";
import TdsChanges from "./TdsChanges";
import { Differs } from "./TdsCheckPanels";
import TdsDefaults from "./TdsDefaults";
import TdsCheck from "./TdsCheck";
import TdsDraft from "./TdsDraft";
import TdsFindings from "./TdsFindings";
import TdsFiling, { StartCorrection } from "./TdsFiling";
import { PayeePanel } from "./TdsPanels";
import { Btn, Frame, Lines, OfReturn, Said, Wrong, useTry, type WinProps } from "./TdsWorkFrame";
import { Ask } from "./TdsWorkFiles";

const TO: Record<Screen, WorkScreen> = { deductor: "deductor", payees: "deductee", challans: "challan", deductions: "deduction", salary: "salary", check: "deductor" };
/** From a panel of the older pages to the cell in the workspace. */
const leads = (p: WinProps) => (screen: Screen, row: number | null) => p.onGo({ screen: TO[screen] }, row === null || screen === "deductor" ? {} : { record: row });

/** G10 and G12: the questions of the official format, the official check, then the files. */
export function EReturn(p: WinProps) {
  const { page, onClose, onOpen } = p, ret = page.ret, qc = useQueryClient(), key = ["tds-return", ret, "file"];
  const q = useQuery({ queryKey: key, queryFn: () => out.window(ret), staleTime: 0, gcTime: 0, retry: false, refetchInterval: (x) => (x.state.data?.makes[0]?.state === "RUNNING" ? 1500 : false) }), d = q.data, last = d?.makes[0];
  const errors = useQuery({ queryKey: ["tds-work-errors", ret, page.errors], queryFn: () => work.errors(p.place), staleTime: 0, gcTime: 0 }).data?.errors.length;
  const [earlier, setEarlier] = useState<string | null>(null), [token, setToken] = useState<string | null>(null), [use, setUse] = useState(true), [kept, setKept] = useState(""), [csi, setCsi] = useState<File | null>(null), [interest, setInterest] = useState(false), [short, setShort] = useState(false);
  const [ask, setAsk] = useState<"" | "errors" | "warnings" | "unused">(""), [show, setShow] = useState(false), [results, setResults] = useState<File[]>([]), [made, setMade] = useState(0), { busy, error, setError, run } = useTry();
  const yes = (earlier ?? d?.answers.earlier_filed ?? "") === "Y", prn = token ?? d?.answers.earlier_token ?? "", running = last?.state === "RUNNING", form = page.form.number;
  const [unused, setUnused] = useState<{ deposited: string; used: string } | null>(null);
  useEffect(() => { if (last && !running) p.onChanged(); }, [last?.id, running]); // eslint-disable-line react-hooks/exhaustive-deps
  const make = (go_on = false) => {
    if (errors) return setAsk("errors");
    setAsk("");
    run(async () => {
      try {
        const m = await out.make(ret, { earlier_filed: yes ? "Y" : "N", earlier_token: yes ? prn : "", csi_file: use && !csi ? kept || String(d?.csi[0]?.id ?? "") : "", with_interest: interest ? "1" : "", with_check: short ? "1" : "", go_on: go_on ? "1" : "" }, use ? csi : null);
        setMade(m.id); await qc.invalidateQueries({ queryKey: key });
      } catch (x) {
        const code = x instanceof ApiError ? x.code : "";
        if (code === "errors") return setAsk("errors");
        if (code === "warnings") return setAsk("warnings");
        if (code === "unused" && x instanceof ApiError) { const open = (x.body.open as { deposited: string; used: string }[]) ?? [], sum = (k: "deposited" | "used") => String(open.reduce((n, c) => n + Number(c[k]), 0)); setUnused({ deposited: sum("deposited"), used: sum("used") }); return setAsk("unused"); }
        throw x;
      }
    });
  };
  const get = (id: number) => { tds.file(id).catch((x) => setError(errorText(x))); };
  const ready = last?.state === "GOOD" && last.current !== false, title = ready && (show || made === last.id) ? "e-Return is ready" : "Generate / validate e-Return";
  const files = last && <table className="tw-tb" style={{ width: "100%" }}><thead><tr><th>File</th><th>What it is</th><th /></tr></thead><tbody>{last.files.map((f) => <tr key={f.id} data-kind={f.kind}><td>{f.name}</td><td>{f.kind_label}</td><td><Btn disabled={!d?.can.PAN} title={d?.can.PAN ? undefined : "Your role may not see full PANs"} onClick={() => get(f.id)}>Save</Btn></td></tr>)}{!last.files.length && <tr><td colSpan={3}>No file yet.</td></tr>}</tbody></table>;
  const more = last && Number(last.totals.deposited) > Number(last.totals.deducted) + Number(last.totals.interest) + Number(last.totals.fee) + Number(last.totals.other || 0);
  const can = page.can.PREPARE && !page.locked;
  if (page.nil) return <NilWindow {...p} />;
  return <>
    <Frame title={title} name="ereturn" width={680} onClose={onClose} foot={ready && title === "e-Return is ready"
      ? <><Btn main onClick={() => onOpen({ kind: "upload" })}>Upload</Btn><Btn aria-pressed={show} onClick={() => setShow(!show)}>View Folder</Btn><Btn onClick={() => onOpen(page.revised ? { kind: "changes" } : { kind: "history" })}>View Changes</Btn><Btn onClick={() => { setMade(0); setShow(false); }}>Make it again</Btn><Btn onClick={() => onOpen({ kind: "help", text: "online filing" })}>Help</Btn><Btn onClick={onClose}>Close</Btn></>
      : <><Btn main disabled={busy || running || !can || !d || !!d.cannot || (yes && !prn)} onClick={() => make()}>Generate / validate e-return</Btn>{last?.files.length ? <Btn aria-pressed={show} onClick={() => setShow(!show)}>View Folder</Btn> : null}<Btn onClick={onClose}>Close</Btn></>}>
      <Wrong text={error || (q.error ? errorText(q.error) : "")} />
      {page.file.demo && <p className="tw-small">Demo client: the file is made and checked here with made-up numbers. It is never to be uploaded.</p>}
      {d && (ready && title === "e-Return is ready" ? <>
        <p><b>The official utility (FVU {last.checker}) found no error.</b> The file with the ending .fvu is the one the portal takes. A person uploads, signs and submits it there.</p>
        {more && <p className="tw-note" data-more>{told(page.form, "More was deposited than was deducted")}: deposited {inr(last.totals.deposited)}, {told(page.form, "deducted")} {inr(last.totals.deducted)}.</p>}{show && files}</>
        : <>
          {d.cannot && <p className="tw-note">{d.cannot}</p>}
          {!d.correction && !page.locked && <><div className="tw-line"><span>Whether '{form}' Original return was filed for any other quarter?</span>{([["N", "No"], ["Y", "Yes"]] as const).map(([v, w]) => <label key={v} className="tw-op"><input type="radio" name="earlier" checked={(earlier ?? d.answers.earlier_filed ?? "") === v} onChange={() => setEarlier(v)} />{w}</label>)}<Q text="Yes, when a regular return in this form was accepted for an earlier quarter, of this or an earlier year. Its number then goes into the file." onSay={p.onSay} /></div>
            {yes && <div className="tw-line"><label htmlFor="tw-prn">PRN of last accepted '{form}' Original return</label><input id="tw-prn" className="tw-fld" inputMode="numeric" maxLength={15} value={prn} placeholder="15 digits" onChange={(e) => setToken(e.target.value)} />{d.answers.from && prn === d.answers.earlier_token && <span className="tw-small">from {d.answers.from}</span>}</div>}</>}
          {d.correction && <p>A correction{d.correction.types.length > 0 && <> of type {d.correction.types.map((t) => `${t.type} (${t.label})`).join(", ")}</>}, made from the consolidated file {d.correction.conso.name}. Only what was changed is in it.</p>}
          {!page.locked && d.needs_csi && <fieldset><legend>Challans</legend><div className="tw-line"><label className="tw-op"><input type="checkbox" checked={use} onChange={(e) => setUse(e.target.checked)} />Use the Challan Input File for the FVU check</label><Q text="The utility compares every challan with this file of the bank (.csi). Download it under Online, Download Challan Input File. Without it the challans are not compared." onSay={p.onSay} /></div>
            {use && <div className="tw-rowf">{d.csi.length > 0 && !csi && <><label htmlFor="tw-kept">Kept here</label><select id="tw-kept" value={kept || String(d.csi[0].id)} onChange={(e) => setKept(e.target.value)}>{d.csi.map((f) => <option key={f.id} value={f.id}>{f.name}, {dmyTime(f.at)}</option>)}</select></>}<label htmlFor="tw-csi">{d.csi.length ? "Another file" : "File"}</label><input id="tw-csi" type="file" accept=".csi,.txt" onChange={(e) => setCsi(e.target.files?.[0] ?? null)} /></div>}</fieldset>}
          {!page.locked && <div className="tw-line"><label className="tw-op"><input type="checkbox" checked={interest} onChange={(e) => setInterest(e.target.checked)} />Interest</label><label className="tw-op"><input type="checkbox" checked={short} onChange={(e) => setShort(e.target.checked)} />{told(page.form, "Short TDS Report")}</label><span className="tw-small">These reports are kept with the file.</span></div>}
          {(running || busy) && <div role="status">{running ? `The official utility (FVU ${last?.checker}) is checking the file…` : "Making the file…"}<div className="tw-prog"><i className="tw-run" /></div></div>}
          {last && !running && <><p><b>{last.state_label}</b>, {dmyTime(last.at)}. {last.said}{last.current === false && " The return has changed since then: make it again."}</p>
            {last.errors.length > 0 && <div className="tw-scroll" style={{ maxHeight: 200 }}><table className="tw-tb" style={{ width: "100%" }}><thead><tr><th>Where</th><th>Field</th><th>What the utility says</th></tr></thead><tbody>{last.errors.map((e, i) => <tr key={i} className="tw-err tw-go" onClick={() => leads(p)(e.screen, e.row)}><td>{e.where}</td><td>{e.field}</td><td>{e.text} {e.code}</td></tr>)}</tbody></table></div>}
            {can && last.state !== "GOOD" && <form className="tw-line" onSubmit={(e) => { e.preventDefault(); run(async () => { await out.results(last.id, results); await qc.invalidateQueries({ queryKey: key }); }); }}><label>Checked on your own computer? Bring back the .fvu or .err file <input type="file" multiple required onChange={(e) => setResults([...(e.target.files ?? [])])} /></label><button className="tw-btn" disabled={busy || !results.length}>Take over</button></form>}</>}
          {!last && d.checker_missing && <p className="tw-small">{d.checker_missing}</p>}{show && files}
        </>)}
      {!d && !q.error && <p>Looking at the return…</p>}
    </Frame>
    {ask === "errors" && <Frame title="e-Return" name="ask-errors" width={440} onClose={() => setAsk("")} foot={<><Btn main data-first onClick={p.onErrors}>Yes</Btn><Btn onClick={() => setAsk("")}>No</Btn></>}><p>{errors ? `${errors} ${errors === 1 ? "error was" : "errors were"} found.` : "Errors were found."} Correct {errors === 1 ? "it" : "them"} now?</p></Frame>}
    {ask === "warnings" && <Frame title="e-Return" name="ask-warnings" width={520} onClose={() => setAsk("")} foot={<><Btn main data-first onClick={() => onOpen({ kind: "findings" })}>Show the warnings</Btn><Btn onClick={() => setAsk("")}>Close</Btn></>}><p>There are warnings that nobody has looked at. Correct them, or accept them with a reason, before the file is made.</p></Frame>}
    {ask === "unused" && unused && <Ask title="e-Return" yes="Yes, make it" busy={busy} onYes={() => make(true)} onClose={() => { setAsk(""); }}><p>{told(page.form, "The tax deposited is more than the tax deducted")}: deposited {inr(unused.deposited)}, used {inr(unused.used)}. Is an entry missing?</p><p>Make the e-Return as it is?</p></Ask>}
  </>;
}
const Q = ({ text, onSay }: { text: string; onSay: (t: string) => void }) => <button type="button" className="tw-ask" title={text} aria-label={text} onClick={() => onSay(text)}>?</button>;

export function NilWindow({ page, onClose, onChanged, onSay }: WinProps) {
  const q = useQuery({ queryKey: ["tds-return", page.ret, "file"], queryFn: () => out.window(page.ret), staleTime: 0, gcTime: 0, retry: false }), d = q.data, [reason, setReason] = useState(""), [note, setNote] = useState(""), { busy, error, run } = useTry();
  const filled = page.count > 0 && page.screen !== "deductee", can = page.can.PREPARE && !page.locked;
  const done = (text: string) => { onChanged(); onSay(text); onClose(); };
  return (
    <Frame title="'NIL'-Return" name="nil" width={520} onClose={onClose} foot={<>{d?.nil ? can && <Btn disabled={busy} onClick={() => run(async () => { await out.notNil(page.ret); done("The declaration is taken back."); })}>Take it back</Btn> : <Btn main disabled={busy || !can || !reason} onClick={() => run(async () => { await out.nil(page.ret, reason, note); done("The quarter is marked as 'NIL'."); })}>Declare nil</Btn>}<Btn onClick={onClose}>Close</Btn></>}>
      {d?.nil ? <p>This quarter is declared 'NIL': {d.nil_reason}. No return file is made for it. Declare it on TRACES as well, so that no reminder follows.</p> : <>
        <p>{told(page.form, `No tax was deducted in Form ${page.form.number}, Quarter ${page.quarter} ${page.file.fy}.`)} Then no return is filed, and the reason is noted here.</p>{filled && <p className="tw-note">There are entries in this quarter. A 'NIL' return is only for a quarter without them.</p>}
        <div className="tw-rowf"><label htmlFor="tw-why">Reason</label><select id="tw-why" value={reason} onChange={(e) => setReason(e.target.value)}><option value="">Choose</option>{d?.nil_reasons.map((r) => <option key={r.value} value={r.value}>{told(page.form, r.label)}</option>)}</select><label htmlFor="tw-note">Note</label><input id="tw-note" type="text" maxLength={180} value={note} onChange={(e) => setNote(e.target.value)} /></div></>}
      <Wrong text={error || (q.error ? errorText(q.error) : "")} />
    </Frame>
  );
}

export function Revised(p: WinProps) {
  const { page, onClose, onOpen, onGo } = p, nav = useNavigate(), here = /this file/i.test(p.win.trail?.[p.win.trail.length - 1] ?? "");
  if (page.revised) return <Frame title="Revised Return" name="revised" onClose={onClose} foot={<><Btn main onClick={() => onOpen({ kind: "changes" })}>View Revised Return Changes</Btn><Btn onClick={onClose}>Close</Btn></>}><p>This is {page.revised} of Form {page.form.number}, Quarter {page.quarter}. Change what was wrong; only the changes are sent.</p></Frame>;
  if (!page.locked) return <Frame title="Revised Return" name="revised" onClose={onClose} foot={<><Btn onClick={() => onOpen({ kind: "importReturn" })}>Import the return that was filed</Btn><Btn onClick={() => onOpen({ kind: "filing" })}>It was filed elsewhere</Btn><Btn main onClick={onClose}>Close</Btn></>}><p>The original return of Form {page.form.number}, Quarter {page.quarter} is not filed yet, so there is nothing to revise. Correct it here before it is filed.</p><p>If it was filed with another software, bring that file in, or enter its token number.</p></Frame>;
  return (
    <Frame title="Revised Return" name="revised" width={620} onClose={onClose} foot={<Btn onClick={onClose}>Close</Btn>}>
      {here && <p>What was filed from this file is known here. TRACES still accepts a correction only on top of its own consolidated file, so that file is needed as well. It is compared with this file, and every difference is shown.</p>}
      <p>It starts from the latest consolidated file of this quarter. If you do not have it: Online, Consolidated FVU file, Request to TRACES.</p>
      <div className="tw-old"><StartCorrection ret={page.ret} onStarted={() => { p.onChanged(); p.onSay("The revised return is open. Change what was wrong."); onGo({ screen: "deductor" }); nav(0); }} /></div>
    </Frame>
  );
}

/** A panel of the return, in a window. */
export function Panel(p: WinProps & { kind: string }) {
  const ret = p.win.ret ?? p.page.ret, TITLES: Record<string, string> = { paper: told(p.page.form, "TDS Paper Return"), cert: `Form ${p.page.form.certificate}`, changes: "View Revised Return Changes", defaults: "'Defaults' File (Justification report)", filing: "Filing", upload: "Online Filing", receipt: "Acknowledgement Receipt" };
  const qc = useQueryClient(), tab = (t: string) => p.onOpen({ kind: t === "file" ? "ereturn" : t === "certificates" ? "cert" : t, ret: p.win.ret }), close = () => { qc.invalidateQueries({ queryKey: ["tds-work"] }); p.onClose(); };
  return (
    <Frame title={p.kind === "cert" && p.win.entry?.label && !/create|open/i.test(p.win.entry.label) ? p.win.entry.label : TITLES[p.kind] ?? p.kind} name={p.kind} width={1120} onClose={close} foot={<Btn main onClick={close}>Close</Btn>}>
      {p.kind === "changes" && !p.page.revised && !p.win.ret ? <p>This is the original return. Changes are listed once a revised return is open: Revised Return, at the right of the menu bar.</p>
        : <OfReturn ret={ret}>{(head) => p.kind === "paper" ? <TdsDraft head={head} open /> : p.kind === "cert" ? <TdsCertificates head={head} /> : p.kind === "changes" ? <TdsChanges head={head} onGo={leads(p)} /> : p.kind === "defaults" ? <TdsDefaults head={head} onTab={tab} /> : <TdsFiling head={head} onTab={tab} />}</OfReturn>}
    </Frame>
  );
}

// ---------------------------------------------------------------- checks with a file of the portal

/** G7. One PAN, the one that was right-clicked, or all of them. */
export function PanCheck({ win, page, column, onClose, onChanged }: WinProps) {
  const one = win.kind === "panOne" || win.kind === "panName", only = one && column && /^\d+$/.test(column.id) ? Number(column.id) : undefined, names = win.kind === "panName" || win.kind === "panNameAll";
  const [file, setFile] = useState<File | null>(null), [seen, setSeen] = useState<PanFile | null>(null), [far, setFar] = useState<{ done: number; all: number } | null>(null), [said, setSaid] = useState(""), [state, setState] = useState("VALID"), [name, setName] = useState(""), { busy, error, setError, run } = useTry();
  const check = useQuery({ queryKey: ["tds-return", page.ret, "check"], queryFn: () => tds.check(page.ret), staleTime: 0, gcTime: 0 }), service = !!check.data?.service, line = check.data?.pans.find((x) => x.deductee === only);
  const tell = (rows: { state: string; check_name: string }[]) => { const named = rows.filter((r) => r.check_name).length, bad = rows.filter((r) => r.state === "INVALID").length; setSaid(`${rows.length} ${rows.length === 1 ? "PAN is" : "PANs are"} checked. ${named} ${named === 1 ? "name is" : "names are"} filled, ${bad} ${bad === 1 ? "PAN is" : "PANs are"} invalid.`); };
  if (one && !only) return <Frame title="PAN check" onClose={onClose} foot={<Btn main onClick={onClose}>Close</Btn>}><p>Right-click a filled column: the check is about the PAN of that column.</p></Frame>;
  const read = (f: File | undefined) => { setFile(f ?? null); setSeen(null); setSaid(""); if (f) run(async () => setSeen(await tds.panFile<PanFile>(page.ret, f, false, only))); };
  const save = () => run(async () => { await tds.panFile(page.ret, file!, true, only); tell(seen!.rows); setSeen(null); onChanged(); await check.refetch(); });
  const ask = () => run(async () => { let done = 0; for (;;) { const got = await tds.askService(page.ret, only); done += got.done; setFar({ done, all: done + got.left }); if (got.error) { setError(got.error); break; } if (!got.left || !got.done) break; } setFar(null); const now = (await check.refetch()).data?.pans ?? []; tell(now.filter((x) => (!only || x.deductee === only) && x.state !== "UNCHECKED")); onChanged(); });
  const mark = () => run(async () => { await tds.markPan(only!, state, name); setSaid("Saved."); onChanged(); await check.refetch(); });
  return (
    <Frame title={`${names ? "Get PAN Name & Status" : "Validate PAN"}: ${one ? column?.cells.name ?? "this PAN" : "all PANs"}`} name="pan" width={760} onClose={onClose} foot={<>{seen && <Btn main disabled={busy || !seen.rows.some((r) => r.state)} onClick={save}>Save these results</Btn>}{service && !seen && <Btn main disabled={busy} onClick={ask}>Check with the service</Btn>}<Btn onClick={onClose}>Close</Btn></>}>
      <Said text={said} /><Wrong text={error} />
      {page.file.demo && <p className="tw-small">The PANs of the demo client are made up. Do not send them to a portal.</p>}
      <p>{one && only ? <>PAN <b>{column?.cells.pan}</b>. </> : null}Check on the portal ({one ? "Verify PAN Status" : "Bulk PAN verification"}), download the result, and choose it here. The name in the records and the state then stand in the columns, and a name that differs turns red.</p>
      <div className="tw-rowf"><label htmlFor="tw-panfile">Result file</label><input id="tw-panfile" type="file" accept=".xlsx,.xls,.csv,.txt,.zip" disabled={busy || !page.can.PREPARE} onChange={(e) => read(e.target.files?.[0])} /></div>
      {far && <div role="status">{far.done} of {far.all}<div className="tw-prog"><i style={{ width: `${(far.done / Math.max(1, far.all)) * 100}%` }} /></div></div>}{busy && !far && <p role="status">Reading…</p>}
      {seen && <><p>{seen.rows.length} of the PANs here {seen.rows.length === 1 ? "is" : "are"} in the file.{seen.missing.length > 0 && ` Not in it: ${seen.missing.slice(0, 6).join(", ")}${seen.missing.length > 6 ? ` and ${seen.missing.length - 6} more` : ""}.`}</p>
        {seen.rows.length > 0 && <div className="tw-scroll" style={{ maxHeight: 260 }}><table className="tw-tb" style={{ width: "100%" }}><thead><tr><th>Name here</th><th>PAN</th><th>The file says</th><th>PAN holder's name</th><th>Result</th></tr></thead><tbody>{seen.rows.map((r) => <tr key={r.id} className={r.state && r.state !== "VALID" ? "tw-err" : ""}><td>{r.name}</td><td className="tw-w">{r.pan}</td><td>{r.said}</td><td>{r.check_name}</td><td>{r.label}</td></tr>)}</tbody></table></div>}</>}
      {one && only && !seen && page.can.PREPARE && <fieldset><legend>Or enter what the portal shows</legend><div className="tw-line"><select className="tw-fld" aria-label="State of the PAN" value={state} onChange={(e) => setState(e.target.value)}><option value="VALID">Valid</option><option value="INVALID">Invalid</option><option value="INOPERATIVE">Inoperative</option></select>
        <input className="tw-fld tw-grow" aria-label="PAN holder's name" placeholder="PAN holder's name, as the portal shows it" value={name} onChange={(e) => setName(e.target.value)} /><Btn disabled={busy} onClick={mark}>Save</Btn></div>{line && <span className="tw-small">Now: {line.said || line.state.toLowerCase()}{line.check_name && `, ${line.check_name}`}</span>}</fieldset>}
      {check.data && !service && <p className="tw-small">A direct check needs a contract with a licensed PAN service. None is set up, so no PAN leaves this program.</p>}
    </Frame>
  );
}

/** G6. */
export function ChallanCheck({ win, page, column, onClose, onChanged }: WinProps) {
  const one = win.kind === "verifyOne", only = one && column && /^\d+$/.test(column.id) ? Number(column.id) : undefined, [file, setFile] = useState<File | null>(null), [seen, setSeen] = useState<BankFile | null>(null), [said, setSaid] = useState(""), { busy, error, run } = useTry();
  if (one && !only) return <Frame title="Verify Challan" onClose={onClose} foot={<Btn main onClick={onClose}>Close</Btn>}><p>Right-click a filled column that is complete: the check is about the challan of that column.</p></Frame>;
  const site = win.trail?.[win.trail.length - 1] ?? "the portal";
  const go = () => run(async () => { const got = await tds.bankFile(page.ret, file!, true, only); setSeen(got); const n = (s: string) => got.rows.filter((r) => r.state === s).length, part = got.rows.filter((r) => r.state && !["MATCHED", "NOT_FOUND"].includes(r.state)).length; setSaid(`Matched ${n("MATCHED")}, partially matched ${part}, not found ${n("NOT_FOUND")}. The result stands in the row "Challan verification result".`); onChanged(); });
  return (
    <Frame title={one ? "Verify Challan" : "Verify All Challans"} name="verify" width={780} onClose={onClose} foot={<><Btn main disabled={busy || !file || !page.can.PREPARE || page.locked} onClick={go}>{busy ? "Comparing…" : "Proceed"}</Btn><Btn onClick={onClose}>{seen ? "Close" : "Cancel"}</Btn></>}>
      <p>{/nsdl|protean/i.test(site) ? "Look the challan up on the Protean page (Challan Status Inquiry) and save the result or the CSI file." : "Save the challan receipts or the list of payments at e-Pay Tax, Payment History."} Choose the file here. Branch code, date, number, amount, section and type of payment are compared.</p>
      <div className="tw-rowf"><label htmlFor="tw-bankfile">File of the portal</label><input id="tw-bankfile" type="file" accept=".pdf,.xlsx,.xls,.csv,.txt,.zip,.csi" onChange={(e) => { setFile(e.target.files?.[0] ?? null); setSeen(null); setSaid(""); }} /></div>
      <Said text={said} /><Wrong text={error} />
      {seen && <div className="tw-scroll" style={{ maxHeight: 280 }}><table className="tw-tb" style={{ width: "100%" }}><thead><tr><th>Date</th><th>Challan No</th><th>Branch code</th><th className="tw-n">Total</th><th>Result</th><th>What differs</th></tr></thead><tbody>{seen.rows.map((r) => <tr key={r.id} className={r.state !== "MATCHED" ? "tw-err" : ""}><td className="tw-w">{dmy(r.date)}</td><td>{r.serial_no}</td><td>{r.bsr}</td><td className="tw-n">{inr(r.total)}</td><td>{r.label}</td><td><Differs of={r.differs} /></td></tr>)}</tbody></table></div>}
      {seen && seen.not_here.length > 0 && <><p><b>In the file, but not entered here:</b></p><Lines tab={{ name: "", columns: [{ label: "Date" }, { label: "Challan No" }, { label: "Branch code" }, { label: "Total", kind: "n" }], rows: seen.not_here.map((x) => ({ cells: [x.date ? dmy(x.date) : "", x.serial_no, x.bsr, inr(x.total)] })) }} /></>}
    </Frame>
  );
}

/** G9: up to twenty codes in one challan. */
export function CodesWindow({ win, place, page, onClose, onChanged, onSay }: WinProps) {
  const id = win.column ?? "", q = useQuery({ queryKey: ["tds-codes", id], queryFn: () => work.codes(place, id), enabled: /^\d+$/.test(id), staleTime: 0, gcTime: 0, retry: false }), d = q.data, [typed, setTyped] = useState<{ code: string; tax: string }[] | null>(null), { busy, error, run } = useTry();
  const rows = typed ?? d?.codes ?? [], full = [...rows.filter((r, i) => r.code || r.tax || i < rows.length - 1), { code: "", tax: "" }].slice(0, d?.most ?? 20), can = page.can.PREPARE && !page.locked;
  const paise = (v: string) => Math.round(Number(v.replace(/,/g, "")) * 100) || 0, sum = rows.reduce((n, r) => n + paise(r.tax), 0), due = paise(d?.tax ?? "0");
  const set = (i: number, k: "code" | "tax", v: string) => setTyped(full.map((r, j) => (j === i ? { ...r, [k]: v } : r)));
  const save = () => run(async () => { await work.saveCodes(place, id, full.filter((r) => r.code || r.tax)); onChanged(); onSay("The codes of the challan are saved."); onClose(); });
  return (
    <Frame title="Codes in this challan" name="codes" width={620} onClose={onClose} foot={<>{can && d && <Btn main disabled={busy || sum !== due} title={sum !== due ? "The total must be equal to Deposited - Tax" : undefined} onClick={save}>OK</Btn>}<Btn onClick={onClose}>Close</Btn></>}>
      {!/^\d+$/.test(id) ? <p>Complete the challan first: date, section and amount.</p> : <>
        <div className="tw-scroll" style={{ maxHeight: 340 }}><table className="tw-tb tw-sw"><thead><tr><th>Section</th><th className="tw-n" style={{ width: 150 }}>Tax</th></tr></thead>
          <tbody>{full.map((r, i) => <tr key={i}><td><select aria-label={`Section ${i + 1}`} disabled={!can} value={r.code} onChange={(e) => set(i, "code", e.target.value)}><option value="" />{r.code && !d?.options.includes(r.code) && <option>{r.code}</option>}{d?.options.map((o) => <option key={o} disabled={o !== r.code && rows.some((x) => x.code === o)}>{o}</option>)}</select></td><td className="tw-n"><input aria-label={`Tax ${i + 1}`} inputMode="decimal" disabled={!can} value={r.tax} onChange={(e) => set(i, "tax", e.target.value)} /></td></tr>)}
            <tr className="tw-tot"><td>Total</td><td className={`tw-n${sum !== due ? " tw-red" : ""}`}>{inr(String(sum / 100)) || "0"}</td></tr></tbody></table></div>
        <p className="tw-small" style={{ marginTop: 8 }}>Deposited - Tax: <b>{d?.tax}</b>. The total must be equal to it. At most {d?.most ?? 20} codes, each once.</p></>}
      <Wrong text={error || (q.error ? errorText(q.error) : "")} />
    </Frame>
  );
}

/** Warnings are looked at one by one: corrected, or accepted with a reason. */
export function Warnings(p: WinProps) {
  const names = { deductor: "Deductor", payees: "Deductee", challans: "Challan", deductions: "Deduction", salary: "Salary", check: "Check" };
  return <Frame title="Errors and warnings" name="findings" width={980} onClose={p.onClose} foot={<><Btn onClick={() => p.onOpen({ kind: "ereturn" })}>e-Return</Btn><Btn main onClick={p.onClose}>Close</Btn></>}><OfReturn ret={p.page.ret}>{(head) => <TdsFindings head={head} screens={names} onGo={leads(p)} onClose={p.onClose} />}</OfReturn></Frame>;
}

/** What the check of the return can put right: tax by the rate, a deduction in another challan, PANs and challans by hand. */
export function CheckWindow(p: WinProps) {
  const [part, setPart] = useState(p.win.text ?? "deductions"), qc = useQueryClient(), close = () => { qc.invalidateQueries({ queryKey: ["tds-work"] }); p.onClose(); };
  return <Frame title="Check of the return" name="check" width={1180} onClose={close} foot={<Btn main onClick={close}>Close</Btn>}><OfReturn ret={p.page.ret}>{(head) => <TdsCheck head={head} part={part} onPart={setPart} onGo={(screen, row, field) => (screen === "check" ? setPart(field) : leads(p)(screen, row))} />}</OfReturn></Frame>;
}

/** The rest of a deductee: certificates for a lower rate, declarations, and joining two entries of one person. */
export function PayeeWindow(p: WinProps) {
  return <OfReturn ret={p.page.ret}>{(head) => <PayeePanel head={head} id={Number(p.win.column)} onClose={() => { p.onChanged(); p.onClose(); }} onChanged={async () => p.onChanged()} />}</OfReturn>;
}
