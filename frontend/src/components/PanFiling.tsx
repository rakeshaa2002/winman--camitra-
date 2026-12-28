// After the portal: the numbers of the receipt, which lock the form, and the certificate of each payee.
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError } from "../api";
import { dmy, errorText, inr, parseTyped, today } from "../format";
import { tds } from "../tdsApi";
import { byPan } from "../tdsByPanApi";
import type { PanCert, PanForm, PanValues } from "../tdsByPanApi";
import { Copy } from "./TdsBits";

const values = (form: HTMLFormElement): PanValues => Object.fromEntries([...new FormData(form)].filter(([, v]) => typeof v === "string").map(([k, v]) => [k, String(v)]));
const HEADS = [["tax", "Tax"], ["interest", "Interest"], ["fee", "Late fee"]] as const;

/** The boxes of the receipt. start: what the form expects, or what was typed before. */
function Receipt({ start, on, disabled }: { start: PanValues; on?: string; disabled?: boolean }) {
  return (
    <div className="boxes">
      <label className="field two"><span>Acknowledgement number<i className="must">*</i></span><input className="input" name="ack_no" required maxLength={40} defaultValue={start.ack_no} disabled={disabled} /></label>
      {on !== undefined && <label className="field"><span>Paid on<i className="must">*</i></span><input className="input" type="date" name="filed_on" required max={today()} defaultValue={on} disabled={disabled} /></label>}
      <label className="field"><span>BSR code</span><input className="input" name="bsr" maxLength={7} inputMode="numeric" defaultValue={start.bsr} disabled={disabled} /></label>
      <label className="field"><span>Challan serial number</span><input className="input" name="serial_no" maxLength={5} inputMode="numeric" defaultValue={start.serial_no} disabled={disabled} /></label>
      {HEADS.map(([k, label]) => <label key={k} className="field"><span>{label}</span><input className="input num" name={k} inputMode="decimal" defaultValue={inr(start[k]) || "0"} disabled={disabled} onFocus={(e) => e.currentTarget.select()} onBlur={(e) => { e.currentTarget.value = inr(parseTyped(e.currentTarget.value)) || "0"; }} /></label>)}
    </div>
  );
}

export default function PanFiling({ d, onForm }: { d: PanForm; onForm: (f: PanForm) => void }) {
  const nav = useNavigate();
  const [error, setError] = useState(""), [doubts, setDoubts] = useState<string[] | null>(null), [busy, setBusy] = useState(false), [file, setFile] = useState<File | null>(null), [part, setPart] = useState<"" | "numbers" | "undo">("");
  const run = async (step: () => Promise<unknown>) => { setBusy(true); setError(""); try { await step(); return true; } catch (x) { setError(errorText(x)); setDoubts(x instanceof ApiError && x.code === "doubts" ? (x.body.doubts as string[]) : null); return false; } finally { setBusy(false); } };
  const failed = error && <div className="alert err" role="alert">{error}{doubts && <ul className="tight">{doubts.map((t) => <li key={t}>{t}</li>)}</ul>}</div>;
  if (d.status === "NOT_FILED") return <section className="card stack"><h2>Not filed after all</h2><p style={{ margin: 0 }}>{d.remarks}</p><p className="muted small" style={{ margin: 0 }}>This record stays as it is. Another form took its place.</p></section>;
  if (d.status === "DRAFT") return (
    <form className="card stack" data-part="filed" onSubmit={(e) => { e.preventDefault(); const data = values(e.currentTarget); run(async () => onForm(await byPan.filed(d.id, data, file))); }}>
      <h2>Filed on the portal?</h2>
      <p className="muted small" style={{ margin: 0 }}>Enter what stands on the receipt. The form is locked with it. A change after that is made at TRACES.</p>
      <Receipt start={{ tax: d.totals.tax, interest: d.totals.interest, fee: d.totals.fee }} on={d.pay_on ?? ""} disabled={!d.can.FILE} />
      <label className="field"><span>The receipt, as PDF</span><input type="file" accept="application/pdf,.pdf" name="pdf" disabled={!d.can.FILE} onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></label>
      {failed}
      {doubts && <label className="row"><input type="checkbox" name="sure" value="1" required />It was filed like this. Record it although something does not fit.</label>}
      {d.can.FILE ? <div className="row"><span className="grow" /><button className="btn primary" disabled={busy}>Save as filed</button></div> : <p className="muted small" style={{ margin: 0 }}>Your role may not mark a form as filed. A reviewer or partner does it.</p>}
    </form>
  );
  return (
    <div className="stack">
      <section className="card stack" data-part="filed">
        <div className="row wrap"><h2 className="grow">Filed on {dmy(d.filed_on)}</h2>{d.files.map((f) => <button key={f.id} className="btn sm" title={f.name} disabled={!d.can.PAN} onClick={() => tds.file(f.id).catch((x) => setError(errorText(x)))}>{f.kind === "RECEIPT" ? "The receipt" : "The worksheet as it was filed"}</button>)}</div>
        <dl className="file-totals"><div><dt>Acknowledgement number</dt><dd><span className="copy-pair" data-ack>{d.ack_no}<Copy value={d.ack_no} what="acknowledgement number" /></span></dd></div>
          {d.paid.bsr && <div><dt>BSR code</dt><dd>{d.paid.bsr}</dd></div>}{d.paid.serial_no && <div><dt>Challan serial number</dt><dd>{d.paid.serial_no}</dd></div>}{HEADS.map(([k, label]) => <div key={k}><dt>{label}</dt><dd>{inr(d.paid[k]) || "0"}</dd></div>)}</dl>
        {failed}
        {part === "numbers" && <form className="stack" onSubmit={(e) => { e.preventDefault(); const data = values(e.currentTarget); run(async () => onForm(await byPan.receipt(d.id, data))).then((ok) => ok && setPart("")); }}><Receipt start={{ ...d.paid, ack_no: d.ack_no }} />
          <div className="row"><span className="grow" /><button type="button" className="btn" onClick={() => setPart("")}>Cancel</button><button className="btn primary" disabled={busy}>Save</button></div></form>}
        {part === "undo" && <form className="row wrap ends" onSubmit={(e) => { e.preventDefault(); const why = values(e.currentTarget).reason; run(async () => nav(`/tds/by-pan/${(await byPan.notFiled(d.id, why)).id}`)); }}>
          <label className="field grow"><span>Why it was not filed after all</span><input className="input" name="reason" required maxLength={200} autoFocus /></label><button type="button" className="btn" onClick={() => setPart("")}>Cancel</button><button className="btn primary" disabled={busy}>Start a new draft from it</button></form>}
        {!part && d.can.FILE && <div className="row wrap"><button className="link-btn small" onClick={() => setPart("numbers")}>A number was typed wrongly</button><button className="link-btn small" onClick={() => setPart("undo")}>It was not filed after all</button></div>}
      </section>
      <section className="card stack" data-part="certificates">
        <div className="row wrap"><h2 className="grow">Form {d.certificate} for the {d.purpose === "RENT" ? "landlord" : d.purpose === "CONTRACT" ? "payee" : "seller"}</h2>{d.certificate_due && <span className="small muted">Last day {dmy(d.certificate_due)}</span>}{d.links.TRACES && <a className="btn sm" href={d.links.TRACES.url} target="_blank" rel="noreferrer">Open TRACES</a>}</div>
        <p className="muted small" style={{ margin: 0 }}>It comes from TRACES only. Download it there with the PAN of {d.client_name}, bring it here, and note how it was given.</p>
        {d.certificates.map((c) => <Certificate key={c.id} c={c} d={d} busy={busy} run={run} onForm={onForm} onFail={(x) => setError(errorText(x))} />)}
        {!d.certificates.length && <span className="muted">No tax was deducted, so there is no certificate.</span>}
      </section>
    </div>
  );
}

const STATES = [["NEEDED", "Not asked for"], ["REQUESTED", "Requested"], ["READY", "Ready at TRACES"]] as const;
function Certificate({ c, d, busy, run, onForm, onFail }: { c: PanCert; d: PanForm; busy: boolean; run: (step: () => Promise<unknown>) => Promise<boolean>; onForm: (f: PanForm) => void; onFail: (x: unknown) => void }) {
  const [giving, setGiving] = useState(false), done = c.state === "SENT", none = c.state === "NO_PAN";
  return (
    <div className="stack" data-certificate={c.name} data-state={c.state} style={{ gap: 8 }}>
      <div className="row wrap"><b className="grow">{c.name}</b>
        {!none && !c.file && !done && d.can.PREPARE ? <select className="select" aria-label={`Certificate of ${c.name}`} style={{ width: "auto" }} value={c.state} disabled={busy} onChange={(e) => run(async () => onForm(await byPan.certState(d.id, c.id, e.target.value)))}>{STATES.map(([k, label]) => <option key={k} value={k}>{label}</option>)}</select> : <span className={`badge ${done ? "ok" : none ? "warn" : "indigo"}`}>{c.state_label}</span>}
        {c.overdue && <span className="badge err">Late</span>}
        {c.file ? <button className="btn sm" disabled={!d.can.PAN} onClick={() => tds.file(c.file!).catch(onFail)}>Open the PDF</button> : !none && !done && d.can.PREPARE && <label className={`btn sm${busy ? " off" : ""}`}>Bring the PDF<input type="file" hidden accept="application/pdf,.pdf" aria-label={`PDF of ${c.name}`} disabled={busy} onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) run(async () => onForm(await byPan.certFile(d.id, c.id, f))); }} /></label>}
        {!none && !done && d.can.SEND && !giving && <button className="btn sm" onClick={() => setGiving(true)}>It was given…</button>}</div>
      {done && <span className="small muted">Given on {dmy(c.given_on)}: {c.given}</span>}
      {giving && <form className="row wrap ends" onSubmit={(e) => { e.preventDefault(); const v = values(e.currentTarget); run(async () => onForm(await byPan.certGiven(d.id, c.id, v.how, v.on))).then((ok) => ok && setGiving(false)); }}>
        <label className="field grow"><span>How it was given</span><input className="input" name="how" required maxLength={180} placeholder={c.email ? `by e-mail to ${c.email}` : "by e-mail, on paper"} autoFocus /></label><label className="field"><span>On</span><input className="input" type="date" name="on" required max={today()} defaultValue={today()} /></label>
        <button type="button" className="btn" onClick={() => setGiving(false)}>Cancel</button><button className="btn primary" disabled={busy}>Save</button></form>}
    </div>
  );
}
