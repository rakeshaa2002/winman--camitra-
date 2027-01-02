// Final Accounts: the statements in the format of the client, the notes, the mapping of the ledgers, and what goes out of them.
import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import type { PageProps } from "./Books";
import type { Answer, Block } from "./api";
import { Blocks } from "./Blocks";
import { Body, type ReportData } from "./Reports";
import { perform } from "./run";
import { Busy, Empty, Ic, pop, why } from "./ui";

interface NoteTable { k: string; title: string; cols: [string, boolean][]; rows: string[][]; edit: boolean }
interface Note { k: string; n: string; title: string; text: string; check: boolean; lines: { v: string[]; go: string }[] | null; total: string[] | null; tables: NoteTable[] }
interface Mapped { key: string; v: string[]; line: string; itr: string; pl: boolean; stuck: boolean; go: string }
interface FinalData {
  tab: string; tabs: [string, string][]; year: string; years: [string, string][]; format: string; formats: string[]; client: string; title: string; sub: string; can: boolean; export: boolean; open: number; typed: boolean; draft: string[];
  rep?: ReportData; notes?: Note[]; heads?: string[]; rows?: Mapped[]; lines?: [string, string, string][]; itr?: [string, string, string][]; blocks?: Block[];
}

export default function Final({ here, query }: PageProps) {
  const at = { y: query.y ?? "", tab: query.tab ?? "", note: query.note ?? "" };
  const q = useQuery({ queryKey: ["ac", here.client, "final", at], queryFn: () => here.api.get<FinalData>("final", at), placeholderData: (o) => o }), d = q.data;
  const seen = useRef<HTMLElement>(null), ready = !!d?.notes && !q.isPlaceholderData;
  useEffect(() => { if (ready && at.note) seen.current?.scrollIntoView({ block: "center" }); }, [ready, at.note]);
  if (q.error) return <Empty t="The final accounts cannot be shown" p={why(q.error)} />;
  if (!d) return <Busy on />;
  const run = (name: string, key = "", first: Record<string, unknown> | null = null) => perform(here, (v, ok, token) => here.api.post<Answer>("final", { do: name, key, y: d.year, v, ok, token }), {}, first);
  const go = (x: Record<string, string>) => here.go(`final?${new URLSearchParams({ y: d.year, tab: d.tab, ...x })}`);
  const more = [...(d.typed ? [{ text: "Figures of last year", do: () => void run("prev") }] : []), ...(d.can ? [{ text: "Who signs, and the UDIN", do: () => void run("sign") }] : []), { text: "Year End", do: () => here.go(`yearend?y=${d.year}`) }];
  return (
    <>
      <Busy on={q.isFetching} />
      <div className="ph"><h1>Final Accounts</h1>
        <button type="button" className="btn" aria-haspopup="menu" onClick={(e) => pop(e.currentTarget, d.years.map(([k, t]) => ({ text: t, on: k === d.year, do: () => go({ y: k }) })))}>{d.year} <Ic n="down" /></button>
        <button type="button" className="btn" aria-haspopup="menu" aria-label={`Format: ${d.format}`} disabled={!d.can} onClick={(e) => pop(e.currentTarget, d.formats.map((t) => ({ text: t, on: t === d.format, do: () => void run("format", t) })))}>{d.format} <Ic n="down" /></button>
        {d.draft.length > 0 && <span className="chip a" title={d.draft.join(". ")}>Draft</span>}<div className="grow" />
        <button type="button" className="btn" aria-haspopup="menu" onClick={(e) => pop(e.currentTarget, more)}>More <Ic n="down" /></button>
        {d.export && <><button type="button" className="btn" onClick={() => void run("file", "PDF")}>PDF</button><button type="button" className="btn" onClick={() => void run("file", "XLSX")}>Excel</button></>}
        {d.can && <button type="button" className="btn main" onClick={() => void run("itr")}>Send to the ITR</button>}</div>
      <div className="tabs" role="tablist">{d.tabs.map(([k, t]) => <button key={k} type="button" role="tab" aria-selected={k === d.tab} className={k === d.tab ? "on" : ""} onClick={() => go({ tab: k })}>{t}{k === "map" && d.open > 0 ? ` (${d.open})` : ""}</button>)}</div>
      <div className="rep final">
        <div className="rh" style={{ marginTop: 18 }}><h2>{d.client}</h2><b>{d.title}</b><br /><span className="grey">{d.sub}</span></div>
        {d.rep && <Body d={d.rep} bare />}
        {d.notes && <div className="notes">{d.notes.map((n) => (
          <section key={n.k} ref={n.k === at.note ? seen : undefined} className={n.k === at.note ? "on" : ""} aria-label={n.title}>
            <h3>{n.n ? `Note ${n.n}: ` : ""}{n.title}</h3>
            {n.lines && <table className="t tight"><thead><tr><th>Particulars</th>{d.heads!.map((h) => <th key={h} className="r">{h}</th>)}</tr></thead><tbody>
              {n.lines.map((r, i) => <tr key={i} className={r.go ? "go" : ""} tabIndex={r.go ? 0 : undefined} onClick={r.go ? () => here.go(r.go) : undefined} onKeyDown={r.go ? (e) => e.key === "Enter" && here.go(r.go) : undefined}>{r.v.map((c, m) => <td key={m} className={m ? "r" : ""}>{c}</td>)}</tr>)}
              <tr className="sum"><td>Total</td>{n.total!.map((c, i) => <td key={i} className="r">{c}</td>)}</tr></tbody></table>}
            {n.tables.map((t) => <div key={t.title} className="nt"><b>{t.title}</b>{t.rows.length > 0 && <div className="ofl"><table className="t tight"><thead><tr>{t.cols.map(([c, r]) => <th key={c} className={r ? "r" : ""}>{c}</th>)}</tr></thead><tbody>{t.rows.map((r, i) => <tr key={i}>{r.map((c, m) => <td key={m} className={t.cols[m]?.[1] ? "r" : ""}>{c}</td>)}</tr>)}</tbody></table></div>}
              {t.edit && d.can && <button type="button" className="btn link" onClick={() => void run("table", t.k)}>{t.rows.length ? "Edit this table" : "Fill in this table"}</button>}</div>)}
            {n.text && <p className="ntext">{n.text}</p>}
            {n.check && <p className="note">This is ready text. Read it and change what does not fit this client.</p>}
            {d.can && <button type="button" className="btn link" onClick={() => void run("text", n.k)}>{n.text ? "Edit the text of this note" : "Write a text for this note"}</button>}
          </section>))}</div>}
        {d.blocks && <div className="audit">
          <p className="note" style={{ padding: "0 20px 6px" }}>Working papers out of the books. They show what to look at; a CA decides what goes into the tax audit report.{d.can && <> <button type="button" className="btn link" onClick={() => void run("blocks")}>Values of the blocks at the beginning of the year</button></>}</p>
          <Blocks blocks={d.blocks} /></div>}
        {d.rows && <>
          <p className="note" style={{ padding: "0 20px 12px" }}>Each ledger is mapped once. The line decides where it stands in the statements and in the ITR. &quot;Not mapped&quot; must be empty before the accounts are final.</p>
          {d.rows.length ? <div className="ofl"><table className="t tight"><thead><tr><th>Ledger</th><th>Account Type</th><th>Statement line</th><th>Line of the ITR (Part A-BS, Part A-P&amp;L)</th><th className="r">Closing Balance</th></tr></thead><tbody>
            {d.rows.map((r) => { const fits = (x: [string, string, string]) => (r.pl ? "IE" : "LA").includes(x[1]); return (
              <tr key={r.key}><td><a role="link" tabIndex={0} onClick={() => here.go(r.go)} onKeyDown={(e) => e.key === "Enter" && here.go(r.go)}>{r.v[0]}</a></td><td>{r.v[1]}</td>
                <td>{r.stuck ? <span className="chip r">Not mapped: book it first</span> : <select className={`in ${r.line ? "" : "bad"}`} aria-label={`Statement line of ${r.v[0]}`} disabled={!d.can} value={r.line} onChange={(e) => void run("map", r.key, { line: e.target.value })}>{!r.line && <option value="">Not mapped</option>}{d.lines!.filter(fits).map(([k, , t]) => <option key={k} value={k}>{t}</option>)}</select>}</td>
                <td>{r.stuck ? "" : <select className={`in ${r.itr ? "" : "bad"}`} aria-label={`Line of the ITR of ${r.v[0]}`} disabled={!d.can} value={r.itr} onChange={(e) => void run("map", r.key, { itr: e.target.value })}>{!r.itr && <option value="">Not mapped</option>}{d.itr!.filter(fits).map(([k, , t]) => <option key={k} value={k}>{t}</option>)}</select>}</td>
                <td className="r">{r.v[2]}</td></tr>); })}</tbody></table></div> : <Empty t="No ledger has a balance" />}</>}
      </div>
    </>
  );
}
