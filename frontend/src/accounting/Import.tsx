// The import window: choose the file, match its columns, look at every line, import. The server reads the file and runs it once without keeping anything for the preview.
import { useEffect, useState, type ReactNode } from "react";
import { http, openFile } from "../api";
import type { Answer, Here } from "./api";
import { payoutFile } from "./Banking";
import { choose, perform, plainOpts } from "./run";
import { Busy, closeWin, DateIn, Ic, openWin, Pick, toast, why, type Opt } from "./ui";

export interface Batch { id: number; at: string; file: string; what: string; said: string; state: string; can: boolean }
interface Start { what: string; note: string; must: string[]; codes: string[]; seps: string[]; same: string[]; auto: boolean; day: string; last: Batch[] }
interface Mapped { batch: number; file: string; n: number; head: string[]; first: string[]; at: Record<string, number>; fields: [string, boolean][]; how: string; dec: string; dates: string[]; decimals: string[]; day: string; kept: boolean; again: boolean }
export interface LedgerMap { key: string; group: string; dr: string; cr: string; v: string }
export interface Line { n: string; state: string; text: string; amt: string; why: string }
interface Previewed { ready: number; check: number; old: number; bad: number; notes: [string, string][]; more: number; maps: LedgerMap[]; mapOpts: Opt[]; rows: Line[] }

const STATE: Record<string, [string, string]> = { ok: ["g", "Ready"], check: ["a", "To check"], old: ["", "Skipped"], bad: ["r", "Not taken"] };
export const Row = ({ l, must, children }: { l: string; must?: boolean; children: ReactNode }) => <div className={`f ${must ? "must" : ""}`} style={{ marginBottom: 9 }}><label>{l}{must ? "*" : ""}</label><div>{children}</div></div>;
export const Steps = ({ of, at }: { of: string[]; at: number }) => <div className="steps">{of.map((s, i) => <span key={s} className={i === at ? "on" : ""} aria-current={i === at ? "step" : undefined}><i>{i + 1}</i>{s}</span>)}</div>;
export const Warn = ({ t, children }: { t?: string; children: ReactNode }) => <div className={`warn ${t ?? ""}`} style={{ margin: "0 0 8px" }}>{children}</div>;

export function DropFile({ files, take, many, accept, text }: { files: File[]; take: (f: File[]) => void; many?: boolean; accept: string; text: string }) {
  const [over, setOver] = useState(false);
  return <div className={`drop ${over ? "on" : ""}`} onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={(e) => { e.preventDefault(); setOver(false); const f = [...e.dataTransfer.files]; if (f.length) take(many ? f : f.slice(0, 1)); }}>
    <button type="button" className="btn" onClick={() => choose(!!many, (f) => take([...f]), accept)}><Ic n="up" />{many ? "Choose Files" : "Choose File"}</button>
    {files.length ? files.map((f) => <p key={f.name} style={{ margin: "6px 0 0" }}><b>{f.name}</b></p>) : <p style={{ margin: "6px 0 0" }}>{text}</p>}</div>;
}

/** Every ledger of the file and the account it goes to. */
export function LedgerMaps({ maps, opts, take }: { maps: LedgerMap[]; opts: Opt[]; take: (key: string, v: string) => void }) {
  const [find, setFind] = useState(""), [open, setOpen] = useState(false), name = new Map(opts.map((o) => [o[0], o[1]])), gaps = maps.filter((m) => !m.v).length;
  const shown = maps.filter((m) => (!open || !m.v || m.v.startsWith("new:")) && (!find || `${m.key} ${m.group} ${name.get(m.v) ?? ""}`.toLowerCase().includes(find.toLowerCase())));
  return <><div className="tools" style={{ padding: 0, border: 0, marginBottom: 8 }}><div className="find" style={{ maxWidth: 280, height: 31 }}><input placeholder="Search a ledger" aria-label="Search a ledger" value={find} onChange={(e) => setFind(e.target.value)} /></div>
    <label className="tick"><input type="checkbox" checked={open} onChange={(e) => setOpen(e.target.checked)} />Only new and open ones</label><span className="sp" />{gaps > 0 && <b className="red">{gaps} without an account</b>}</div>
    <div className="ofl" style={{ maxHeight: 330, overflow: "auto" }}><table className="t tight"><thead><tr><th>Ledger in the file</th><th>Group</th><th className="r">Debit</th><th className="r">Credit</th><th style={{ width: 300 }}>Account here</th></tr></thead>
      <tbody>{shown.slice(0, 400).map((m) => <tr key={m.key}><td>{m.key}</td><td>{m.group}</td><td className="r">{m.dr}</td><td className="r">{m.cr}</td><td><Pick label={`Account for ${m.key}`} ph="Choose the account" text={name.get(m.v) ?? ""} v={m.v} opts={opts} take={(v) => take(m.key, v)} /></td></tr>)}</tbody></table></div>
    {shown.length > 400 && <p className="note">{shown.length - 400} more. Use the search.</p>}</>;
}

export const Lines = ({ rows, more, what = "Line" }: { rows: Line[]; more: number; what?: string }) => <><div className="ofl" style={{ maxHeight: 340, overflow: "auto" }}><table className="t tight"><thead><tr><th>{what}</th><th>Record</th><th className="r">Amount</th><th /><th>Reason</th></tr></thead>
  <tbody>{rows.map((r, n) => <tr key={n}><td>{r.n}</td><td>{r.text}</td><td className="r">{r.amt}</td><td><span className={`chip ${STATE[r.state]?.[0] ?? ""}`}>{STATE[r.state]?.[1] ?? r.state}</span></td><td style={{ overflowWrap: "anywhere" }}>{r.why}</td></tr>)}</tbody></table></div>
  {more > 0 && <p className="note">{more} more lines are not shown. Lines with a reason always stand here first.</p>}</>;

export function History({ here, rows, done, show }: { here: Here; rows: Batch[]; done: () => void; show?: (id: number) => void }) {
  const undo = (id: number) => perform(here, (_, ok, token) => here.api.post<Answer>("import", { do: "undo", id, ok, token }), { done });
  return <div className="ofl"><table className="t tight"><thead><tr><th>Date</th><th>Import</th><th>File</th><th>Result</th><th>Status</th><th /></tr></thead>
    <tbody>{rows.map((b) => <tr key={b.id}><td>{b.at}</td><td>{b.what}</td><td style={{ overflowWrap: "anywhere" }}>{b.file}</td><td>{b.said}</td><td>{b.state}</td><td className="r nw">{show && b.state === "Imported" && <button type="button" className="btn sm" style={{ marginRight: 6 }} onClick={() => show(b.id)}>Show</button>}{b.can && <button type="button" className="btn sm" onClick={() => undo(b.id)}>Undo</button>}</td></tr>)}</tbody></table></div>;
}

export function Wizard({ here, what, close }: { here: Here; what: string; close: () => void }) {
  const { api } = here;
  const [s, setS] = useState<Start | null>(null), [bad, setBad] = useState(""), [step, setStep] = useState(0), [busy, setBusy] = useState(false), [file, setFile] = useState<File[]>([]), [o, setO] = useState<Record<string, string>>({});
  const [m, setM] = useState<Mapped | null>(null), [keep, setKeep] = useState(true), [maps, setMaps] = useState<Record<string, string>>({}), [stale, setStale] = useState(false), [p, setP] = useState<Previewed | null>(null), [left, setLeft] = useState<{ batch: number; n: number } | null>(null);
  const load = () => api.get<Start>("import", { what }).then((x) => { setS(x); setO((v) => ({ same: x.same[0], day: x.day, ...v })); }, (e) => setBad(why(e)));
  useEffect(() => { void load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  if (bad) return <Warn t="bad">{bad}</Warn>;
  if (!s) return <Busy on />;
  const wait = async (f: () => Promise<void>) => { setBusy(true); try { await f(); } catch (x) { toast(why(x), true); } finally { setBusy(false); } };
  const sample = (k: string) => openFile(`/accounting/${here.client}/import?what=${encodeURIComponent(what)}&sample=${k}`, undefined, true).catch((e) => toast(why(e), true));
  const read = () => wait(async () => {
    const f = new FormData();
    f.append("do", "read"); f.append("what", what); f.append("file", file[0]);
    Object.entries(o).forEach(([k, x]) => x && f.append(k, x));
    const got = await http.upload<Mapped>(`${api.at}/import`, f);
    setM(got); setMaps({}); setP(null); setStep(1);
    if (got.day) setO((v) => ({ ...v, day: got.day }));
  });
  const look = (mine = maps) => wait(async () => { setP(await api.post<Previewed>("import", { do: "preview", what, batch: m!.batch, at: m!.at, how: m!.how, dec: m!.dec, maps: mine, keep, same: o.same, day: o.day })); setStale(false); setStep(2); });
  const take = () => { setBusy(true); void perform(here, async (_, ok, token) => {
    const a = await api.post<Answer & { batch?: number; left?: number }>("import", { do: "take", what, batch: m!.batch, ok, token });
    if (!a.ask) { if (a.left) { setLeft({ batch: a.batch!, n: a.left }); setStep(3); } else close(); }
    return a;
  }).finally(() => setBusy(false)); };
  const gaps = m?.fields.filter(([f, must]) => must && m.at[f] < 0).map(([f]) => f) ?? [];
  return <>
    <Busy on={busy} />
    {step < 3 && <Steps of={["Configure", "Map Fields", "Preview"]} at={step} />}
    {step === 0 && <form onSubmit={(e) => { e.preventDefault(); if (!file.length) { toast("Choose the file", true); return; } void read(); }}>
      <p style={{ marginTop: 0 }}>Download a <button type="button" className="btn link" onClick={() => sample("XLSX")}>sample XLSX</button> or <button type="button" className="btn link" onClick={() => sample("CSV")}>sample CSV</button> and compare it with your file. Any order of the columns is fine.</p>
      {s.note && <Warn>{s.note}</Warn>}
      <Row l="File" must><DropFile files={file} take={setFile} accept=".csv,.tsv,.txt,.xls,.xlsx" text="or drop it here. CSV, TSV, XLS, XLSX, up to 5 MB." /></Row>
      <Row l="Duplicate handling"><div className="seg">{s.same.map((x) => <label key={x}><input type="radio" name="same" checked={o.same === x} onChange={() => setO({ ...o, same: x })} />{x}</label>)}</div><small>Skip leaves what is there. Overwrite changes it to what the file says.</small></Row>
      {s.day && <Row l="As on" must><DateIn label="As on" v={o.day ?? ""} today={here.frame.today} take={(x) => setO({ ...o, day: x })} /><small>When the file names a date in its title, that date is taken</small></Row>}
      {s.auto && <Row l="Numbers"><label className="tick"><input type="checkbox" checked={o.auto === "1"} onChange={(e) => setO({ ...o, auto: e.target.checked ? "1" : "" })} />Give new numbers from the series of these books, not those of the file</label></Row>}
      <Row l="Password of the file"><input className="in" type="password" autoComplete="new-password" aria-label="Password of the file" placeholder="only when the file is protected" value={o.password ?? ""} onChange={(e) => setO({ ...o, password: e.target.value })} /><small>Used once to open the file, not stored</small></Row>
      <Row l="Character Encoding"><Pick label="Character Encoding" ph="Found by itself" text={o.code ?? ""} v={o.code ?? ""} opts={[["", "Found by itself"], ...plainOpts(s.codes)!]} take={(x) => setO({ ...o, code: x })} /></Row>
      <Row l="File Delimiter"><Pick label="File Delimiter" ph="Found by itself" text={o.sep ?? ""} v={o.sep ?? ""} opts={[["", "Found by itself"], ...plainOpts(s.seps)!]} take={(x) => setO({ ...o, sep: x })} /></Row>
      <div style={{ display: "flex", gap: 9, marginTop: 14 }}><button className="btn main" disabled={busy || !file.length}>Next</button><button type="button" className="btn" onClick={close}>Cancel</button></div>
      {s.last.length > 0 && <><h3 style={{ marginTop: 20 }}>Last imports</h3><History here={here} rows={s.last} done={load} /></>}
    </form>}
    {step === 1 && m && <>
      <p style={{ marginTop: 0 }}>{m.file}: <span className="green">{m.n} {m.n === 1 ? "line" : "lines"} read</span></p>
      {m.again && <Warn>This file was imported before. What is there already is {o.same === s.same[1] ? "written over" : "skipped"}.</Warn>}
      {m.kept && <Warn t="ok">The choices of your last import are filled in.</Warn>}
      <div className="ofl" style={{ maxHeight: 360, overflow: "auto" }}><table className="t tight"><thead><tr><th>CA Mitra field</th><th>Column of the file</th><th>First line</th></tr></thead><tbody>{m.fields.map(([f, must]) => { const i = m.at[f]; return <tr key={f}><td>{f}{must && <span className="red">*</span>}</td>
        <td style={{ width: 300 }}><Pick label={f} text={i >= 0 ? m.head[i] : ""} v={String(i)} opts={[["-1", "Select"], ...m.head.map((h, k): Opt => [String(k), h])]} take={(x) => setM({ ...m, at: { ...m.at, [f]: Number(x || -1) } })} /></td><td>{i >= 0 ? m.first[i] : ""}</td></tr>; })}</tbody></table></div>
      <div style={{ marginTop: 12 }}><Row l="Date format"><Pick label="Date format" text={m.how} v={m.how} opts={plainOpts(m.dates)} take={(x) => x && setM({ ...m, how: x })} /></Row>
        <Row l="Decimal format"><Pick label="Decimal format" text={m.dec} v={m.dec} opts={plainOpts(m.decimals)} take={(x) => x && setM({ ...m, dec: x })} /></Row></div>
      <label className="tick"><input type="checkbox" checked={keep} onChange={(e) => setKeep(e.target.checked)} />Save these selections for use during future imports</label>
      {gaps.length > 0 && <p className="red">Choose the column for: {gaps.join(", ")}</p>}
      <div style={{ display: "flex", gap: 9, marginTop: 14 }}><button type="button" className="btn" onClick={() => setStep(0)}>Previous</button><button type="button" className="btn main" disabled={busy || gaps.length > 0} onClick={() => look()}>Next</button></div>
    </>}
    {step === 2 && p && <>
      {p.maps.length > 0 && <><LedgerMaps maps={p.maps.map((x) => ({ ...x, v: maps[x.key] ?? x.v }))} opts={p.mapOpts} take={(k, v) => { setMaps({ ...maps, [k]: v }); setStale(true); }} /><p><button type="button" className={`btn ${stale ? "main" : ""}`} disabled={busy || !stale} onClick={() => look()}>Check again with these accounts</button></p></>}
      <Warn t={p.ready ? "ok" : ""}>{p.ready} {p.ready === 1 ? "record is" : "records are"} ready to import{p.check > 0 && `, ${p.check} of them to check`}</Warn>
      {p.old > 0 && <Warn>{p.old} {p.old === 1 ? "record is" : "records are"} there already and will be skipped</Warn>}
      {p.bad > 0 && <Warn t="bad">{p.bad} {p.bad === 1 ? "record" : "records"} will not be imported. The reason stands beside each.</Warn>}
      {p.notes.map(([t, x]) => <Warn key={x} t={t}>{x}</Warn>)}
      <Lines rows={p.rows} more={p.more} />
      {p.bad > 0 && <p><button type="button" className="btn link" onClick={() => m && errors(here, what, m.batch)}>Download the lines with errors</button> Correct them in Excel and import that file.</p>}
      <div style={{ display: "flex", gap: 9, marginTop: 14 }}><button type="button" className="btn" onClick={() => setStep(1)}>Previous</button><button type="button" className="btn main" disabled={busy || stale || !p.ready} onClick={take}>Import</button><button type="button" className="btn" onClick={close}>Cancel</button></div>
    </>}
    {step === 3 && left && <><Warn t="ok">The import is done.</Warn><Warn>{left.n} {left.n === 1 ? "record was" : "records were"} not taken.</Warn><div style={{ display: "flex", gap: 9, marginTop: 14 }}><button type="button" className="btn main" onClick={() => errors(here, what, left.batch)}>Download the lines with errors</button><button type="button" className="btn" onClick={close}>Close</button></div></>}
  </>;
}
const errors = (here: Here, what: string, batch: number) => openFile(`/accounting/${here.client}/import?what=${encodeURIComponent(what)}&errors=${batch}`, undefined, true).catch((e) => toast(why(e), true));

/** The payouts of a payment company: the clearing account, then the file. What follows is the window of Banking. */
function Payout({ here, clear, close }: { here: Here; clear: Opt[]; close: () => void }) {
  const [at, setAt] = useState(clear.length === 1 ? clear[0][0] : ""), [file, setFile] = useState<File[]>([]);
  if (!clear.length) return <><Warn>There is no clearing account yet. Make an account of the type Payment Clearing for Razorpay, Amazon or Flipkart first.</Warn><button type="button" className="btn main" onClick={() => { close(); here.go("coa/new"); }}>New Account</button></>;
  return <form onSubmit={(e) => { e.preventDefault(); close(); void payoutFile(here, at, file[0]); }}>
    <p style={{ marginTop: 0 }}>The report of the payouts with Date, Gross, Fee, GST and Net. <button type="button" className="btn link" onClick={() => openFile(`/accounting/${here.client}/import?what=Payout%20report&sample=CSV`, undefined, true).catch((e) => toast(why(e), true))}>Sample file</button></p>
    <Row l="Clearing account" must><Pick label="Clearing account" text={clear.find((c) => c[0] === at)?.[1] ?? ""} v={at} opts={clear} take={setAt} /></Row>
    <Row l="File" must><DropFile files={file} take={setFile} accept=".csv,.tsv,.xls,.xlsx" text="or drop it here" /></Row>
    <div style={{ display: "flex", gap: 9, marginTop: 14 }}><button className="btn main" disabled={!at || !file.length}>Next</button><button type="button" className="btn" onClick={close}>Cancel</button></div>
  </form>;
}

const KIND: Record<string, string> = { "receipts/Payments": "Payments Received", "payments/Payments": "Payments Made", "journals/Journals": "Manual Journals" };
/** From a menu entry, "Import Invoices", or from the settings page, "Invoices". */
export function importWindow(here: Here, page: string, entry: string, clear: Opt[] = []) {
  if (entry.startsWith("Payout report")) { const w: number = openWin("Import Payout Report", <Payout here={here} clear={clear} close={() => closeWin(w)} />, { w: 640 }); return; }
  if (entry.endsWith("from Tally")) { here.go("settings/Import from Tally"); return; }
  const name = entry.replace(/^Import /, ""), what = KIND[`${page}/${name}`] ?? name;
  const id: number = openWin(`Import ${what}`, <Wizard here={here} what={what} close={() => closeWin(id)} />, { w: 1000 });
}
