// What opens from the check: the result file of the PAN check, the check of challans with the bank, another challan for a deduction, and
// a report to read, print and keep.
import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { dmy, errorText, inr } from "../format";
import { tds, told } from "../tdsApi";
import type { BankFile, Header, PanFile, PanSummary } from "../tdsApi";
import { SidePanel } from "./GstForms";
import { PaperPanel } from "./GstPaper";

const PAN_ANSWERS = [["VALID", "Valid"], ["INVALID", "Invalid"], ["INOPERATIVE", "Inoperative"]] as const;
const BANK_WORDS: Record<string, string> = { bsr: "BSR code", serial_no: "Serial no.", date: "Date", total: "Total", tax: "Tax", surcharge: "Surcharge", cess: "Cess", interest: "Interest", fee: "Fee", other: "Other", code: "Section or code", minor_head: "Type of payment" };
const value = (k: string, v: string) => (k === "date" ? dmy(v) : /^\d+\.\d\d$/.test(v) ? inr(v) || "0" : v);
export const Differs = ({ of }: { of: Record<string, string> }) => <>{Object.entries(of).map(([k, v]) => <div key={k} className="nowrap">{BANK_WORDS[k] ?? k}: the bank has <b>{value(k, v)}</b></div>)}</>;

export const Summary = ({ of }: { of: PanSummary }) => (
  <div className="row small wrap" role="status" data-pan-summary>{([["VALID", "Valid", "ok"], ["NAME_DIFFERS", "Name differs", "warn"], ["INVALID", "Invalid", "err"], ["INOPERATIVE", "Inoperative", "err"], ["UNCHECKED", "Not checked", ""]] as const).filter(([k]) => of[k]).map(([k, label, tone]) => <span key={k} className={`badge ${tone}`}>{label}: {of[k]}</span>)}
    {!of.all && <span className="muted">No PANs in this return.</span>}</div>
);

/** What a person saw on the portal for one PAN. */
export function MarkPan({ payee, onDone }: { payee: { id: number; check_name: string }; onDone: (kept: number) => Promise<unknown> }) {
  const [error, setError] = useState("");
  return (
    <form className="row wrap" onSubmit={async (e) => { e.preventDefault(); setError(""); const f = new FormData(e.currentTarget); try { await onDone((await tds.markPan(payee.id, String(f.get("state")), String(f.get("name") ?? ""))).kept); } catch (x) { setError(errorText(x)); } }}>
      <label className="field"><span>What the portal says</span><select className="select" name="state" required defaultValue=""><option value="" disabled>Choose</option>{PAN_ANSWERS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
      <label className="field grow"><span>Name shown there</span><input className="input" name="name" maxLength={75} defaultValue={payee.check_name} placeholder="It is compared with the name here" /></label>
      <button className="btn" style={{ alignSelf: "end" }}>Save the result</button>
      {error && <div className="alert err" role="alert">{error}</div>}
    </form>
  );
}

/** A file is chosen, what it says is shown, and only then it is saved. */
function useUpload<T>(send: (file: File, save: boolean) => Promise<T>) {
  const [file, setFile] = useState<File | null>(null), [seen, setSeen] = useState<T | null>(null), [error, setError] = useState(""), [busy, setBusy] = useState(false);
  const run = async (f: File, save: boolean): Promise<T | null> => { setBusy(true); setError(""); try { return await send(f, save); } catch (x) { setError(errorText(x)); return null; } finally { setBusy(false); } };
  const pick = async (f?: File) => { setSeen(null); setFile(f ?? null); if (f) setSeen(await run(f, false)); };
  return { file, seen, error, busy, pick, keep: () => (file ? run(file, true) : Promise.resolve(null)), clear: () => { setFile(null); setSeen(null); } };
}

export function PanPanel({ head, service, summary, onClose, onChanged }: { head: Header; service: boolean; summary: PanSummary; onClose: () => void; onChanged: () => Promise<unknown> }) {
  const up = useUpload((f, save) => tds.panFile<PanFile & { done: number; kept: number }>(head.id, f, save));
  const [far, setFar] = useState<{ done: number; all: number } | null>(null), [note, setNote] = useState(""), [error, setError] = useState("");
  const stop = useRef(false);
  const saved = (done: number, kept: number) => `${done} PAN${done === 1 ? "" : "s"} checked.${kept ? ` ${kept} ${told(head, kept === 1 ? "deduction keeps the tax that was deducted" : "deductions keep the tax that was deducted")}; more is due now without a valid PAN, and the check shows it.` : ""}`;
  const ask = async () => {
    setError(""); setNote(""); stop.current = false;
    let done = 0;
    try {
      for (;;) {
        const got = await tds.askService(head.id);
        done += got.done;
        setFar({ done, all: done + got.left });
        if (got.error) { setError(got.error); break; }
        if (!got.left || !got.done || stop.current) break;
      }
    } catch (x) { setError(errorText(x)); }
    setFar(null); setNote(saved(done, 0));
    await onChanged();
  };
  const seen = up.seen;
  return (
    <SidePanel title="Check PANs" note={`${summary.all} in this return`} wide onClose={() => { stop.current = true; onClose(); }}>
      <Summary of={summary} />
      {note && <div className="alert ok" role="status">{note}</div>}
      {(error || up.error) && <div className="alert err" role="alert">{error || up.error}</div>}
      <section className="card stack"><h3>With the result file of the portal</h3>
        <p className="muted small">Check the PANs in bulk on the portal, download the result and choose it here (Excel, CSV or text). You see what it says before anything is saved. The file is kept with the return.</p>
        <input type="file" aria-label="Result file" accept=".xlsx,.xls,.csv,.txt,.zip" disabled={up.busy} onChange={(e) => up.pick(e.target.files?.[0])} />
        {up.busy && <span className="muted" role="status">Reading…</span>}
        {seen && <>
          <div className="small">{seen.rows.length} of the PANs here are in the file.{seen.unknown > 0 && ` ${seen.unknown} in the file belong to nobody in this return.`}{seen.missing.length > 0 && ` Not in the file: ${seen.missing.slice(0, 5).join(", ")}${seen.missing.length > 5 ? ` and ${seen.missing.length - 5} more` : ""}.`}</div>
          {seen.rows.length > 0 && <div className="grid-scroll"><table className="list tight"><thead><tr><th>Name here</th><th>PAN</th><th>The file says</th><th>Name in the records</th><th>Result</th></tr></thead>
            <tbody>{seen.rows.map((r) => <tr key={r.id} className={r.state && r.state !== "VALID" ? "differs" : ""}><td>{r.name}</td><td className="nowrap">{r.pan}</td><td>{r.said}</td><td>{r.check_name}</td><td>{r.label}</td></tr>)}</tbody></table></div>}
          <div className="row"><button className="btn primary" disabled={up.busy || !seen.rows.some((r) => r.state)} onClick={async () => { const got = await up.keep(); if (got) { up.clear(); setNote(saved(got.done, got.kept)); await onChanged(); } }}>Save these results</button></div>
        </>}
      </section>
      <section className="card stack"><h3>By hand</h3><p className="muted small">Open a person in the list "PANs" of the check, or in the table of {head.words.deductee.toLowerCase()}s under More, and enter what the portal says.</p></section>
      <section className="card stack"><h3>With a PAN verification service</h3>
        {service ? <div className="row"><button className="btn" disabled={!!far || !summary.UNCHECKED} onClick={ask}>Check the {summary.UNCHECKED} that are not checked</button>{far && <><progress max={far.all} value={far.done} aria-label="Checked" /><span role="status">{far.done} of {far.all}</span><button className="btn sm" onClick={() => { stop.current = true; }}>Stop</button></>}</div>
          : <p className="muted small">Not set up. It needs a contract with a licensed service and its key. Until then no PAN leaves this program.</p>}
      </section>
    </SidePanel>
  );
}

export function BankPanel({ head, onClose, onChanged }: { head: Header; onClose: () => void; onChanged: () => Promise<unknown> }) {
  const up = useUpload((f, save) => tds.bankFile(head.id, f, save) as Promise<BankFile>);
  const [note, setNote] = useState("");
  const seen = up.seen;
  return (
    <SidePanel title="Check challans with the bank" wide onClose={onClose}>
      <p className="muted small">Choose the challan receipts (PDF), or a list of payments (Excel or CSV) that you downloaded from the portal. BSR code, date, serial number, amounts, {head.words.code.toLowerCase()} and type of payment are compared. Nothing is saved before you say so.</p>
      {note && <div className="alert ok" role="status">{note}</div>}
      {up.error && <div className="alert err" role="alert">{up.error}</div>}
      <input type="file" aria-label="Receipts or list of payments" accept=".pdf,.xlsx,.xls,.csv,.txt,.zip,.csi" disabled={up.busy} onChange={(e) => { setNote(""); up.pick(e.target.files?.[0]); }} />
      {up.busy && <span className="muted" role="status">Reading…</span>}
      {seen && <>
        <div className="small">{seen.found} payment{seen.found === 1 ? "" : "s"} in the file.</div>
        <div className="grid-scroll"><table className="list tight"><thead><tr><th>Date</th><th>Serial no.</th><th>BSR code</th><th className="num">Total</th><th>Result</th><th>What differs</th></tr></thead>
          <tbody>{seen.rows.map((r) => <tr key={r.id} className={r.state && r.state !== "MATCHED" ? "differs" : ""}><td className="nowrap">{dmy(r.date)}</td><td>{r.serial_no}</td><td>{r.bsr}</td><td className="num">{inr(r.total)}</td><td>{r.label}</td><td><Differs of={r.differs} /></td></tr>)}
            {!seen.rows.length && <tr><td colSpan={6} className="muted">No challan is entered in this return.</td></tr>}</tbody></table></div>
        {seen.not_here.length > 0 && <div className="alert warn"><b>In the file, but not entered here:</b>{seen.not_here.map((x, i) => <div key={i}>{x.date ? dmy(x.date) : "No date"}, serial {x.serial_no || "?"}, BSR {x.bsr || "?"}, {inr(x.total)}</div>)}</div>}
        <div className="row"><button className="btn primary" disabled={up.busy || !seen.rows.some((r) => r.state)} onClick={async () => { const got = await up.keep(); if (got) { up.clear(); setNote(`${got.saved ?? 0} challan${got.saved === 1 ? "" : "s"} checked.`); await onChanged(); } }}>Save the results</button></div>
      </>}
    </SidePanel>
  );
}

export function MovePanel({ head, row, name, onClose, onChanged }: { head: Header; row: number; name: string; onClose: () => void; onChanged: () => Promise<unknown> }) {
  const q = useQuery({ queryKey: ["tds-other-challans", head.id, row], queryFn: () => tds.otherChallans(head.id, row), staleTime: 0, gcTime: 0 });
  const [to, setTo] = useState<number | null>(null), [error, setError] = useState("");
  const list = q.data?.challans;
  return (
    <SidePanel title="Another challan" note={name} onClose={onClose} foot={<><span className="grow" /><button className="btn" onClick={onClose}>Cancel</button><button className="btn primary" disabled={to === null} onClick={async () => { setError(""); try { await tds.moveTo(head.id, row, to!); await onChanged(); onClose(); } catch (x) { setError(errorText(x)); } }}>Move it there</button></>}>
      {(error || q.error) && <div className="alert err" role="alert">{error || errorText(q.error)}</div>}
      {!list ? !q.error && <div className="muted">Looking…</div> : list.length ? <><p className="muted small">These challans have room for it. Those of the same {head.words.code.toLowerCase()} come first.</p>
        <div className="stack" role="radiogroup" style={{ gap: 6 }}>{list.map((c) => <label key={c.value} className="row"><input type="radio" name="to" checked={to === c.value} onChange={() => setTo(c.value)} />{c.label}</label>)}</div></>
        : <div className="alert info">No other challan has room for it. Enter a further challan first.</div>}
    </SidePanel>
  );
}

export function ReportPanel({ head, kind, onClose, onChanged }: { head: Header; kind: string; onClose: () => void; onChanged: () => Promise<unknown> }) {
  const q = useQuery({ queryKey: ["tds-paper", head.id, kind], queryFn: () => tds.paper(head.id, kind), staleTime: 0, gcTime: 0 });
  const [kept, setKept] = useState("");
  return <PaperPanel q={q} who={head.client_name} onFile={(as) => tds.paperFile(head.id, kind, as)} onClose={onClose}
                     extra={head.can.PREPARE && <button className="btn" title="Keeps it as it is today, with your name" onClick={async () => { try { const f = await tds.keepPaper(head.id, kind); setKept(`Saved, version ${f.version}`); await onChanged(); } catch (x) { setKept(errorText(x)); } }}>{kept || "Save this version"}</button>} />;
}
