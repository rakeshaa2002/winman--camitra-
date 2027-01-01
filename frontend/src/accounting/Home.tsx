// The home page of the books: what is owed, what is to be done, money in and out.
import { useQuery } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { useHere } from "./api";
import { Busy, Empty, Ic, Layer, pop, toast, why } from "./ui";

interface Owed { now: string; late: string; total: string; share: [string, string]; go: [string, string]; new: string }
interface Asked { own: boolean; open: number; send: boolean; want: string[]; rows: { id: number; what: string; line: string; ask: string; said: string; on: string; go: string }[]; reports: { name: string; said: string; go: string }[] }
interface HomeData {
  title: string; btype: string; demo: boolean; on: string; periods: string[];
  blocks: { receivables?: Owed; payables?: Owed; todo?: [number | string, string, string][]; cash?: { period: string; line: [string, string][]; side: [string, string][] }; banks?: { name: string; n: number; bank: string; book: string; go: string }[];
    income?: { period: string; basis: string; bars: [string, string, string][]; sum: [string, string] }; top?: { period: string; rows: [string, string, string, string][] }; projects?: { go: string; v: string[] }[]; watch?: [string, string, string][]; asked?: Asked | null };
}
export type Tip = { x: number; y: number; head: string; rows: [string, string, string][] } | null;
const GREEN = "#22A58C", BLUE = "#3B4CC0", TEAL = "#12899C";
const fm = (v: number) => v.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const short = (v: number) => { const a = Math.abs(v), f = (n: number, d: number, u: string) => `${+(v / n).toFixed(d)} ${u}`; return a >= 1e7 ? f(1e7, 1, "Cr") : a >= 1e5 ? f(1e5, 1, "L") : a >= 1e3 ? f(1e3, 0, "K") : String(Math.round(v)); };
const nice = (v: number) => { const p = 10 ** Math.floor(Math.log10(v || 1)); return [1, 2, 2.5, 5, 10].map((x) => x * p).find((x) => x >= v) ?? v; };

export default function Home({ seen, set }: { seen: Record<string, string>; set: (x: Record<string, string>) => void }) {
  const here = useHere(), { api, client, go } = here, [tip, setTip] = useState<Tip>(null);
  const q = useQuery({ queryKey: ["ac", client, "home", seen], queryFn: () => api.get<HomeData>("home", seen), placeholderData: (old) => old });
  if (q.error) return <Empty t="The home page cannot be shown" p={why(q.error)} />;
  const d = q.data, b = d?.blocks;
  if (!d || !b) return <Busy on />;
  const per = (k: string, now: string) => <button type="button" className="btn link" onClick={(e) => pop(e.currentTarget, d.periods.map((x) => ({ text: x, on: x === now, do: () => set({ ...seen, [k]: x }) })), { right: true })}>{now} <Ic n="down" s={13} /></button>;
  const link = (to: string, t: ReactNode) => <a role="link" tabIndex={0} onClick={() => go(to)} onKeyDown={(e) => { if (e.key === "Enter") go(to); }}>{t}</a>;
  const owed = (t: string, what: string, o: Owed) => (
    <Card c="s4" t={t} right={<button type="button" className="btn link" onClick={() => go(o.new)}>+ New</button>}>
      <span className="grey">Total unpaid {what} {o.total}</span>
      <div className="bar2"><i style={{ width: `${o.share[0]}%`, background: TEAL }} /><i style={{ width: `${o.share[1]}%`, background: "#D9822B" }} /></div>
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr" }}><div><small>Current</small><br /><span className="fig">{link(o.go[0], o.now)}</span></div><div><small className="amber">Overdue</small><br /><span className="fig">{link(o.go[1], o.late)}</span></div></div>
    </Card>
  );
  return (
    <>
      <div className="ph"><h1>{d.title}</h1>{d.btype && <span className="chip">{d.btype}</span>}{d.demo && <span className="chip n">Demo client</span>}<div className="grow" /><span className="grey">Books on {d.on}</span></div>
      <div className="pad"><div className="cards">
        {b.asked && <FromFirm d={b.asked} />}
        {b.receivables && owed("Total Receivables", "invoices", b.receivables)}
        {b.payables && owed("Total Payables", "bills", b.payables)}
        {b.todo && <Card c="s4" t="To do in these books">{b.todo.map(([n, t, to]) => <div className="todo" key={t}><b className={n ? "" : "grey"}>{n}</b><span>{t}</span>{n !== 0 ? link(to, "Open") : <Ic n="check" />}</div>)}</Card>}
        {b.cash && <Card c="s8" t="Cash Flow" right={per("cf", b.cash.period)}><div style={{ display: "grid", gridTemplateColumns: "1fr 170px", gap: 16 }}><Line v={b.cash.line.map(([m, x]) => [m, +x])} tip={setTip} /><div className="r">{b.cash.side.map(([t, x]) => <div key={t} style={{ marginBottom: 10 }}><small>{t}</small><br /><b>{x}</b></div>)}</div></div></Card>}
        {b.banks && <Card c="s4" t="Bank and Credit Cards" right={<button type="button" className="btn link" onClick={() => go("banking")}>Open Banking</button>}>{b.banks.map((x) => <div className="todo" key={x.name}><span>{x.name}<small style={{ display: "block" }}>{[x.n ? `${x.n} lines to book` : "", x.bank && `in the bank ${x.bank}`].filter(Boolean).join(", ")}</small></span>{link(x.go, x.book)}</div>)}</Card>}
        {b.income && <Card c="s8" t="Income and Expense" right={<span><button type="button" className="btn link" onClick={(e) => pop(e.currentTarget, ["Accrual", "Cash"].map((x) => ({ text: x, on: x === b.income!.basis, do: () => set({ ...seen, basis: x }) })), { right: true })}>{b.income.basis} <Ic n="down" s={13} /></button>{per("ie", b.income.period)}</span>}>
          <div className="lg2"><span><i style={{ background: GREEN }} />Income {b.income.sum[0]}</span><span><i style={{ background: BLUE }} />Expense {b.income.sum[1]}</span></div><Bars v={b.income.bars.map(([m, i, e]) => [m, +i, +e])} tip={setTip} /></Card>}
        {b.top && <Card c="s4" t="Top Expenses" right={per("te", b.top.period)}>{b.top.rows.length ? b.top.rows.map(([t, v, w, to]) => <a key={t} className="hb" role="link" tabIndex={0} style={{ color: "inherit" }} onClick={() => go(to)} onKeyDown={(e) => { if (e.key === "Enter") go(to); }}><span>{t}</span><span><i style={{ width: `${Math.max(2, +w)}%` }} /></span><span className="r">{v.replace(/\.\d\d$/, "")}</span></a>) : "No expenses in this period"}</Card>}
        {!!b.projects?.length && <Card c="s8" t="Projects" flat><div className="ofl"><table className="t tight"><thead><tr><th>Project</th><th>Customer</th><th className="r">Unbilled Hours</th><th className="r">Unbilled Amount</th><th className="r">Unbilled Expenses</th></tr></thead><tbody>{b.projects.map((r) => <tr key={r.go} className="go" onClick={() => go(r.go)}>{r.v.map((x, n) => <td key={n} className={n > 1 ? "r" : ""}>{x}</td>)}</tr>)}</tbody></table></div></Card>}
        {b.watch && <Card c="s4" t="Account Watchlist">{b.watch.length ? b.watch.map(([t, v, to]) => <div className="todo" key={t}><span>{t}</span>{link(to, v)}</div>) : <span className="grey">Tick "Add to the watchlist" in a ledger.</span>}</Card>}
      </div></div>
      {tip && <Layer><div className="tip" style={{ left: Math.min(tip.x + 14, innerWidth - 190), top: Math.max(8, tip.y - 70) }}><div>{tip.head}</div>{tip.rows.map(([c, v, t]) => <div key={t}><span style={{ display: "inline-block", width: 12, height: 2, background: c, marginRight: 6, verticalAlign: "middle" }} /><strong>{v}</strong>  {t}</div>)}</div></Layer>}
    </>
  );
}
/** What the firm asks its client, and the answers. The client writes them here, the firm reads them here. */
function FromFirm({ d }: { d: Asked }) {
  const here = useHere(), [text, setText] = useState<Record<number, string>>({}), [busy, setBusy] = useState(0);
  const send = async (id: number) => { setBusy(id); try { const r = await here.api.post<{ toast: string }>("answer", { id, text: text[id], token: `${id}-${Date.now()}` }); toast(r.toast); here.fresh(); } catch (e) { toast(why(e), true); } setBusy(0); };
  if (d.own && !d.rows.length && !d.want.length && !d.reports.length && !d.send) return null;
  return <Card c="s12" t={d.own ? "From your accountant" : `Questions to the client${d.open ? `, ${d.open} without an answer` : ""}`} right={d.send ? <button type="button" className="btn" onClick={() => here.go("documents?add=1")}><Ic n="clip" />Send papers</button> : undefined}>
    {d.want.map((t) => <div className="todo" key={t}><b>1</b><span>Please send: {t}</span></div>)}
    {d.rows.map((r) => <div className="askline" key={r.id}><div><b>{r.what}</b><small>{r.line}</small></div><div>{r.ask}{r.said ? <p className="said">{r.said}<small>{r.on}</small></p> : d.own ? <form onSubmit={(e) => { e.preventDefault(); void send(r.id); }}><input className="in" aria-label={`Answer, ${r.what}`} placeholder="Your answer" value={text[r.id] ?? ""} onChange={(e) => setText({ ...text, [r.id]: e.target.value })} /><button className="btn main" disabled={busy === r.id || !(text[r.id] ?? "").trim()}>Send</button></form> : <p className="grey">No answer yet</p>}</div>{r.go && <button type="button" className="btn link" onClick={() => here.go(r.go)}>Open</button>}</div>)}
    {d.reports.map((r) => <div className="todo" key={r.go}><Ic n="chart" /><span>{r.name}<small style={{ display: "block" }}>{r.said}</small></span><button type="button" className="btn link" onClick={() => here.go(r.go)}>Open</button></div>)}
  </Card>;
}
function Card({ c, t, right, children, flat }: { c: string; t: string; right?: ReactNode; children: ReactNode; flat?: boolean }) {
  return <section className={`card ${c}`}><header><h2>{t}</h2>{right}</header><div className={flat ? "" : "in0"}>{children}</div></section>;
}

const Axis = ({ W, L, y, at }: { W: number; L: number; y: (v: number) => number; at: number[] }) => <>{at.map((v) => <g key={v}><line x1={L} x2={W - 4} y1={y(v)} y2={y(v)} stroke="#E3E8F3" /><text x={L - 7} y={y(v) + 4} textAnchor="end" fontSize="11" fill="#565E80">{short(v)}</text></g>)}</>;
export function Line({ v, tip }: { v: [string, number][]; tip: (t: Tip) => void }) {
  const [on, setOn] = useState(-1), W = 560, H = 190, L = 44, top = nice(Math.max(1, ...v.map((x) => x[1]))), low = Math.min(0, ...v.map((x) => x[1])), base = low < 0 ? -nice(-low) : 0;
  const x = (i: number) => L + (W - L - 14) * (v.length < 2 ? 0.5 : i / (v.length - 1)), y = (n: number) => 12 + (H - 42) * (1 - (n - base) / (top - base));
  return (
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label={`Cash at the end of each month: ${v.map(([m, n]) => `${m} ${fm(n)}`).join(", ")}`} onPointerLeave={() => { setOn(-1); tip(null); }}
      onPointerMove={(e) => { const b = e.currentTarget.getBoundingClientRect(), px = ((e.clientX - b.left) * W) / b.width; let i = 0; v.forEach((_, n) => { if (Math.abs(x(n) - px) < Math.abs(x(i) - px)) i = n; }); setOn(i); tip({ x: e.clientX, y: e.clientY, head: v[i][0], rows: [[TEAL, fm(v[i][1]), "Cash"]] }); }}>
      <Axis W={W} L={L} y={y} at={base < 0 ? [base, 0, top] : [0, top / 2, top]} />
      <path d={`M${v.map((r, i) => `${x(i)} ${y(r[1])}`).join("L")}`} fill="none" stroke={TEAL} strokeWidth="2" />
      {v.map(([m], i) => (v.length < 14 || i % 2 === 0) && <text key={m} x={x(i)} y={H - 8} textAnchor="middle" fontSize="11" fill="#565E80">{m.slice(0, 3)}</text>)}
      {on >= 0 && v[on] && <><line x1={x(on)} x2={x(on)} y1="8" y2={H - 28} stroke="#7A82A2" /><circle cx={x(on)} cy={y(v[on][1])} r="4.5" fill={TEAL} stroke="#fff" strokeWidth="2" /></>}
    </svg>
  );
}
function Bars({ v, tip }: { v: [string, number, number][]; tip: (t: Tip) => void }) {
  const W = 560, H = 200, L = 44, top = nice(Math.max(1, ...v.flatMap((x) => [x[1], x[2]]))), y = (n: number) => 10 + (H - 40) * (1 - Math.max(0, n) / top), g = (W - L - 8) / Math.max(1, v.length), w = Math.min(20, g / 2 - 3);
  const bar = (x: number, n: number, c: string) => { const t = y(n), h = H - 30 - t, r = Math.min(4, w / 2, h); return h < 1 ? null : <path d={`M${x} ${H - 30}V${t + r}Q${x} ${t} ${x + r} ${t}H${x + w - r}Q${x + w} ${t} ${x + w} ${t + r}V${H - 30}Z`} fill={c} />; };
  return (
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="group" aria-label="Income and expense of each month" onPointerLeave={() => tip(null)}>
      <Axis W={W} L={L} y={y} at={[0, top / 2, top]} />
      {v.map(([m, i, e], n) => { const c = L + g * n + g / 2, show = (px: number, py: number) => tip({ x: px, y: py, head: m, rows: [[GREEN, fm(i), "Income"], [BLUE, fm(e), "Expense"]] }); return <g key={m}>{bar(c - w - 1, i, GREEN)}{bar(c + 1, e, BLUE)}<text x={c} y={H - 12} textAnchor="middle" fontSize="11" fill="#565E80">{m.slice(0, 3)}</text><rect x={c - g / 2} y="6" width={g} height={H - 34} fill="transparent" tabIndex={0} role="img" aria-label={`${m}: income ${fm(i)}, expense ${fm(e)}`} onPointerMove={(z) => show(z.clientX, z.clientY)} onFocus={(z) => { const r = z.currentTarget.getBoundingClientRect(); show(r.left, r.top + 40); }} onBlur={() => tip(null)} /></g>; })}
    </svg>
  );
}
