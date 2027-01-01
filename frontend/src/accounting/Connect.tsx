// GST and TDS from the books: the month, the entries that close it, and what was sent to the other modules.
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import type { PageProps } from "./Books";
import type { Answer, Cell, Here } from "./api";
import { perform } from "./run";
import { Busy, CellView, Empty, Ic, pop, why } from "./ui";

interface Sent { text: string; state: string; to: string }
interface Month { m: string; month: string; months: [string, string][]; can: boolean; sent: Sent[] }
interface Gst extends Month {
  on: boolean; set: boolean; draft: string; g1: { v: string[]; k: string }[]; rows: string[][]; total: string; entry: { no: string; go: string } | null; after: [string, string, string][]; pay: boolean;
  gaps: { rows: string[][]; off: number } | null;
}
interface Tds extends Month { chip: [string, string] | null; rows: { go: string; v: Cell[] }[]; sum: [string, string]; note: [string, string]; pay: boolean; tan: boolean }

function useMonth<T extends Month>(here: Here, page: "gst" | "tds", m: string) {
  const q = useQuery({ queryKey: ["ac", here.client, page, m], queryFn: () => here.api.get<T>(page, { m }), placeholderData: (o) => o });
  const run = (name: string) => perform(here, (v, ok, token) => here.api.post<Answer>(page, { do: name, m: q.data?.m, v, ok, token }));
  const list = (d: T) => <button type="button" className="btn" aria-haspopup="menu" onClick={(e) => pop(e.currentTarget, d.months.map(([k, t]) => ({ text: t, on: k === d.m, do: () => here.go(`${page}?m=${k}`) })))}>{d.month} <Ic n="down" /></button>;
  return { q, run, list };
}
const Go = ({ here, to, children, cls = "" }: { here: Here; to: string; children: React.ReactNode; cls?: string }) => <tr className={`go ${cls}`} tabIndex={0} onClick={() => here.go(to)} onKeyDown={(e) => e.key === "Enter" && here.go(to)}>{children}</tr>;
const SentTo = ({ rows, t, p }: { rows: Sent[]; t: string; p: string }) => <section className="card s12"><header><h2>{t}</h2><span className="grey">{p}</span></header><div className="in0">{rows.map((x) => <div className="todo" key={x.to}><span>{x.text}</span><em className="chip n">{x.state}</em><Link to={x.to}>Open</Link></div>)}</div></section>;

export function Gst({ here, query }: PageProps) {
  const { q, run, list } = useMonth<Gst>(here, "gst", query.m ?? ""), d = q.data;
  if (q.error) return <Empty t="GST from the books cannot be shown" p={why(q.error)} />;
  if (!d) return <Busy on />;
  return (
    <>
      <Busy on={q.isFetching} />
      <div className="ph"><h1>GST from the books</h1>{list(d)}{d.draft ? <span className="chip a">{d.draft}</span> : d.set ? <span className="chip g">Set off in the books</span> : <span className="chip a">Not set off</span>}<div className="grow" />
        <button type="button" className="btn" onClick={() => here.go(`reports/g3b?per=Custom&from=${d.m}-01&to=${end(d.m)}`)}>GSTR-3B Summary</button>{d.can && <button type="button" className="btn main" onClick={() => run("send")}>Send to the GST module</button>}</div>
      <div className="pad">{!d.on && <div className="warn">This client has no GSTIN. Add it in Settings, GST Settings.</div>}<div className="cards">
        <section className="card s12"><header><h2>Books to GSTR-1</h2><span className="grey">A click opens the report</span></header><div className="ofl"><table className="t tight"><thead><tr><th>Table</th>{["Documents", "Taxable Value", "IGST", "CGST", "SGST", "Cess"].map((t) => <th key={t} className="r">{t}</th>)}</tr></thead>
          <tbody>{d.g1.map((r) => <Go key={r.k} here={here} to={`reports/${r.k === "12" ? "hsn" : "g1"}?per=Custom&from=${d.m}-01&to=${end(d.m)}`}>{r.v.map((c, n) => <td key={n} className={n ? "r" : ""}>{c}</td>)}</Go>)}</tbody></table></div></section>
        <section className="card s8"><header><h2>GST set-off, back to the books</h2></header><div className="ofl"><table className="t tight"><thead><tr><th></th><th className="r">IGST</th><th className="r">CGST</th><th className="r">SGST</th></tr></thead>
          <tbody>{d.rows.map(([cls, t, ...v]) => <tr key={t} className={cls === "i1" ? "" : cls}><td style={cls === "i1" ? { paddingLeft: 32 } : undefined}>{t}</td>{v.map((x, n) => <td key={n} className="r">{x}</td>)}</tr>)}</tbody></table></div>
          <div className="in0">IGST credit is used first, and in full, then CGST and SGST credit. CGST credit never pays SGST.
            <p style={{ margin: "14px 0 0", display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap" }}><b>Challan {d.total}</b>{d.entry ? <button type="button" className="btn" onClick={() => here.go(d.entry!.go)}>Entry {d.entry.no} is made</button> : d.can && <button type="button" className="btn main" onClick={() => run("setoff")}>Make the set-off entry</button>}
              {d.pay && d.can && <button type="button" className="btn main" onClick={() => run("challan")}>Book the challan</button>}</p></div></section>
        <section className="card s4"><header><h2>After filing</h2></header><div className="in0">
          {d.after.map(([t, s, to]) => <div className="todo" key={t}>{to ? <span><a role="link" tabIndex={0} onClick={() => here.go(to)} onKeyDown={(e) => e.key === "Enter" && here.go(to)}>{t}</a></span> : <span>{t}</span>}<em style={{ flex: "none", fontStyle: "normal" }} className={s === "Done" ? "chip g" : s === "Open" ? "chip a" : "grey"}>{s}</em></div>)}
          <p style={{ margin: "14px 0 0" }}><a role="link" tabIndex={0} onClick={() => here.go(`reports/g2b?per=Custom&from=${d.m}-01&to=${end(d.m)}`)}>Books against GSTR-2B</a><br /><a role="link" tabIndex={0} onClick={() => here.go("reports/gstrec")}>GST ledgers against the returns</a></p></div></section>
        {d.sent.length > 0 && <SentTo rows={d.sent} t="In the GST module" p="A person looks these over and takes them in" />}
        {d.gaps && <section className="card s12"><header><h2>GSTR-3B of the GST module against the books</h2><span className={`chip ${d.gaps.off ? "r" : "g"}`}>{d.gaps.off ? `${d.gaps.off} ${d.gaps.off === 1 ? "line differs" : "lines differ"}` : "No difference"}</span></header>
          <div className="ofl"><table className="t tight"><thead><tr><th>Line</th><th></th><th className="r">Books</th><th className="r">GSTR-3B</th><th className="r">Difference</th></tr></thead><tbody>{d.gaps.rows.map((r, n) => <tr key={n}>{r.map((c, i) => <td key={i} className={i > 1 ? (i === 4 ? "r red" : "r") : ""}>{c}</td>)}</tr>)}</tbody></table></div></section>}
      </div></div>
    </>
  );
}

export function Tds({ here, query }: PageProps) {
  const { q, run, list } = useMonth<Tds>(here, "tds", query.m ?? ""), d = q.data;
  if (q.error) return <Empty t="TDS from the books cannot be shown" p={why(q.error)} />;
  if (!d) return <Busy on />;
  const heads = ["Date", "Document", "Deductee", "PAN", "Section", "Amount", "Rate", "TDS", "Challan"], right = (n: number) => (n > 4 && n < 8 ? "r" : "");
  return (
    <>
      <Busy on={q.isFetching} />
      <div className="ph"><h1>TDS from the books</h1>{list(d)}{d.chip && <span className={`chip ${d.chip[0]}`}>{d.chip[1]}</span>}<div className="grow" />
        <button type="button" className="btn" onClick={() => here.go(`reports/tdss?per=Custom&from=${d.m}-01&to=${end(d.m)}`)}>TDS Summary</button>{d.can && <button type="button" className="btn main" onClick={() => run("send")}>Send to the TDS module</button>}</div>
      <div style={{ padding: "14px 0" }}>
        {!d.tan && <div className="warn" style={{ margin: "0 20px 14px" }}>This client has no TAN. Add it in Settings, Profile.</div>}
        {d.rows.length ? <div className="ofl"><table className="t"><thead><tr>{heads.map((h, n) => <th key={h} className={right(n)}>{h}</th>)}</tr></thead><tbody>
          {d.rows.map((r, i) => <Go key={i} here={here} to={r.go}>{r.v.map((c, n) => <td key={n} className={right(n)}><CellView c={c} /></td>)}</Go>)}
          <tr className="sum"><td colSpan={5}>Total</td><td className="r">{d.sum[0]}</td><td></td><td className="r">{d.sum[1]}</td><td></td></tr></tbody></table></div> : <Empty t="No TDS in this month" />}
        <div className="pad"><p className="note">{d.note[0]}: <b>{d.note[1]}</b>. The challan entry is made here, the person pays at the bank or on the portal.</p>
          {d.pay && d.can && <button type="button" className="btn main" onClick={() => run("challan")}>Book the challan</button>}
          {d.sent.length > 0 && <div className="cards" style={{ marginTop: 18 }}><SentTo rows={d.sent} t="In the TDS module" p="The returns that hold these rows" /></div>}</div>
      </div>
    </>
  );
}

const end = (m: string) => { const [y, n] = m.split("-").map(Number); return `${m}-${new Date(y, n, 0).getDate()}`; };
