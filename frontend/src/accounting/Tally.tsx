// Import from Tally, in four steps: files, ledgers, check, import. The server reads the files, tries everything once without keeping it, and puts the two trial balances side by side.
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { http } from "../api";
import type { Answer, Block, Here } from "./api";
import { DropFile, History, LedgerMaps, Lines, Row, Steps, Warn, type Batch, type LedgerMap } from "./Import";
import { perform } from "./run";
import { Busy, closeWin, openWin, toast, why, type Opt } from "./ui";

interface Shown { files: [string, string][]; last: Batch[] }
interface Mapped { maps: LedgerMap[]; mapOpts: Opt[]; parties: [number, number]; items: number; notes: [string, string][] }
type Sum = [string, number, number, number, number, number];
interface Pair { t: string; o: string; a: [string, string]; b: [string, string]; gap: string }
interface Looked { sums: Sum[]; rows: { part: string; state: string; text: string; amt: string; why: string }[]; more: number; notes: [string, string][]; compare: Pair[]; on: string; foot?: string[]; equal?: boolean; ready?: number }
const many = (n: number, one: string) => `${n.toLocaleString("en-IN")} ${one}${n === 1 ? "" : "s"}`;
const STEPS = ["Files", "Ledgers and groups", "Check", "Import"];

const Sums = ({ rows }: { rows: Sum[] }) => <div className="ofl"><table className="t tight"><thead><tr><th />{["In the files", "Ready", "To check", "There already", "Not taken"].map((h) => <th key={h} className="r">{h}</th>)}</tr></thead>
  <tbody>{rows.map((r) => <tr key={r[0]}><td>{r[0]}</td>{r.slice(1).map((n, i) => <td key={i} className={`r ${i === 4 && n ? "red" : ""}`}>{n || ""}</td>)}</tr>)}</tbody></table></div>;

/** The trial balance of Tally beside that of these books. What differs stands first. */
function Both({ d }: { d: Looked }) {
  const [only, setOnly] = useState(false), rows = only ? d.compare.filter((r) => r.gap) : d.compare, gaps = d.compare.filter((r) => r.gap).length;
  return <><div style={{ display: "flex", gap: 14, alignItems: "center", margin: "18px 0 8px" }}><h3 style={{ margin: 0 }}>Trial balance as on {d.on}</h3><span className={`chip ${gaps ? "r" : "g"}`}>{gaps ? `${gaps} ${gaps === 1 ? "line differs" : "lines differ"}` : "Equal, ledger by ledger"}</span>
    {gaps > 0 && <label className="tick"><input type="checkbox" checked={only} onChange={(e) => setOnly(e.target.checked)} />Only what differs</label>}</div>
    <div className="ofl" style={{ maxHeight: 380, overflow: "auto" }}><table className="t tight"><thead><tr><th>Ledger in Tally</th><th className="r">Debit</th><th className="r">Credit</th><th>Account here</th><th className="r">Debit</th><th className="r">Credit</th><th className="r">Difference</th></tr></thead>
      <tbody>{rows.map((r, i) => <tr key={i}><td>{r.t}</td><td className="r">{r.a[0]}</td><td className="r">{r.a[1]}</td><td>{r.o}</td><td className="r">{r.b[0]}</td><td className="r">{r.b[1]}</td><td className="r red">{r.gap}</td></tr>)}</tbody>
      {d.foot && !only && <tfoot><tr><td><b>Total</b></td>{[d.foot[0], d.foot[1]].map((x, i) => <td key={i} className="r"><b>{x}</b></td>)}<td />{[d.foot[2], d.foot[3]].map((x, i) => <td key={i} className="r"><b>{x}</b></td>)}<td /></tr></tfoot>}</table></div></>;
}

export function Tally({ b, here, can }: { b: Block; here: Here; can: boolean }) {
  const { api } = here, q = useQuery({ queryKey: ["ac", here.client, "tally"], queryFn: () => api.get<Shown>("tally") });
  const [step, setStep] = useState(0), [busy, setBusy] = useState(false), [password, setPassword] = useState(""), [groups, setGroups] = useState(false);
  const [m, setM] = useState<Mapped | null>(null), [mine, setMine] = useState<Record<string, string>>({}), [p, setP] = useState<Looked | null>(null);
  const files = q.data?.files ?? [];
  const wait = async (f: () => Promise<unknown>) => { setBusy(true); try { await f(); } catch (x) { toast(why(x), true); } finally { setBusy(false); } };
  const add = (list: File[]) => wait(async () => {
    const f = new FormData();
    f.append("do", "add"); list.forEach((x) => f.append("file", x)); if (password) f.append("password", password);
    await http.upload<Shown>(`${api.at}/tally`, f);
    await q.refetch();
  });
  const drop = (n: number) => wait(async () => { await api.post("tally", { do: "drop", n }); await q.refetch(); });
  const ledgers = () => wait(async () => { setM(await api.post<Mapped>("tally", { do: "ledgers" })); setMine({}); setP(null); setStep(1); });
  const maps = m?.maps.map((x) => ({ ...x, v: mine[x.key] ?? x.v })) ?? [], gaps = maps.filter((x) => !x.v).length;
  const look = () => wait(async () => { setP(await api.post<Looked>("tally", { do: "check", maps: Object.fromEntries(maps.map((x) => [x.key, x.v])) })); setStep(2); });
  const take = () => { setBusy(true); void perform(here, async (_, ok, token) => {
    const a = await api.post<Answer & Looked>("tally", { do: "take", ok, token });
    if (!a.ask) { setP(a); setStep(3); void q.refetch(); }
    return a;
  }).finally(() => setBusy(false)); };
  const old = (id: number) => wait(async () => {
    const x = await api.get<Looked>("tally", { batch: id });
    const w: number = openWin("Import from Tally", <><Sums rows={x.sums} /><Both d={x} /></>, { w: 1040, foot: <button type="button" className="btn main" onClick={() => closeWin(w)}>Close</button> });
  });
  const buttons = (...x: React.ReactNode[]) => <div style={{ display: "flex", gap: 9, marginTop: 16 }}>{x}</div>;
  return <div className="pad tally">
    <Busy on={busy || q.isLoading} />
    {q.error && <Warn t="bad">{why(q.error)}</Warn>}
    <Steps of={STEPS} at={step} />
    {step === 0 && <>
      <div className="setduo"><div><h2>What comes over</h2><ul>{b.take.map((x: string) => <li key={x}>{x}</li>)}</ul></div><div><h2>Files to make in Tally</h2><ul>{b.files.map((x: string) => <li key={x}>{x}</li>)}</ul><p className="note">{b.note}</p></div></div>
      <Row l="Files" must><DropFile files={[]} take={add} many accept=".xml,.xls,.xlsx" text="or drop them here. XML or Excel, as many as you have: the masters and the day book of each month." /></Row>
      <Row l="Password of the file"><input className="in" type="password" style={{ maxWidth: 320 }} autoComplete="new-password" aria-label="Password of the file" placeholder="only when an Excel file is protected" value={password} onChange={(e) => setPassword(e.target.value)} /><small>Fill it in before you choose the file. Used once, not stored.</small></Row>
      {files.length > 0 && <div className="ofl"><table className="t tight"><thead><tr><th>File</th><th>What was read</th><th /></tr></thead><tbody>{files.map(([n, what], i) => <tr key={`${n}${i}`}><td style={{ overflowWrap: "anywhere" }}>{n}</td><td>{what}</td><td className="r"><button type="button" className="btn link" aria-label={`Remove ${n}`} disabled={busy} onClick={() => drop(i)}>Remove</button></td></tr>)}</tbody></table></div>}
      {buttons(<button key="n" type="button" className="btn main" disabled={busy || !can || !files.length} onClick={ledgers}>Next</button>, <button key="g" type="button" className="btn" aria-expanded={groups} onClick={() => setGroups(!groups)}>Groups of Tally</button>)}
      {groups && <table className="t tight" style={{ maxWidth: 620, marginTop: 12 }}><thead><tr><th>Tally group</th><th>Account Type here</th></tr></thead><tbody>{b.groups.map((g: string[]) => <tr key={g[0]}><td>{g[0]}</td><td>{g[1]}</td></tr>)}</tbody></table>}
      {(q.data?.last.length ?? 0) > 0 && <><h3 style={{ marginTop: 22 }}>Last imports</h3><History here={here} rows={q.data!.last} show={old} done={() => void q.refetch()} /></>}
    </>}
    {step === 1 && m && <>
      <p style={{ marginTop: 0 }}>{many(m.parties[0], "customer")}, {many(m.parties[1], "vendor")} and {many(m.items, "item")} come over under their own names. Every other ledger goes to an account of these books. An account that is not there yet is made.</p>
      {m.notes.map(([t, x]) => <Warn key={x} t={t}>{x}</Warn>)}
      <LedgerMaps maps={maps} opts={m.mapOpts} take={(k, v) => setMine({ ...mine, [k]: v })} />
      {buttons(<button key="p" type="button" className="btn" onClick={() => setStep(0)}>Previous</button>, <button key="n" type="button" className="btn main" disabled={busy || gaps > 0} onClick={look}>Next</button>)}
    </>}
    {step >= 2 && p && <>
      {step === 3 && <Warn t="ok">The import is done. It stands under Last imports, where it can be undone as long as nothing was built on it.</Warn>}
      <Sums rows={p.sums} />
      {p.notes.map(([t, x]) => <div key={x} style={{ marginTop: 8 }}><Warn t={t}>{x}</Warn></div>)}
      <Both d={p} />
      <h3 style={{ margin: "20px 0 8px" }}>Every record</h3>
      <Lines what="Part" rows={p.rows.map((r) => ({ ...r, n: r.part }))} more={p.more} />
      {step === 2 ? buttons(<button key="p" type="button" className="btn" onClick={() => setStep(1)}>Previous</button>, <button key="i" type="button" className="btn main" disabled={busy || !p.ready} onClick={take}>Import</button>)
        : buttons(<button key="t" type="button" className="btn main" onClick={() => here.go("reports/tb")}>Trial Balance</button>, <button key="c" type="button" className="btn" onClick={() => { setStep(0); setP(null); }}>Close</button>)}
    </>}
  </div>;
}
