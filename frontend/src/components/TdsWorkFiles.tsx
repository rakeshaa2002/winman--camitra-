// The windows for the file itself: new, open, save, the year, what comes in from other files, Excel in and out, and pasted rows.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { errorText } from "../format";
import TdsImport from "../pages/TdsImport";
import { OwnReturn } from "../pages/TdsEmployee";
import { tds } from "../tdsApi";
import { intake, running } from "../tdsImportApi";
import type { ImportHead } from "../tdsImportApi";
import { work, type Pasted, type WorkFile } from "../tdsWorkApi";
import { Btn, Frame, Said, Wrong, useTry, type WinProps } from "./TdsWorkFrame";
import { StateOf } from "./TdsImportBits";

const FILES = ".xlsx,.xlsm,.csv,.txt,.fvu,.tds,.zip,.pdf,.csi", RETURNS = ".txt,.fvu,.tds,.zip";
const before = (fy: string) => `${Number(fy.slice(0, 4)) - 1}-${fy.slice(2, 4)}`;

/** Asked before something is thrown away. The safe answer has the focus. */
export function Ask({ title, children, yes, onYes, onClose, busy, error }: { title: string; children: React.ReactNode; yes: string; onYes: () => void; onClose: () => void; busy?: boolean; error?: string }) {
  return <Frame title={title} name="ask-yes" width={460} onClose={onClose} foot={<><Btn disabled={busy} onClick={onYes} data-yes>{yes}</Btn><Btn main data-first onClick={onClose}>No</Btn></>}>{children}<Wrong text={error ?? ""} /></Frame>;
}

export function NewWindow({ page, onClose, onGo }: WinProps) {
  const { busy, error, run } = useTry(), qc = useQueryClient();
  const go = () => run(async () => { await work.start(page.file.fy); qc.removeQueries({ queryKey: ["tds-work", "new"] }); onGo({ file: "new", form: page.forms[0].number, quarter: "1", screen: "deductor" }); });
  useEffect(() => { if (!page.file.new) void go(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  if (!page.file.new) return error ? <Frame title="New file" onClose={onClose}><Wrong text={error} /></Frame> : null;
  return <Ask title="New file" yes="Yes, begin again" busy={busy} error={error} onYes={go} onClose={onClose}><p>The New File that is open has no name yet. A new one takes its place, and what was typed is lost. Save it first if you need it.</p><p>Begin with an empty file?</p></Ask>;
}

export function SaveWindow({ page, onClose, onSay, onGo, win }: WinProps) {
  const copy = win.kind === "saveAs" && !page.file.new, key = page.file.new ? "new" : String(page.file.id);
  const q = useQuery({ queryKey: ["tds-save", page.file.id], queryFn: () => work.file(key), staleTime: 0, gcTime: 0 }), d = q.data;
  const [name, setName] = useState<string | null>(null), [client, setClient] = useState(""), [status, setStatus] = useState<string | null>(null), [born, setBorn] = useState(""), [more, setMore] = useState(false), { busy, error, run } = useTry(), qc = useQueryClient();
  const text = name ?? (copy ? "" : d?.suggest ?? "");
  const kind = status ?? d?.status ?? "", chosen = client ? undefined : d?.statuses.find((s) => s.value === kind), asks = chosen?.born ?? "";
  const done = !page.file.new && !copy;
  useEffect(() => { if (done) { onSay("Everything is saved. Every change is saved by itself."); onClose(); } }, []); // eslint-disable-line react-hooks/exhaustive-deps
  if (done) return null;
  const save = (e: React.FormEvent) => {
    e.preventDefault();
    run(async () => {
      const got = copy ? await work.saveAs(key, text) : await work.save(key, { name: text, client: client || undefined, status: client ? undefined : kind || undefined, born: asks ? born || undefined : undefined });
      qc.invalidateQueries({ queryKey: ["tds-files"] }); qc.invalidateQueries({ queryKey: ["tds-menus"] }); qc.removeQueries({ queryKey: ["tds-work", "new"] });
      onSay(`${got.name} is saved. From now on every change is saved by itself.`);
      onGo({ file: String(got.id) });
    });
  };
  return (
    <Frame title={copy ? "Save As" : "Create New File"} name="save" width={500} onClose={onClose}>
      <form onSubmit={save}>
        <div className="tw-rowf"><label htmlFor="tw-name">Enter File Name</label><input id="tw-name" type="text" data-first maxLength={100} value={text} onChange={(e) => setName(e.target.value)} />
          {!copy && <><label htmlFor="tw-client">Client</label><select id="tw-client" value={client} onChange={(e) => { setClient(e.target.value); const c = d?.clients.find((x) => String(x.value) === e.target.value); if (c && !name) setName(c.label); }}><option value="">New client</option>{d?.clients.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}</select>
            {!client && <><label htmlFor="tw-status">Status</label><select id="tw-status" value={kind} onChange={(e) => setStatus(e.target.value)}><option value="">Pick the status</option>{d?.statuses.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}</select></>}
            {asks && <><label htmlFor="tw-born">{asks}</label><input id="tw-born" type="date" value={born} onChange={(e) => setBorn(e.target.value)} /></>}</>}</div>
        {!copy && chosen && !chosen.needs && !born && <p className="tw-small">{asks} can wait. Until you enter it, the client's page shows {d?.begins}.</p>}
        {copy && <p>The new file gets the deductor, the deductees, the challans and the deductions of this one. Its TAN stays empty, because one TAN belongs to one file.</p>}
        {!copy && <button type="button" className="tw-more" aria-expanded={more} onClick={() => setMore(!more)}>{more ? "Hide Details <<" : "Show Details >>"}</button>}
        {more && <table className="tw-tb" style={{ margin: "8px 0", width: "100%" }}><tbody>{[["Tax Year", page.file.fy], ["Name of the deductor", d?.suggest || "not typed yet"], ["PAN", d?.pan || "not typed yet"], ["In this file", "all four forms and all four quarters of one TAN"]].map(([a, b]) => <tr key={a}><td>{a}</td><td>{b}</td></tr>)}</tbody></table>}
        <Wrong text={error || (q.error ? errorText(q.error) : "")} />
        <div className="tw-foot"><button className="tw-btn tw-main" disabled={busy || !text.trim()}>Save</button><Btn onClick={onClose}>Close</Btn></div>
      </form>
    </Frame>
  );
}

/** File list, open and search. With `fy` only the files of that year, for "Import … files". */
export function OpenWindow({ page, onClose, onGo, onSay, win }: WinProps) {
  const bring = win.kind === "importYear", [text, setText] = useState(""), [fy, setFy] = useState(bring ? before(page.file.fy) : page.file.fy), [on, setOn] = useState<number | null>(null), [asking, setAsking] = useState<WorkFile | null>(null), { busy, error, run } = useTry(), qc = useQueryClient();
  const q = useQuery({ queryKey: ["tds-files", text, fy], queryFn: () => work.files(text, fy), staleTime: 0, placeholderData: (old) => old }), files = q.data?.files ?? [], chosen = files.find((f) => f.id === on);
  const take = (f: WorkFile | undefined) => {
    if (!f) return onSay("Select a file first.");
    if (!bring) return onGo({ file: String(f.id), screen: page.screen === "salary" ? "deductor" : page.screen });
    run(async () => { const got = await work.year(String(f.id), page.file.fy); qc.invalidateQueries({ queryKey: ["tds-files"] }); onSay(`${f.name}: the deductor and the deductees of ${f.fy} are in ${page.file.fy} now.`); onGo({ file: String(got.file), screen: "deductor" }); });
  };
  const remove = () => run(async () => { await work.deleteFile(asking!.id); setAsking(null); setOn(null); await qc.invalidateQueries({ queryKey: ["tds-files"] }); await qc.invalidateQueries({ queryKey: ["tds-menus"] }); if (asking!.id === page.file.id) onGo({ file: "new", screen: "deductor" }); });
  return <>
    <Frame title={bring ? `Import ${fy.slice(2)} files` : "File List / Open / Search"} name="open" width={560} onClose={onClose} foot={<>{!bring && <Btn disabled={busy || !chosen} onClick={() => setAsking(chosen!)}>Delete</Btn>}<Btn main disabled={busy || !chosen} onClick={() => take(chosen)}>OK</Btn><Btn onClick={onClose}>Cancel</Btn></>}>
      {bring && <p>Choose a file of {fy}. Its deductor and its deductees are taken into {page.file.fy}; challans and deductions are not.</p>}
      <div className="tw-line"><input className="tw-fld tw-grow" type="search" data-first aria-label="Search" placeholder="Type search text here" value={text} onChange={(e) => { setText(e.target.value); setOn(null); }}
        onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); take(chosen ?? files[0]); } if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); const i = files.findIndex((f) => f.id === on); setOn(files[Math.min(Math.max(i + (e.key === "ArrowDown" ? 1 : -1), 0), files.length - 1)]?.id ?? null); } }} />
        {!bring && <select className="tw-fld" aria-label="Year" value={fy} onChange={(e) => { setFy(e.target.value); setOn(null); }}>{q.data?.years.map((y) => <option key={y}>{y}</option>)}</select>}</div>
      <div className="tw-list" role="listbox" aria-label="Files">{files.map((f) => <button key={f.id} type="button" role="option" aria-selected={f.id === on} className={f.id === on ? "tw-on" : ""} onClick={() => setOn(f.id)} onDoubleClick={() => take(f)}>{f.name}<small>{f.tan || "no TAN yet"}{f.demo ? ", Demo" : ""}{f.filed ? ", has a filed return" : ""}</small></button>)}
        {q.data && !files.length && <p className="tw-none">{text ? "No file with this text." : `No file of ${fy} yet.`}</p>}</div>
      <Wrong text={asking ? "" : error || (q.error ? errorText(q.error) : "")} />
    </Frame>
    {asking && <Ask title="Delete file" yes="Yes, delete it" busy={busy} error={error} onYes={remove} onClose={() => setAsking(null)}><p>Delete <b>{asking.name}</b> of {asking.fy} with everything typed in it? This cannot be taken back.</p></Ask>}
  </>;
}

export function YearWindow({ page, place, onClose, onGo }: WinProps) {
  const [fy, setFy] = useState(page.file.fy), { busy, error, run } = useTry();
  const ok = () => (fy === page.file.fy ? onClose() : run(async () => { const got = await work.year(place.file, fy); onGo({ file: String(got.file), screen: page.screen === "salary" ? "deductor" : page.screen }); }));
  return (
    <Frame title={`Select ${page.year_word}`} name="year" width={420} onClose={onClose} foot={<><Btn main disabled={busy} onClick={ok}>OK</Btn><Btn onClick={onClose}>Close</Btn></>}>
      <div className="tw-list" style={{ height: 176 }} role="listbox" aria-label={page.year_word}>{page.years.map((y) => <button key={y} type="button" role="option" aria-selected={y === fy} data-first={y === fy ? "" : undefined} className={y === fy ? "tw-on" : ""} onClick={() => setFy(y)} onFocus={() => setFy(y)} onDoubleClick={ok}>{y}</button>)}</div>
      <p className="tw-small">For another year a new file is opened, with the same deductor and the same deductees. Nothing of this year is changed.</p><Wrong text={error} />
    </Frame>
  );
}

// ---------------------------------------------------------------- files that are brought in

/** The check list of an import, inside a window. */
function Checking({ id, onClose, onBack, onChanged }: { id: number; onClose: () => void; onBack: () => void; onChanged: () => void }) {
  return <Frame title="Check, then save" name="import" width={1240} onClose={onClose} foot={<><Btn onClick={onBack}>Another file</Btn><Btn main onClick={onClose}>Close</Btn></>}><div className="tw-old"><TdsImport of={id} onLeave={onBack} onSaved={onChanged} /></div></Frame>;
}

/** Old return files say themselves whose they are: TAN, form, year and quarter. */
export function ReturnsIn(p: WinProps & { title: string; said: string; after?: React.ReactNode }) {
  const [heads, setHeads] = useState<ImportHead[]>([]), [open, setOpen] = useState<number | null>(null), [password, setPassword] = useState(""), { busy, error, run } = useTry();
  const more = useQuery({ queryKey: ["tds-brought", heads.map((h) => h.id)], queryFn: () => Promise.all(heads.map((h) => intake.one(h.id))), enabled: heads.length > 1 && !open, refetchInterval: (x) => (x.state.data?.some(running) ? 1200 : false), staleTime: 0 }).data;
  const bring = (list: FileList | null) => { const files = [...(list ?? [])]; if (files.length) run(async () => { const got = (await intake.bringMany(files, password)).imports; setHeads(got); if (got.length === 1) setOpen(got[0].id); }); };
  if (open) return <Checking id={open} onClose={p.onClose} onBack={() => setOpen(null)} onChanged={() => p.onChanged()} />;
  return (
    <Frame title={p.title} name="importReturn" width={620} onClose={p.onClose} foot={<>{p.after}<Btn onClick={p.onClose}>Close</Btn></>}>
      <p>{p.said}</p>
      <div className="tw-rowf"><label htmlFor="tw-files">File</label><input id="tw-files" type="file" multiple accept={RETURNS} disabled={busy} onChange={(e) => bring(e.target.files)} /><label htmlFor="tw-pass">Password, if TRACES set one</label><input id="tw-pass" type="password" className="tw-fld" autoComplete="off" value={password} onChange={(e) => setPassword(e.target.value)} /></div>
      {busy && <p role="status">Reading…</p>}<Wrong text={error} />
      {heads.length > 1 && <table className="tw-tb" style={{ width: "100%" }}><thead><tr><th>File</th><th>Return</th><th>State</th><th /></tr></thead><tbody>{(more ?? heads).map((h) => <tr key={h.id}><td>{h.name}</td><td>{h.period ? `Form ${h.period.form}, Q${h.period.quarter} ${h.period.fy}` : ""}</td><td><StateOf i={h} /></td><td><Btn onClick={() => setOpen(h.id)}>Open</Btn></td></tr>)}</tbody></table>}
    </Frame>
  );
}

/** Excel out and in; also the format wizard, which is the same way in for a sheet of one's own. */
export function ExcelWindow(p: WinProps) {
  const { page, win, onClose, onOpen } = p, wizard = win.kind === "wizard", [side, setSide] = useState<"in" | "out">(wizard ? "in" : win.side ?? "out"), [format, setFormat] = useState(true), [data, setData] = useState(false), [year, setYear] = useState(false);
  const [file, setFile] = useState<File | null>(null), [over, setOver] = useState(false), [sure, setSure] = useState(false), [open, setOpen] = useState<number | null>(null), { busy, error, run } = useTry(), can = page.can.PREPARE && !page.locked;
  const there = useQuery({ queryKey: ["tds-return", page.ret], queryFn: () => tds.header(page.ret), staleTime: 0 }).data?.totals;
  const brought = useQuery({ queryKey: ["tds-imports", page.ret], queryFn: () => intake.ofReturn(page.ret), staleTime: 0 }).data;
  const bring = () => run(async () => {
    const got = (await intake.bring(page.ret, [file!])).imports[0];
    if (over && !wizard) { let x = await intake.one(got.id); for (let n = 0; running(x) && n < 120; n++) { await new Promise((r) => setTimeout(r, 700)); x = await intake.one(got.id); } if (x.status === "parsed") await intake.step(got.id, "review", { mode: "REPLACE" }); }
    setSure(false); setOpen(got.id);
  });
  const go = () => {
    if (side === "out") return run(async () => { await intake.workbook(page.ret, format ? (data ? "mine" : "blank") : "only", !format && year); p.onSay("The Excel file is saved on your computer."); });
    if (!file) return p.onSay("Choose the file first.");
    if (over && !wizard && there && there.challans + there.rows > 0) return setSure(true);
    void bring();
  };
  if (open) return <Checking id={open} onClose={onClose} onBack={() => setOpen(null)} onChanged={() => p.onChanged()} />;
  const earlier = side === "in" ? brought?.imports ?? [] : [];
  const radio = (name: string, on: boolean, set: () => void, words: string, sub = false) => <label className={`tw-op${sub ? " tw-sub" : ""}`}><input type="radio" name={name} checked={on} onChange={set} />{words}</label>;
  return <>
    <Frame title={wizard ? "Format Wizard" : "Excel Import/Export"} name="excel" width={600} onClose={onClose} foot={<><Btn main disabled={busy || (side === "in" && !can)} onClick={go}>{busy ? "Working…" : "Continue"}</Btn><Btn onClick={onClose}>Cancel</Btn></>}>
      {wizard ? <p>For a sheet with your own headings. CA Mitra shows the columns it finds, you say what each one is, and it keeps that for the next file with the same headings.</p>
        : <div className="tw-line">{radio("side", side === "out", () => setSide("out"), "Export To Excel")}{radio("side", side === "in", () => setSide("in"), "Import from Excel")}</div>}
      {side === "out" ? <fieldset><legend>Export</legend>{radio("what", format, () => setFormat(true), "Export format for importing")}<label className="tw-op tw-sub"><input type="checkbox" checked={data} disabled={!format} onChange={(e) => setData(e.target.checked)} />with existing data</label>
        {radio("what", !format, () => setFormat(false), "Export data only")}<div className="tw-line tw-sub2">{radio("span", !year, () => setYear(false), "Current Quarter")}{radio("span", year, () => { setYear(true); setFormat(false); }, "Current Year")}</div></fieldset>
        : <><div className="tw-rowf"><label htmlFor="tw-xl">File</label><input id="tw-xl" type="file" accept={FILES} disabled={!can} onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></div>
          {!wizard && <fieldset disabled={!can}><legend>Import Options</legend>{radio("mode", over, () => setOver(true), "Overwrite All")}{radio("mode", !over, () => setOver(false), "Append to existing data")}</fieldset>}
          <p className="tw-small">{can ? "The next window shows every row and what it would do. Nothing is saved before you say so there." : page.locked ? "This return is filed. Open a revised return to change it." : "Your role may not change this return."}</p></>}
      {earlier.length > 0 && <div className="tw-scroll" style={{ maxHeight: 130 }}><table className="tw-tb" style={{ width: "100%" }}><thead><tr><th>Brought in before</th><th>State</th><th /></tr></thead><tbody>{earlier.map((i) => <tr key={i.id}><td>{i.name}</td><td><StateOf i={i} /></td><td><button type="button" className="tw-more" onClick={() => setOpen(i.id)}>Open</button></td></tr>)}</tbody></table></div>}
      <p><button type="button" className="tw-more" onClick={() => onOpen({ kind: "excelHelp" })}>How to import data from Excel?</button></p><Wrong text={error} />
    </Frame>
    {sure && there && <Ask title="Overwrite All" yes="Yes" busy={busy} error={error} onYes={bring} onClose={() => setSure(false)}><p>{there.challans} {there.challans === 1 ? "challan" : "challans"} and {there.rows} {there.rows === 1 ? "deduction" : "deductions"} of this quarter are deleted when the file is saved, as far as they are not in it.</p><p>Go on?</p></Ask>}
  </>;
}

/** The list of payments of e-Pay Tax, or the receipts themselves. */
export function ChallansIn(p: WinProps) {
  const range = useQuery({ queryKey: ["tds-imports", p.page.ret], queryFn: () => intake.ofReturn(p.page.ret), staleTime: 0 }).data?.range, [from, setFrom] = useState(""), [to, setTo] = useState(""), [file, setFile] = useState<File | null>(null), [open, setOpen] = useState<number | null>(null), { busy, error, run } = useTry();
  const a = from || range?.[0] || "", b = to || range?.[1] || "", can = p.page.can.PREPARE && !p.page.locked;
  const ok = () => { if (!file) return p.onSay("Choose the file of e-Pay Tax first."); run(async () => {
    const got = (await intake.bring(p.page.ret, [file], "TDS_PAID")).imports[0];
    let x = await intake.one(got.id);
    for (let n = 0; running(x) && n < 120; n++) { await new Promise((r) => setTimeout(r, 700)); x = await intake.one(got.id); }
    if (x.status === "parsed" && x.range && a && b && (x.range[0] !== a || x.range[1] !== b)) await intake.step(got.id, "range", { from: a, to: b });
    setOpen(got.id);
  }); };
  if (open) return <Checking id={open} onClose={p.onClose} onBack={() => setOpen(null)} onChanged={() => p.onChanged()} />;
  return (
    <Frame title="Download Challans" name="dlChallan" width={560} onClose={p.onClose} foot={<><Btn main disabled={busy || !can} onClick={ok}>{busy ? "Reading…" : "Ok"}</Btn><Btn onClick={p.onClose}>Cancel</Btn></>}>
      <p>1. Sign in at e-Pay Tax, open Payment History and save the list of payments or the challan receipts on your computer.</p><p>2. Choose that file here. New challans are added, those that are there already are skipped, and those of other years are listed with the reason.</p>
      <div className="tw-rowf"><label htmlFor="tw-from">Payment date, From</label><input id="tw-from" className="tw-fld" type="date" value={a} onChange={(e) => setFrom(e.target.value)} /><label htmlFor="tw-to">To</label><input id="tw-to" className="tw-fld" type="date" value={b} onChange={(e) => setTo(e.target.value)} /><label htmlFor="tw-paid">File</label><input id="tw-paid" type="file" accept=".xlsx,.xls,.csv,.txt,.pdf,.zip" disabled={!can} onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></div>
      {!can && <p className="tw-small">{p.page.locked ? "This return is filed. Open a revised return to change it." : "Your role may not change this return."}</p>}<Wrong text={error} />
    </Frame>
  );
}

/** Rows copied in Excel: looked at first, saved with a second click. */
export function PasteWindow({ win, page, place, col, onClose, onChanged, onSay }: WinProps) {
  const [text, setText] = useState(win.text ?? ""), [seen, setSeen] = useState<Pasted | null>(null), { busy, error, run } = useTry(), qc = useQueryClient();
  // One row of Excel is one record. A single column that was copied in the workspace comes with tabs as well.
  const rows = useMemo(() => text.replace(/\r/g, "").replace(/\n+$/, "").split("\n").filter((x) => x.trim()).map((x) => x.split("\t")), [text]);
  const at = page.columns.slice(col).map((c) => c.id), grid = place.screen !== "deductor";
  const ask = (save: boolean) => run(async () => {
    const got = await work.paste(place, { rows, at, challan: page.challan, save });
    setSeen(got);
    if (save) { await qc.invalidateQueries({ queryKey: ["tds-work"] }); onChanged(); onSay(`${got.good} ${got.good === 1 ? "record is" : "records are"} in.`); if (!got.wrong) onClose(); }
  });
  useEffect(() => { if (grid && rows.length && win.text) void ask(false); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const over = Math.min(rows.length, Math.max(0, page.columns.length - col));
  return (
    <Frame title="Paste from Excel" name="paste" width={seen ? 1100 : 640} onClose={onClose} foot={seen ? <><Btn onClick={() => setSeen(null)}>Back</Btn><Btn main disabled={busy || !seen.good || page.locked} onClick={() => ask(true)}>{busy ? "Working…" : `Save ${seen.good}`}</Btn><Btn onClick={onClose}>Cancel</Btn></> : <><Btn main disabled={busy || !rows.length || !grid || page.locked} onClick={() => ask(false)}>Continue</Btn><Btn onClick={onClose}>Cancel</Btn></>}>
      {!grid ? <p>Rows of Excel go into the screens Deductee, Challan, Deduction and Salary. Open one of them first.</p> : seen ? <>
        <p>{seen.good} can be saved{seen.wrong > 0 && <>, <b className="tw-red">{seen.wrong} with an error {seen.wrong === 1 ? "stays" : "stay"} out</b></>}. They go in from column {col + 1}{over > 0 ? ` and write over ${over} ${over === 1 ? "column that is" : "columns that are"} there` : ""}.</p>
        <div className="tw-scroll" style={{ maxHeight: 380 }}><table className="tw-tb"><thead><tr><th>No.</th>{seen.columns.map((c, i) => <th key={i}>{c}</th>)}<th>Result</th></tr></thead><tbody>{seen.rows.slice(0, 300).map((r, i) => <tr key={i} className={r.error ? "tw-err" : ""}><td>{col + i + 1}</td>{seen.columns.map((_, j) => <td key={j}>{r.cells[j]}</td>)}<td>{r.error || (r.unfinished ? "Good, but not complete yet" : "Good")}</td></tr>)}</tbody></table></div></>
        : <><p>Copy the rows in Excel and paste them here with Ctrl+V. One row is one record; the fields stand in the order of the screen, or under the names of the fields in the first line.</p>
          <textarea className="tw-area" data-first aria-label="Rows of Excel" rows={10} spellCheck={false} value={text} onChange={(e) => setText(e.target.value)} /></>}
      <Wrong text={error} />
    </Frame>
  );
}

// ---------------------------------------------------------------- salary in and out

/** From the income tax computations of employees who are clients of the firm as well. */
export function SalaryIn({ page, place, onClose, onChanged, onOpen }: WinProps) {
  const at = { ...place, screen: "salary" as const }, q = useQuery({ queryKey: ["tds-work-salary", place.file, place.form, place.quarter], queryFn: () => work.page(at), enabled: page.salary, staleTime: 0, retry: false });
  const [who, setWho] = useState<number | null>(null), s = useQuery({ queryKey: ["tds-salary", page.ret, who], queryFn: () => tds.salary(page.ret, who!), enabled: !!who, staleTime: 0 });
  const people = (q.data?.columns ?? []).filter((c) => /^\d+$/.test(c.id));
  return <>
    <Frame title="Import salary details" name="importSalary" width={620} onClose={onClose} foot={<><Btn disabled={!page.salary} onClick={() => onOpen({ kind: "excel", side: "in" })}>From Excel</Btn><Btn main onClick={onClose}>Close</Btn></>}>
      {!page.salary ? <p>The salary of the year is entered in Form {page.forms[0].number}, Quarter 4. Open that quarter first.</p> : <>
        <p>From the income tax computation of an employee who is a client of the firm too. The figures are compared first, and the consent of the employee is noted.</p>
        <div className="tw-list" style={{ height: 230 }}>{people.map((c) => <button key={c.id} type="button" onClick={() => setWho(Number(c.id))}>{c.cells.name}<small>Compare and fill</small></button>)}{q.data && !people.length && <p className="tw-none">No employee stands in the Salary screen yet. Pick the names there first, or bring them in from Excel.</p>}</div></>}
      <Wrong text={q.error || s.error ? errorText(q.error ?? s.error) : ""} />
    </Frame>
    {who && s.data && (s.data.own ? <OwnReturn ret={page.ret} who={who} s={s.data} can={page.can.PREPARE && !page.locked} onClose={() => setWho(null)} onDone={async () => { await s.refetch(); onChanged(); }} />
      : <Frame title="Import salary details" onClose={() => setWho(null)} foot={<Btn main onClick={() => setWho(null)}>Close</Btn>}><p>{s.data.name} is not a client of the firm, or the PAN there is another one. So there is no computation to take the figures from.</p></Frame>)}
  </>;
}

export function SalaryOut({ page, onClose }: WinProps) {
  const { busy, error, run } = useTry(), [said, setSaid] = useState("");
  return (
    <Frame title="Export salary details" name="exportSalary" onClose={onClose} foot={<><Btn main disabled={busy || !page.salary} onClick={() => run(async () => { await intake.workbook(page.ret, "mine"); setSaid("The file is saved on your computer."); })}>{busy ? "Working…" : "Export"}</Btn><Btn onClick={onClose}>Close</Btn></>}>
      <p>{page.salary ? "An Excel file with the salary of every employee: one sheet with the totals, and one for each window behind them. It can be changed and brought in again." : `The salary of the year is entered in Form ${page.forms[0].number}, Quarter 4. Open that quarter first.`}</p><Said text={said} /><Wrong text={error} />
    </Frame>
  );
}
