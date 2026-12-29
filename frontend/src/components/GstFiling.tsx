// The way of one return to the portal and back. Where it stands, the steps in their order, and ONE button whose label is
// the next step, so nobody has to work out their position. Below it: every upload with its own status and error report,
// and everything that is kept with the return. What cannot be taken back says so, in the portal's words, at the step
// where it happens: for GSTR-1 at filing, for GSTR-3B at the set-off.
import { Link } from "react-router-dom";
import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { dmy, dmyTime, errorText, inr, today } from "../format";
import { gst } from "../gstApi";
import type { ChainStep, Filing, Finding, KeptHead, SignIn, StepDone, Stepped, UploadLine } from "../gstApi";
import { NextForms } from "./GstAnnual";
import GstChallans from "./GstChallans";
import { SignInDialog } from "./GstImportDialog";
import GstKept from "./GstKept";

const TONE: Record<string, string> = { PROCESSED: "ok", PROCESSED_WITH_ERROR: "err", ERROR_REPORT_READY: "err", ERROR_REPORT_REQUESTED: "warn", IN_PROGRESS: "indigo", QUEUED: "indigo" };
const time = (iso: string) => new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false });
const text = (w: Finding | string) => (typeof w === "string" ? w : w.text);

export default function GstFiling({ ret, auto, onClose, onOpenSchedule, onNext }: { ret: number; /** the step the button on the screen asked for: done at once if it needs nothing typed */ auto?: string; onClose: () => void; onOpenSchedule?: () => void; /** what follows on an annual return */ onNext?: (step: ChainStep) => void }) {
  const qc = useQueryClient();
  const key = ["gst-filing", ret];
  const q = useQuery({ queryKey: key, queryFn: () => gst.filing(ret), gcTime: 0, staleTime: 0, refetchOnWindowFocus: false });
  const d = q.data;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ text: string; words?: string[] } | null>(null);
  const [told, setTold] = useState<StepDone | null>(null);
  const [kept, open] = useState<number | null>(null);
  const shown = useRef(new Set<number>()); // opened by itself once: closing it does not bring it back while the list is read again
  const setKept = (id: number | null) => { if (id !== null) shown.current.add(id); open(id); };
  const [signIn, setSignIn] = useState<SignIn | null>(null);
  const began = useRef(false);
  const everywhere = () => { qc.invalidateQueries({ queryKey: ["gst-screen"] }); qc.invalidateQueries({ queryKey: ["gst-challans"] }); };

  const act = async (step: string, data: Record<string, string | boolean | undefined> = {}, file?: File | null): Promise<boolean> => {
    if (busy) return false;
    setBusy(true); setError(null); setTold(null);
    try {
      const r: Partial<Stepped> = step === "check" ? await gst.check(d!.request!).then(() => ({})) : await gst.step(ret, step, data, file);
      if (r.waiting) { setSignIn(r.waiting); return false; }
      if (r.filing) qc.setQueryData(key, r.filing); else await q.refetch();
      const done = (r.done && !Array.isArray(r.done) ? r.done : {}) as StepDone;
      if (step === "validate" || done.nothing) setTold(done);
      if (typeof done.kept === "number" && (step === "summary" || step === "validate" || step === "capture")) setKept(done.kept);
      everywhere();
      return true;
    } catch (e) {
      const body = (e as { body?: { words?: string[]; kept?: number } }).body;
      setError({ text: errorText(e), words: body?.words });
      if (typeof body?.kept === "number") setKept(body.kept);
      q.refetch();
      return false;
    } finally { setBusy(false); }
  };
  // what the button on the screen asked for
  useEffect(() => {
    if (!d || began.current) return;
    began.current = true;
    if (auto && auto === d.next.code && ["validate", "summary", "check"].includes(auto)) act(auto);
    else if (auto === "report" && d.next.kept) setKept(d.next.kept);
  }, [!d]); // eslint-disable-line react-hooks/exhaustive-deps
  // records nobody has seen yet are opened, one after the other
  const unseen = (d?.unseen ?? []).filter((k) => !shown.current.has(k.id) || k.id === kept);
  useEffect(() => { if (kept === null && unseen.length && !busy) setKept(unseen[0].id); }, [unseen.map((k) => k.id).join(), kept, busy]); // eslint-disable-line react-hooks/exhaustive-deps
  // a connection is asked by itself: nobody refreshes
  useEffect(() => {
    if (!d?.waiting || d.by_hand) return;
    const wait = d.due ? 1500 : Math.max(5000, Math.min(60000, d.poll_after ? new Date(d.poll_after).getTime() - Date.now() + 1000 : 20000));
    const t = setTimeout(() => { if (d.due) act("check"); else q.refetch(); }, wait);
    return () => clearTimeout(t);
  }, [d?.waiting, d?.due, d?.poll_after, d?.by_hand, busy]); // eslint-disable-line react-hooks/exhaustive-deps

  const last = d?.history[0];
  return (
    <div className="overlay" onMouseDown={onClose}>
      <div className="drawer wide-drawer filing" role="dialog" aria-label={d ? `${d.name}: steps` : "Steps of the return"} onMouseDown={(e) => e.stopPropagation()} onKeyDown={(e) => { if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); if (kept === null) onClose(); } }}>
        <div className="drawer-head">
          <h2 className="grow">{d?.name ?? "Return"} {d && <span className="muted small">{d.gstin}{d.due_date && (d.form === "GSTR1A" ? ` · before GSTR-3B is filed, due on ${dmy(d.due_date)}` : ` · due on ${dmy(d.due_date)}`)}</span>}</h2>
          {d && <span className={`badge state ${d.state === "COMPLETED" || d.state === "FILED" ? "ok" : d.state === "PROCESSED_WITH_ERROR" ? "err" : "indigo"}`} data-state={d.state}>{d.state_label}</span>}
          <span className={`saving${busy ? " on" : ""}`} role="status">{busy ? "Working…" : ""}</span>
          <button className="btn ghost" autoFocus aria-label="Close" onClick={onClose}>✕</button>
        </div>
        <div className="drawer-body stack" style={{ gap: 16 }}>
          {q.isLoading && <div className="muted">Loading…</div>}
          {q.error && !d && <div className="alert err">{errorText(q.error)}</div>}
          {d && <>
            <ol className="steps" aria-label="Steps">{d.steps.map((s) => <li key={s.code} className={s.current ? "current" : s.done ? "done" : ""} aria-current={s.current ? "step" : undefined}><span className="no">{s.done ? "✓" : s.no}</span>{s.label}</li>)}</ol>
            {d.lock && <div className={`alert ${d.lock.code === "waiting" ? "warn" : "info"}`} role="status" data-lock={d.lock.code}>{d.lock.reason}</div>}
            <section className="card stack next-step" data-step={d.next.code} style={{ padding: "14px 16px", gap: 12 }}>
              <div className="muted small">{d.next.code ? "Next" : "Nothing more to do"}{d.way.by_hand && d.form !== "GSTR9C" && ["upload", "answer"].includes(d.next.code) && <> · by hand: {d.way.why.replace(/ \(CAMITRA[^)]*\)/, "")}</>}</div>
              {d.next.hint && <div>{d.next.hint}</div>}
              {d.compared?.map((c) => <div key={c.notice} className={`alert ${c.level === "error" ? "err" : "warn"}`} role="alert" data-notice={c.notice}>{c.text} <Link to={`/gst/${d.registration}/comparison?on=${d.on}`}>GSTR-1, 2B &amp; 3B comparison</Link></div>)}
              <Step key={d.next.code} d={d} last={last} busy={busy} act={act} onKept={setKept} onRefresh={() => { q.refetch(); everywhere(); }} />
              {error && <div className="alert err" role="alert">{error.words?.length ? error.words.map((w) => <div key={w}>{w}</div>) : error.text}</div>}
              {told && <Told done={told} onSchedule={onOpenSchedule} />}
            </section>
            {d.next_forms && d.next_forms.length > 0 && <section className="stack"><h3>What follows</h3><NextForms steps={d.next_forms} onGo={(s) => onNext?.(s)} /></section>}
            <Others d={d} busy={busy} act={act} onKept={setKept} start={auto} />
            <section className="stack">
              <h3>Uploads <span className="muted small">every attempt, with its own status and error report</span></h3>
              {d.history.length ? <History lines={d.history} onKept={setKept} onGiveUp={async (r, note) => { setBusy(true); setError(null); try { await gst.stopWaiting(r.id, note); await q.refetch(); everywhere(); } catch (e) { setError({ text: errorText(e) }); } finally { setBusy(false); } }} /> : <div className="muted small">Nothing was uploaded yet.</div>}
            </section>
            <section className="stack">
              <h3>Kept with this return <span className="muted small">what cannot be made again</span></h3>
              {d.kept.length ? <table className="list kept-list"><tbody>{d.kept.map((k) => <tr key={k.id}><td><button className="go-line" onClick={() => setKept(k.id)}><b>{k.title}</b></button></td><td><span className="badge">{k.kind_label}</span></td><td className="muted small">{dmyTime(k.at)}{k.by && ` · ${k.by}`}</td><td className="muted small">{k.file}</td></tr>)}</tbody></table> : <div className="muted small">Nothing yet.</div>}
            </section>
          </>}
        </div>
        <div className="drawer-foot"><div className="help-keys grow"><span>The return is prepared here; where there is no connection, it is uploaded and filed on the portal and what the portal says is entered here.</span></div><button className="btn" onClick={onClose}>Close</button></div>
      </div>
      {kept !== null && <div onMouseDown={(e) => e.stopPropagation()}><GstKept key={kept} id={kept} more={unseen.filter((k) => k.id !== kept).length} onClose={() => { setKept(null); q.refetch(); }} /></div>}
      {signIn && <div onMouseDown={(e) => e.stopPropagation()}><SignInDialog ask={signIn} onLater={() => setSignIn(null)} onDone={() => { setSignIn(null); q.refetch(); everywhere(); }} /></div>}
    </div>
  );
}

type Act = (step: string, data?: Record<string, string | boolean | undefined>, file?: File | null) => Promise<boolean>;
const fileOf = (f: HTMLFormElement, name = "file") => { const x = new FormData(f).get(name); return x instanceof File && x.size ? x : null; };

/** The one button, with what it needs. Its label is the step. */
function Step({ d, last, busy, act, onKept, onRefresh }: { d: Filing; last?: UploadLine; busy: boolean; act: Act; onKept: (id: number) => void; onRefresh: () => void }) {
  const n = d.next;
  const [agreed, setAgreed] = useState(false);
  const Button = ({ disabled, why }: { disabled?: boolean; why?: string }) => <span title={why}><button className="btn primary the-step" disabled={busy || disabled}>{n.label}</button></span>;
  const annual = d.form === "GSTR9" || d.form === "GSTR9C", utility = d.form === "GSTR9C";
  const made = last?.file && utility ? <button type="button" className="btn" onClick={() => onKept(last.file!)}>Open the figures for the offline utility</button> : last?.file ? <button type="button" className="btn" onClick={() => gst.keptFile(last.file!)}>Download the file for the portal</button> : null;
  const summary = d.kept.find((k) => k.kind === "SUMMARY");
  const warning = (step: string) => d.rule && ((step === "file" && d.rule.at !== "SET_OFF") || (step === "upload" && d.rule.at === "ALWAYS") || (step === "setoff" && d.rule.at === "SET_OFF")) ? (
    <div className="alert warn no-return" role="alert"><b>This cannot be taken back.</b>{d.rule.words.map((w) => <div key={w}>{w}</div>)}
      <label className="row agree"><input type="checkbox" name="understood" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} /> I have read this</label></div>
  ) : null;
  switch (n.code) {
    case "validate": return <form className="row" onSubmit={(e) => { e.preventDefault(); act("validate"); }}><Button /></form>;
    case "upload": return (
      <form className="stack" style={{ gap: 10 }} onSubmit={async (e) => { e.preventDefault(); if (await act("upload", { understood: agreed }) && d.opens) window.open(d.opens, "_blank", "noopener"); }}>
        {warning("upload")}
        {d.form !== "GSTR3B" && !annual && <div className="row facts"><span className="fact"><b>{d.goes.new}</b> new</span><span className="fact"><b>{d.goes.changed}</b> changed</span><span className="fact"><b>{d.goes.delete}</b> to delete</span><span className="fact"><b>{d.goes.on_portal}</b> on the portal already</span>{d.goes.amendments > 0 && <span className="fact"><b>{d.goes.amendments}</b> amendment{d.goes.amendments === 1 ? "" : "s"}</span>}{(d.goes.tables ?? []).map((t) => <span key={t} className="fact"><b>{t}</b> as a whole</span>)}</div>}
        {d.goes.said && <div className={`alert ${d.goes.replaces ? "warn" : "info"}`} role="status" data-replaces={d.goes.replaces}>{d.goes.said}</div>}
        {d.goes.nothing && <div className="muted small">Nothing has to go to the portal: it has every row as it is here, or the return is nil.</div>}
        <div className="row"><Button disabled={d.rule?.at === "ALWAYS" && !agreed} why={d.rule?.at === "ALWAYS" && !agreed ? "Read the warning and tick it first" : undefined} /></div>
      </form>
    );
    case "check": return <form className="row" onSubmit={(e) => { e.preventDefault(); act("check"); }}><Button /><span className="muted small">It is asked by itself every so often; this asks now.{d.poll_after && ` Next: ${time(d.poll_after)}.`}</span></form>;
    case "answer": {
      const failed = last?.status === "PROCESSED_WITH_ERROR", asked = last?.status === "ERROR_REPORT_REQUESTED";
      if (failed || asked) return (
        <form className="stack" style={{ gap: 10 }} onSubmit={(e) => { e.preventDefault(); const f = fileOf(e.currentTarget); if (f) act("answer", {}, f); }}>
          <div className="row facts"><span className={`fact${failed ? " on" : " done"}`}>1. Failed</span><span className={`fact${asked ? " on" : ""}`}>2. Report requested</span><span className="fact">3. Report ready</span></div>
          {failed && <div className="row"><span className="grow">On the portal, ask for the error report of {last?.reference} (GENERATE ERROR REPORT). It can take up to twenty minutes.</span><button type="button" className="btn" disabled={busy} onClick={() => act("answer", { report_asked: true })}>I have asked for it</button></div>}
          <label className="field"><span>The error report as the portal gives it (a zip file)</span><input className="input file" type="file" name="file" required accept=".zip,.json" /></label>
          <div className="row"><Button />{made}</div>
        </form>
      );
      return (
        <form className="stack" style={{ gap: 10 }} onSubmit={(e) => { e.preventDefault(); const f = new FormData(e.currentTarget); act("answer", { reference: String(f.get("reference") ?? ""), status: String(f.get("status") ?? "") }); }}>
          <div className="row">{made}{d.opens && <a className="btn" href={d.opens} target="_blank" rel="noopener noreferrer">Open the GST website</a>}<span className="muted small">{utility ? "Enter these figures in GSTN's offline utility for GSTR-9C, have the file signed there, and upload it on the portal (Annual Return › GSTR-9C › Prepare offline). Then enter what the portal shows." : `Upload it on the portal (Returns › ${annual ? "Annual Return" : "Prepare offline"} › Upload). Then enter what the portal shows.`}</span></div>
          <div className="grid-2">
            <label className="field"><span>Reference id the portal gave</span><input className="input" name="reference" required maxLength={80} defaultValue={last?.reference ?? ""} key={last?.reference} /></label>
            <label className="field"><span>Status on the portal</span><select className="select" name="status" required defaultValue=""><option value="" disabled>Choose</option><option value="IN_PROGRESS">In progress</option><option value="PROCESSED">Processed</option><option value="PROCESSED_WITH_ERROR">Processed with error</option></select></label>
          </div>
          <div className="row"><Button /></div>
        </form>
      );
    }
    case "report": return <div className="row"><button className="btn primary the-step" disabled={!n.kept} onClick={() => n.kept && onKept(n.kept)}>{n.label}</button><button className="btn" disabled={busy} onClick={() => act("validate")}>Validate again</button></div>;
    case "summary": return <form className="row" onSubmit={(e) => { e.preventDefault(); act("summary"); }}><Button /></form>;
    case "ready": return (
      <form className="stack" style={{ gap: 10 }} onSubmit={(e) => { e.preventDefault(); act("ready", { note: String(new FormData(e.currentTarget).get("note") ?? "") }); }}>
        {summary && <div className="row"><button type="button" className="btn" onClick={() => onKept(summary.id)}>Open the summary</button><span className="muted small">Hold it against the summary on the portal. They must agree.</span></div>}
        <label className="field"><span>Note of the review (optional)</span><input className="input" name="note" maxLength={300} /></label>
        <div className="row"><Button disabled={!d.can_ready} why={d.can_ready ? undefined : "Only a reviewer or partner marks a return as ready to file"} />{!d.can_ready && <span className="muted small">Only a reviewer or partner does this: it is the review.</span>}</div>
      </form>
    );
    case "epay": return (
      <div className="stack" style={{ gap: 10 }}>
        <div className="row facts">{Object.entries(d.payment?.short ?? {}).filter(([, v]) => Number(v)).map(([h, v]) => <span key={h} className="fact"><b>Rs {inr(v)}</b> {{ igst: "IGST", cgst: "Central Tax", sgst: "State Tax", cess: "Cess" }[h] ?? h}</span>)}</div>
        <GstChallans reg={d.registration} ret={d.return} onChanged={onRefresh} />
      </div>
    );
    case "setoff": return (
      <form className="stack" style={{ gap: 10 }} onSubmit={(e) => { e.preventDefault(); act("setoff", { understood: agreed, reference: String(new FormData(e.currentTarget).get("reference") ?? "") }); }}>
        {warning("setoff")}
        <div className="muted small">Set the liability off on the portal (OFFSET LIABILITY), then confirm it here.</div>
        <label className="field" style={{ maxWidth: 320 }}><span>Debit entry No. of the portal (optional)</span><input className="input" name="reference" maxLength={40} style={{ textTransform: "uppercase" }} /></label>
        <div className="row"><Button disabled={!agreed} why={agreed ? undefined : "Read the warning and tick it first"} /></div>
      </form>
    );
    case "file": {
      const needs = !!d.rule && d.rule.at !== "SET_OFF";
      return (
        <form className="stack" style={{ gap: 10 }} onSubmit={(e) => { e.preventDefault(); const f = new FormData(e.currentTarget); act("file", { filed_on: String(f.get("filed_on") ?? ""), arn: String(f.get("arn") ?? ""), understood: agreed }); }}>
          {warning("file")}
          <div className="muted small">File the return on the portal (with DSC or EVC), then enter what came back.</div>
          <div className="grid-2">
            <label className="field"><span>Filed on</span><input className="input" type="date" name="filed_on" required max={today()} defaultValue={today()} /></label>
            <label className="field"><span>Acknowledgement No. (ARN)</span><input className="input" name="arn" required maxLength={20} style={{ textTransform: "uppercase" }} /></label>
          </div>
          <div className="row"><Button disabled={needs && !agreed} why={needs && !agreed ? "Read the warning and tick it first" : undefined} /></div>
        </form>
      );
    }
    case "copy": return (
      <form className="stack" style={{ gap: 10 }} onSubmit={(e) => { e.preventDefault(); const f = fileOf(e.currentTarget); if (f) act("copy", { arn: String(new FormData(e.currentTarget).get("arn") ?? "") }, f); }}>
        <div className="muted small">Filed on {dmy(d.filed.on)}{d.filed.arn && `, ${d.filed.arn}`}. Download the filed return from the portal (VIEW FILED / DOWNLOAD FILED) and attach it, so the copy is here and not in a downloads folder.</div>
        <div className="grid-2">
          <label className="field"><span>The filed return (PDF)</span><input className="input file" type="file" name="file" required accept="application/pdf,.pdf" /></label>
          {!d.filed.arn && <label className="field"><span>Acknowledgement No. (ARN)</span><input className="input" name="arn" required maxLength={20} style={{ textTransform: "uppercase" }} /></label>}
        </div>
        <div className="row"><Button /></div>
      </form>
    );
    default: return (
      <div className="row"><span className="badge ok">Completed</span><span>Filed on {dmy(d.filed.on)}{d.filed.arn && <> · ARN <b>{d.filed.arn}</b></>}</span><span className="grow" />
        {d.filed.copy && <button className="btn" onClick={() => gst.keptFile(d.filed.copy!.id)}>Download the filed return</button>}</div>
    );
  }
}

function Told({ done, onSchedule }: { done: StepDone; onSchedule?: () => void }) {
  if (done.nothing) return <div className="alert info" role="status">{done.note}</div>;
  return (
    <div className="stack" style={{ gap: 6 }}>
      <div className={`alert ${done.ok ? "info" : "err"}`} role={done.ok ? "status" : "alert"}>{done.message}</div>
      {(done.errors ?? []).map((e, i) => <div key={i} className="finding err"><b>{[e.schedule, e.row].filter(Boolean).join(" · ")}</b> {e.text} <span className="muted">{e.do}</span></div>)}
      {(done.warnings ?? []).map((w, i) => <div key={i} className="finding warn">{text(w)}</div>)}
      {!done.ok && onSchedule && <div className="row"><button className="btn sm" onClick={onSchedule}>Go to the return</button></div>}
    </div>
  );
}

/** What is not the next step but can be done: send back, take back a set-off entered by mistake, reset on the portal. */
function Others({ d, busy, act, onKept, start }: { d: Filing; busy: boolean; act: Act; onKept: (id: number) => void; /** the step that was asked for in the menu */ start?: string }) {
  const [keep, setKeep] = useState("");
  const [sure, setSure] = useState({ read: false, done: false });
  const back = d.state === "READY_TO_FILE" && !d.set_off.at, undo = !!d.set_off.at && !d.filed.on && d.can_ready, reset = d.reset?.can && !d.lock;
  if (!back && !undo && !reset && !(d.ready.at && d.state === "READY_TO_FILE")) return null;
  return (
    <section className="stack others" style={{ gap: 10 }}>
      {d.ready.at && d.state === "READY_TO_FILE" && <div className="muted small">Marked ready to file on {dmyTime(d.ready.at)} by {d.ready.by}{d.ready.note && `: ${d.ready.note}`}.{d.set_off.at && ` Liability set off on ${dmyTime(d.set_off.at)}${d.set_off.reference ? `, ${d.set_off.reference}` : ""}.`}</div>}
      {back && <details><summary>Not ready after all: send it back</summary>
        <form className="row" onSubmit={(e) => { e.preventDefault(); act("back", { note: String(new FormData(e.currentTarget).get("note") ?? "") }); }}><input className="input grow" name="note" required placeholder="What has to be looked at again" aria-label="What has to be looked at again" /><button className="btn sm" disabled={busy}>Send back</button></form></details>}
      {undo && <details><summary>The set-off was entered here by mistake</summary>
        <form className="row" onSubmit={(e) => { e.preventDefault(); act("undo-setoff", { reason: String(new FormData(e.currentTarget).get("reason") ?? "") }); }}><input className="input grow" name="reason" required placeholder="Why. On the portal a set-off cannot be reversed" aria-label="Reason" /><button className="btn sm" disabled={busy}>Take it back here</button></form></details>}
      {reset && d.reset && <details className="reset" data-reset open={start === "reset" || undefined}><summary>Reset {d.form === "IFF" ? "IFF" : "GSTR-1"} on the portal</summary>
        <div className="stack" style={{ gap: 10, paddingTop: 8 }}>
          <div className="alert warn" role="alert">{d.reset.warning}{d.reset.einvoice && <b> This GSTIN is under e-invoicing.</b>}</div>
          <div className="stack" style={{ gap: 6 }}>
            <b>1. Fetch and store what the portal holds now</b>
            {d.reset.captured ? <div className="row"><span className="badge ok">Stored</span><button className="go-line" onClick={() => onKept(d.reset!.captured!.id)}>{d.reset.captured.title}</button><span className="muted small">{dmyTime(d.reset.captured.at)}</span></div>
              : <form className="row" onSubmit={(e) => { e.preventDefault(); act("capture", {}, fileOf(e.currentTarget)); }}>
                <label className="field grow"><span>GSTR-1 of this period, downloaded from the portal as JSON (or its zip). E-invoices the portal entered are in it</span><input className="input file" type="file" name="file" accept=".json,.zip" /></label>
                <button className="btn sm primary" disabled={busy}>Store it</button></form>}
            {!d.reset.captured && <div className="muted small">Without a file, what was last fetched through the connection is stored, if it is of after the last upload.</div>}
          </div>
          <form className="stack" style={{ gap: 6 }} onSubmit={(e) => { e.preventDefault(); act("reset", { understood: sure.read, done_on_portal: sure.done, keep }); }}>
            <b>2. Reset on the portal, then here</b>
            <label className="row"><input type="radio" name="keep" value="rows" checked={keep === "rows"} onChange={() => setKeep("rows")} /> Keep the {d.reset.rows} row{d.reset.rows === 1 ? "" : "s"} here, as not sent: to correct and upload again</label>
            <label className="row"><input type="radio" name="keep" value="clear" checked={keep === "clear"} onChange={() => setKeep("clear")} /> Clear the rows here too. They are exported first, and the export is opened</label>
            <label className="row"><input type="checkbox" checked={sure.read} onChange={(e) => setSure({ ...sure, read: e.target.checked })} /> I have read the warning</label>
            <label className="row"><input type="checkbox" checked={sure.done} onChange={(e) => setSure({ ...sure, done: e.target.checked })} /> It is reset on the portal (Returns Dashboard › GSTR-1 › RESET)</label>
            <div className="row"><span title={d.reset.captured ? undefined : "Store what the portal holds first"}><button className="btn sm danger" disabled={busy || !d.reset.captured || !keep || !sure.read || !sure.done}>Reset here</button></span>{!d.reset.captured && <span className="muted small">Nothing is touched before what the portal holds is stored.</span>}</div>
          </form>
        </div></details>}
    </section>
  );
}

function History({ lines, onKept, onGiveUp }: { lines: UploadLine[]; onKept: (id: number) => void; onGiveUp: (r: UploadLine, note: string) => void }) {
  const [open, setOpen] = useState<number | null>(null);
  return (
    <table className="list uploads">
      <thead><tr><th>Date</th><th>Time</th><th>Reference id</th><th>Status</th><th>Error report</th><th>File</th><th /></tr></thead>
      <tbody>{lines.map((r) => <FragmentRows key={r.id} r={r} open={open === r.id} onToggle={() => setOpen(open === r.id ? null : r.id)} onKept={onKept} onGiveUp={onGiveUp} />)}</tbody>
    </table>
  );
}

function FragmentRows({ r, open, onToggle, onKept, onGiveUp }: { r: UploadLine; open: boolean; onToggle: () => void; onKept: (id: number) => void; onGiveUp: (r: UploadLine, note: string) => void }) {
  const file = (k: number | null, label: string) => (k ? <button className="btn sm" onClick={() => onKept(k)}>{label}</button> : null);
  return <>
    <tr data-upload={r.id}>
      <td>{dmy(r.at.slice(0, 10))}</td><td>{time(r.at)}</td><td>{r.reference || <span className="muted">not yet</span>}{r.by_hand && <span className="muted small"> by hand</span>}</td>
      <td><span className={`badge ${TONE[r.status] ?? ""}`}>{r.given_up ? "Given up" : r.status_label}</span>{r.given_up && <div className="muted small">{r.given_up}</div>}</td>
      <td>{file(r.error_report, "Open")}{!r.error_report && r.report_state && <span className="muted small">{r.report_state}</span>}</td>
      <td>{file(r.file, "Open")}{r.rows > 0 && <span className="muted small"> {r.rows} row{r.rows === 1 ? "" : "s"}</span>}{(r.tables ?? []).map((t) => <div key={t} className="muted small">{t}</div>)}</td>
      <td className="row"><button className="btn sm ghost" aria-expanded={open} onClick={onToggle}>{open ? "Hide" : `${r.attempts.length} step${r.attempts.length === 1 ? "" : "s"}`}</button>
        {r.outstanding && <button className="btn sm ghost" title="The file was never uploaded, or the portal lost it: the return is open again" onClick={() => { const note = prompt("Why is this upload not waited for any more? It is kept in the history."); if (note?.trim()) onGiveUp(r, note.trim()); }}>Give up</button>}</td>
    </tr>
    {open && r.attempts.map((a, i) => <tr key={i} className="attempt"><td>{dmy(a.at.slice(0, 10))}</td><td>{time(a.at)}</td><td className="muted">{a.user}</td><td>{a.status_label}</td><td colSpan={3} className="muted">{a.step}{a.note && `: ${a.note}`}</td></tr>)}
  </>;
}

export type { KeptHead };
