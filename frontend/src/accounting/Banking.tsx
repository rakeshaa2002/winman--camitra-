// Banking: the accounts, the lines of a bank and what they become in the books, rules, import of a statement, reconciliation.
// Amounts that are added here while ticking are only shown; the server adds them again before it saves.
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { http } from "../api";
import type { PageProps } from "./Books";
import type { Answer, Here, WinField } from "./api";
import { Line } from "./Home";
import { choose, perform, plainOpts, sendFiles, source, WinControl, type After } from "./run";
import { Busy, closeWin, DateIn, dmy, Empty, Ic, openWin, Pick, pop, St, TextIn, toast, why, type Entry } from "./ui";

type V = Record<string, unknown>;
interface Head { key: string; name: string; type: string; bank: string; books: string; n: number; tabs: string[]; gear: string[]; out: string[]; in: string[]; to: string; can: { c: boolean; e: boolean; d: boolean }; others: [string, string][]; payout: boolean; codes: string[]; seps: string[]; demo: boolean; part: string }
interface LineRow { key: string; day: string; year: string; text: string; ref: string; amt: string; in: boolean; best: boolean; rule: string; asked: boolean }
interface OpenPage extends Head { lines: LineRow[]; nbest: number; nrule: number; excluded: boolean; nex: number; imported: boolean }
interface AllPage extends Head { cols: string[]; states: [string, number][]; state: string; rows: { id: string; go: string; v: string[]; small: string; line: string }[]; total: number; pg: number; pages: number }
interface ViewPage extends Head { line: [string, string][]; facts: [string, string][] }
interface CardRow { id: string; head: string; date: string; amt: string; minus: boolean; small: string; n: string }
interface Field extends WinField { re?: number; opts2?: [string, string, string?, string?][] }
interface Drawn { v: V; fields: Field[]; table: { cols: string[]; rows: { key: string; v: string[]; amt: string }[]; left: string; over: boolean; text: string } | null; rule: string; split: { on: boolean; text: string; tax: boolean; left: string; ok: boolean } | null; suspense: boolean; amount: string; date: string }
interface PanelData { key: string; amount: string; said: string; in: boolean; text: string; ref: string; date: string; best: CardRow[]; possible: CardRow[]; open: CardRow[]; types: string[]; filtered: boolean; state: string; asked: string; answer: string; form: Drawn }

const paise = (v: unknown) => Math.round(Number(String(v ?? "").replace(/[,\s₹]/g, "") || 0) * 100);
const fm = (p: number) => (p / 100).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const e = encodeURIComponent;
const act = (here: Here, at: string, name: string, keys: string[] = [], v: V | null = null, after: After = {}, more?: (a: Answer & { pick?: string; offer?: string }) => void) =>
  perform(here, async (x, ok, token) => { const a = await here.api.post<Answer>(at, { do: name, keys, v: x, ok, token }); more?.(a); return a; }, after, v);
const enter = (f: () => void) => (ev: KeyboardEvent) => { if (ev.key === "Enter" && ev.target === ev.currentTarget) { ev.preventDefault(); f(); } };

export default function Banking({ path, query, here }: PageProps) {
  const [key, sub] = path;
  if (!key) return <Overview here={here} add={!!query.add} />;
  if (key === "rules" || sub === "rules") return <Rules here={here} back={key === "rules" ? "" : key} />;
  if (sub === "import") return <Import key={key} here={here} at={key} />;
  if (sub === "reconcile") return <Reconcile key={key} here={here} at={key} />;
  if (sub === "history") return <History here={here} at={key} />;
  return <AccountPage key={key} here={here} at={key} query={query} />;
}

// ------------------------------------------------ overview
function Overview({ here, add }: { here: Here; add: boolean }) {
  const { api, client, go } = here;
  const q = useQuery({ queryKey: ["ac", client, "bank"], queryFn: () => api.get<{ rows: { key: string; name: string; small: string; main: boolean; n: number | ""; v: string[] }[]; open: number; first: string; cols: string[]; can: boolean }>("bank") }), d = q.data;
  const make = () => perform(here, (v, ok, token) => api.post<Answer>("bank", { v, ok, token }));
  const once = useRef(false);
  useEffect(() => { if (add && d?.can && !once.current) { once.current = true; go("banking", true); void make(); } }, [add, d]); // eslint-disable-line react-hooks/exhaustive-deps
  if (q.error) return <Empty t="Banking cannot be shown" p={why(q.error)} />;
  if (!d) return <Busy on />;
  return (
    <>
      <div className="ph"><h1>Banking Overview</h1><div className="grow" />{d.can && <><button type="button" className="btn" disabled={!d.first} onClick={() => go(`banking/${d.first}/import`)}><Ic n="up" />Import Statement</button><button type="button" className="btn main" onClick={make}>Add Bank or Credit Card</button></>}</div>
      {d.open > 0 && <div className="warn">{d.open} Uncategorized Transactions. <a role="link" tabIndex={0} onClick={() => go(`banking/${d.first}`)} onKeyDown={enter(() => go(`banking/${d.first}`))}>Categorize now</a></div>}
      <div className="ofl" style={{ padding: "16px 0" }}><table className="t"><thead><tr>{d.cols.map((c, n) => <th key={c} className={n > 0 && n < 4 ? "r" : ""}>{c}</th>)}</tr></thead>
        <tbody>{d.rows.map((r) => <tr key={r.key} className="go" tabIndex={0} onClick={() => go(`banking/${r.key}`)} onKeyDown={enter(() => go(`banking/${r.key}`))}><td><b style={{ fontWeight: 500 }}>{r.name}</b>{r.main && <> <span className="chip">Primary</span></>}<br /><small>{r.small}</small></td><td className="r">{r.n || (r.v[0] ? "-" : "")}</td>{r.v.map((x, n) => <td key={n} className={n < 2 ? "r" : ""}>{x}</td>)}</tr>)}</tbody></table></div>
      <p className="note" style={{ padding: "0 20px" }}>The two amounts differ while lines are not booked or cheques are on the way. The Bank Reconciliation Statement explains the difference. CA Mitra never asks for a net banking password: the statement comes as a file.</p>
    </>
  );
}

// ------------------------------------------------ one account
const seen: Record<string, { part?: string; state?: string; excluded?: boolean }> = {};
function AccountPage({ here, at, query }: { here: Here; at: string; query: Record<string, string> }) {
  const { api, client, go } = here, mine = (seen[`${client}/${at}`] ??= {});
  const [part, setPart] = useState(query.part ?? mine.part), [state, setState] = useState(query.state ?? mine.state ?? "All"), [excluded, setEx] = useState(!!mine.excluded), [pg, setPg] = useState(1), [find, setFind] = useState("");
  Object.assign(mine, { part, state, excluded });
  const q = useQuery({ queryKey: ["ac", client, "bank", at, part, state, excluded, pg, find], queryFn: () => api.get<Head>(`bank/${e(at)}`, { part, state: part === "All Transactions" ? state : undefined, excluded: excluded ? 1 : undefined, pg, q: find }), placeholderData: keepPreviousData }), d = q.data;
  const url = `bank/${e(at)}`, run = (name: string, keys: string[] = [], after: After = {}) => act(here, url, name, keys, null, after);
  const once = useRef(false);
  useEffect(() => {
    if (!query.add || !d || once.current) return;
    once.current = true;
    go(`banking/${at}`, true);
    void run("Add Transaction", [query.add, d.in.includes(query.add) && !d.out.includes(query.add) ? "in" : "out"]);
  }, [query.add, d]); // eslint-disable-line react-hooks/exhaustive-deps
  if (q.error) return <Empty t="This account cannot be shown" p={why(q.error)}><button type="button" className="btn" onClick={() => go("banking")}>Banking Overview</button></Empty>;
  if (!d) return <Busy on />;
  const show = (p: string) => { setPart(p); setPg(1); setFind(""); };
  const gear: Record<string, () => void> = {
    "Import Statement": () => go(`banking/${at}/import`), "Manage Transaction Rules": () => go(`banking/${at}/rules`), "Reconciliation History": () => go(`banking/${at}/history`),
    "Bank Reconciliation Statement": () => go(`reports/brs?acc=${at}`), "Cheque Register": () => go(`reports/chq?acc=${at}`),
  };
  const may: Record<string, boolean> = { "Import Statement": d.can.c, Edit: d.can.e, "Cheque positions": d.can.e, "Mark as Inactive": d.can.e, Delete: d.can.d, "Undo Last Import": d.can.d };
  const bank = d.tabs.length > 2;
  return (
    <>
      <div className="ph"><h1>{d.name}</h1>{d.bank && <span className="grey">Amount in Bank <b>₹{d.bank}</b></span>}<span className="grey">Amount in Books <b>₹{d.books}</b></span><div className="grow" />
        {d.payout && d.can.c && <button type="button" className="btn" onClick={() => payout(here, at)}><Ic n="up" />Import Payout Report</button>}
        {bank && d.can.c && <button type="button" className="btn" onClick={() => go(`banking/${at}/import`)}><Ic n="up" />Import Statement</button>}
        {d.can.c && <button type="button" className="btn main" onClick={(ev) => pop(ev.currentTarget, [{ h: "Money Out" }, ...d.out.map((t) => ({ text: t, do: () => run("Add Transaction", [t, "out"]) })), { h: "Money In" }, ...d.in.map((t) => ({ text: t, do: () => run("Add Transaction", [t, "in"]) }))] as Entry[], { right: true })}>Add Transaction <Ic n="down" /></button>}
        <button type="button" className="btn" aria-label="More" onClick={(ev) => pop(ev.currentTarget, d.gear.map((t) => ({ text: t, do: gear[t] ?? (() => run(t)), off: may[t] === false ? "Your role has no right for this" : undefined })), { right: true })}><Ic n="dots" /></button></div>
      <div className="tabs" role="tablist">{d.tabs.map((t) => <button type="button" key={t} role="tab" aria-selected={d.part === t} className={d.part === t ? "on" : ""} onClick={() => show(t)}>{t}{t[0] === "U" ? ` (${d.n})` : ""}</button>)}</div>
      <Busy on={q.isFetching && q.isPlaceholderData} />
      {d.part === "Overview" ? <View d={d as ViewPage} here={here} at={at} bank={bank} /> : d.part === "All Transactions" ? <All d={d as AllPage} here={here} at={at} run={run} state={state} set={(s) => { setState(s); setPg(1); }} pg={setPg} find={find} setFind={(x) => { setFind(x); setPg(1); }} /> : <Open d={d as OpenPage} here={here} at={at} run={run} setEx={setEx} />}
    </>
  );
}

function View({ d, here, at, bank }: { d: ViewPage; here: Here; at: string; bank: boolean }) {
  const [tip, setTip] = useState<{ head: string; rows: [string, string, string][] } | null>(null);
  return (
    <div className="pad"><div className="cards">
      <section className="card s8"><header><h2>Balance in the books</h2><span className="grey">{tip ? `${tip.head}: ${tip.rows[0]?.[1]}` : ""}</span></header><div className="in0"><Line v={d.line.map(([m, x]) => [m, +x])} tip={(t) => setTip(t)} /></div></section>
      <section className="card s4"><header><h2>Details</h2></header><div className="in0">{d.facts.map(([t, x]) => <div className="todo" key={t}><span className="grey">{t}</span><span className="r">{x}</span></div>)}{bank && <><br /><button type="button" className="btn main" onClick={() => here.go(`banking/${at}/reconcile`)}>Reconcile Account</button></>}</div></section>
    </div></div>
  );
}

function All({ d, here, at, run, state, set, pg, find, setFind }: { d: AllPage; here: Here; at: string; run: (n: string, k?: string[], a?: After) => void; state: string; set: (s: string) => void; pg: (n: number) => void; find: string; setFind: (x: string) => void }) {
  const go = (to: string) => to && here.go(to), undo: Record<string, string> = { Matched: "Unmatch", Categorized: "Uncategorize", Excluded: "Restore" };
  return (
    <>
      <div className="tools">{d.states.map(([s, n]) => <button type="button" key={s} className={`btn sm ${s === state ? "main" : ""}`} onClick={() => set(s)}>{s} ({n})</button>)}<div className="grow" style={{ flex: 1 }} /><div style={{ width: 210 }}><TextIn label="Search in these entries" ph="Search" v={find} take={setFind} soon={setFind} /></div></div>
      {d.rows.length ? <div className="ofl"><table className="t tight"><thead><tr>{d.cols.map((c, n) => <th key={c} className={n > 3 ? "r" : ""}>{c}</th>)}<th /></tr></thead>
        <tbody>{d.rows.map((r, n) => <tr key={`${r.id}|${r.line}|${n}`} className={r.go ? "go" : ""} tabIndex={r.go ? 0 : undefined} onClick={() => go(r.go)} onKeyDown={enter(() => go(r.go))}>{r.v.map((x, i) => <td key={i} className={i > 3 ? "r" : ""}>{i === 3 ? <St t={x} /> : x}{i === 2 && r.small && <><br /><small>{r.small}</small></>}</td>)}<td>{undo[r.v[3]] && r.line && d.can.e && <button type="button" className="btn link" onClick={(ev) => { ev.stopPropagation(); run(undo[r.v[3]], [r.line]); }}>{undo[r.v[3]]}</button>}</td></tr>)}</tbody></table></div>
        : <Empty t="Nothing here" p={find ? "No entry has this text." : state === "All" ? "This account has no entries yet." : `No entry is ${state}.`} />}
      {d.pages > 1 && <div className="tools"><button type="button" className="btn sm" disabled={d.pg < 2} onClick={() => pg(d.pg - 1)}>Before</button><span className="grey">Page {d.pg} of {d.pages}, {d.total} entries</span><button type="button" className="btn sm" disabled={d.pg >= d.pages} onClick={() => pg(d.pg + 1)}>Next</button></div>}
      <p className="note" style={{ padding: "10px 20px" }}>An entry that was matched or categorized can be changed after Unmatch or Uncategorize. <a role="link" tabIndex={0} onClick={() => here.go(`banking/${at}/history`)} onKeyDown={enter(() => here.go(`banking/${at}/history`))}>Reconciliation History</a></p>
    </>
  );
}

const STEP = 250;
function Open({ d, here, at, run, setEx }: { d: OpenPage; here: Here; at: string; run: (n: string, k?: string[], a?: After) => void; setEx: (x: boolean) => void }) {
  const [sel, setSel] = useState(""), [ticks, setTicks] = useState<Set<string>>(new Set()), [most, setMost] = useState(STEP), place = useRef(0), list = useRef<HTMLDivElement>(null);
  const keys = useMemo(() => d.lines.map((l) => l.key), [d.lines]);
  useEffect(() => { setTicks((o) => { const n = new Set([...o].filter((k) => keys.includes(k))); return n.size === o.size ? o : n; }); }, [keys]);
  let now = keys.indexOf(sel);
  if (now < 0) now = Math.min(place.current, keys.length - 1);
  place.current = Math.max(now, 0);
  const line = d.lines[now];
  const pick = (k: string) => { place.current = keys.indexOf(k); setSel(k); };
  const clear = { clear: () => setTicks(new Set()) };
  const some = (name: string) => run(name, keys.filter((k) => ticks.has(k)), clear);
  const move = (ev: KeyboardEvent) => {
    if (ev.key !== "ArrowDown" && ev.key !== "ArrowUp") return;
    ev.preventDefault();
    const n = Math.max(0, Math.min(now + (ev.key === "ArrowDown" ? 1 : -1), keys.length - 1));
    pick(keys[n]);
    if (n >= most) setMost(most + STEP);
    requestAnimationFrame(() => list.current?.querySelector<HTMLElement>(`[data-l="${CSS.escape(keys[n])}"]`)?.focus());
  };
  const other = <button type="button" className="btn link" onClick={() => { setEx(!d.excluded); setTicks(new Set()); setSel(""); }}>{d.excluded ? "Uncategorized" : `Excluded${d.nex ? ` (${d.nex})` : ""}`}</button>;
  if (!line) return <Empty t={d.excluded ? "No excluded lines" : d.imported || d.to ? "All lines are booked" : "No statement yet"} p={d.excluded ? "A line that does not belong into the books can be excluded." : "Import the next statement, or reconcile the account."}><button type="button" className="btn main" onClick={() => here.go(`banking/${at}/${d.excluded || d.imported || d.to ? "reconcile" : "import"}`)}>{d.excluded || d.imported || d.to ? "Reconcile Account" : "Import Statement"}</button> {(d.excluded || d.nex > 0) && <button type="button" className="btn" onClick={() => setEx(!d.excluded)}>{d.excluded ? "Back" : `Show excluded lines (${d.nex})`}</button>}</Empty>;
  const bulk = d.excluded ? ["Restore", "Delete lines"] : ["Match", "Categorize", "Exclude", "Delete lines"];
  return (
    <>
      {ticks.size ? <div className="bulk">{bulk.map((t) => <button type="button" key={t} className="btn sm" disabled={t === "Delete lines" ? !d.can.d : t === "Categorize" ? !d.can.c : !d.can.e} onClick={() => some(t === "Match" ? "Match all best matches" : t)}>{t === "Delete lines" ? "Delete" : t}</button>)}<b>{ticks.size} selected</b><button type="button" className="btn link" onClick={() => setTicks(new Set())}>Clear</button></div>
        : <div className="tools" style={{ padding: "7px 14px" }}>{!d.excluded && <><button type="button" className="btn sm" disabled={!d.nbest || !d.can.e} onClick={() => run("Match all best matches")}>Match all best matches ({d.nbest})</button><button type="button" className="btn sm" disabled={!d.nrule || !d.can.c} onClick={() => run("Book all recognized")}>Book all recognized ({d.nrule})</button></>}{other}</div>}
      <div className="bank">
        <div ref={list} onKeyDown={move} role="listbox" aria-label="Lines of the bank">
          <label className="bl" style={{ cursor: "default" }}><input type="checkbox" aria-label="Select all" checked={ticks.size === keys.length} onChange={(ev) => setTicks(new Set(ev.target.checked ? keys : []))} /><span className="grey">All</span><span className="grey">{keys.length} {keys.length === 1 ? "line" : "lines"}</span><span /></label>
          {d.lines.slice(0, Math.max(most, now + 1)).map((l) => <div key={l.key} data-l={l.key} role="option" aria-selected={l === line} className={`bl ${l === line ? "on" : ""}`} tabIndex={l === line ? 0 : -1} onClick={() => pick(l.key)} onKeyDown={enter(() => document.querySelector<HTMLElement>(".ac #bp .btn.main:not([disabled])")?.focus())}>
            <input type="checkbox" tabIndex={-1} aria-label={`Select ${l.text}`} checked={ticks.has(l.key)} onClick={(ev) => ev.stopPropagation()} onChange={(ev) => setTicks((o) => { const n = new Set(o); if (ev.target.checked) n.add(l.key); else n.delete(l.key); return n; })} />
            <span>{l.day}<br /><small>{l.year}</small></span>
            <span style={{ overflowWrap: "anywhere" }}>{l.text}<br /><small>{l.ref}</small>{l.best ? <> <span className="chip g">Match found</span></> : l.rule ? <> <span className="chip">Recognized: {l.rule}</span></> : null}</span>
            <b className={l.in ? "green" : "red"} style={{ textAlign: "right" }}>{l.amt}<br /><small>{l.in ? "Deposit" : "Withdrawal"}</small></b></div>)}
          {keys.length > most && <button type="button" className="btn link" style={{ margin: 12 }} onClick={() => setMost(most + STEP)}>Show {Math.min(STEP, keys.length - most)} more</button>}
        </div>
        <div id="bp">{d.excluded ? <div className="pad"><h3>{line.text}</h3><p className="grey">{line.day}-{line.year}, {line.amt} {line.in ? "deposit" : "withdrawal"}. This line is left out of the books.</p><button type="button" className="btn main" disabled={!d.can.e} onClick={() => run("Restore", [line.key])}>Restore</button></div> : <Panel key={line.key} here={here} at={at} line={line.key} head={d} />}</div>
      </div>
    </>
  );
}

// ------------------------------------------------ what one line becomes
const NONE: Record<string, string> = {};
function Panel({ here, at, line, head }: { here: Here; at: string; line: string; head: Head }) {
  const { api, client } = here, url = `bank/${e(at)}`;
  const [filter, setFilter] = useState(NONE), [tab, setTab] = useState<number | null>(null), [picks, setPicks] = useState<Record<string, number>>({});
  const q = useQuery({ queryKey: ["ac", client, "bank", at, "line", line, filter], queryFn: () => api.get<PanelData>(`${url}/line/${e(line)}`, filter), placeholderData: keepPreviousData, retry: false }), d = q.data;
  const first = useRef<Drawn | null>(null);
  const opened = useRef(0);
  if (d && !first.current) { first.current = d.form; opened.current = d.best.length ? 0 : 1; }
  if (q.error) return <div className="pad grey">{why(q.error)}</div>;
  if (!d || !first.current) return <Busy on />;
  const now = tab ?? opened.current, chosen = Object.keys(picks), pending = paise(d.amount) - Object.values(picks).reduce((a, b) => a + b, 0);
  const toggle = (c: CardRow) => setPicks((o) => { const n = { ...o }; if (c.id in n) delete n[c.id]; else n[c.id] = paise(c.n); return n; });
  const match = (ids: string[]) => act(here, url, "Match", [line], { picks: ids });
  const rest = () => act(here, url, "Create New Transaction", [line, String(pending / 100)], null, {}, (a) => { if (a.pick) setPicks((o) => ({ ...o, [a.pick!]: pending })); });
  const card = (c: CardRow, best: boolean) => <div key={c.id} className={`match ${c.id in picks ? "on" : ""}`}><span>{c.date} | {c.head}</span><b className={c.minus === d.in ? "amber" : ""}>{c.amt}{c.minus === d.in ? (c.minus ? " withdrawal" : " deposit") : ""}</b><small>{c.small}</small>{best && !chosen.length ? <button type="button" className="btn main sm" disabled={!head.can.e} onClick={() => match([c.id])}>Match</button> : <button type="button" className="btn sm" onClick={() => toggle(c)}>{c.id in picks ? "Unselect" : "Select"}</button>}</div>;
  const hidden = chosen.filter((id) => ![...d.best, ...d.possible, ...d.open].some((c) => c.id === id)).length;
  return (
    <>
      <div className="tabs" role="tablist" style={{ position: "sticky", top: 0, background: "#fff", zIndex: 3 }}>{["Match Transactions", "Categorize Manually"].map((t, n) => <button type="button" key={t} role="tab" aria-selected={now === n} className={now === n ? "on" : ""} onClick={() => setTab(n)}>{t}</button>)}</div>
      {now === 1 ? <div style={{ padding: "14px 18px" }}><CatForm here={here} at={at} line={line} start={first.current} head={head} panel={d} /></div> : <>
        <div style={{ padding: "14px 18px" }}>
          {d.best.length > 0 && <><h3>Best Matches</h3>{d.best.map((c) => card(c, true))}</>}
          <div style={{ display: "flex", alignItems: "center", margin: "12px 0" }}><h3 style={{ flex: 1, margin: 0 }}>Possible Matches</h3>{d.filtered && <button type="button" className="btn link" onClick={() => setFilter(NONE)}>Clear the filter</button>}<button type="button" className="btn link" onClick={() => filterWindow(here, d, filter, setFilter)}><Ic n="search" />Filter</button></div>
          {d.possible.map((c) => card(c, false))}
          {d.open.length > 0 && <><h3>Open invoices and bills</h3><p className="note" style={{ marginTop: 0 }}>Choosing one makes its payment.</p>{d.open.map((c) => card(c, false))}</>}
          {!d.possible.length && !d.open.length && <p className="grey">{d.filtered ? "Nothing fits to the filter." : "No other open entry in the books."}</p>}
          {head.can.c && pending !== 0 && <button type="button" className="btn link" onClick={rest}>+ Create New Transaction{chosen.length ? " for the rest" : ""}</button>}
        </div>
        <div className="pend"><span style={{ flex: 1 }}>Pending <b className={pending ? "red" : "green"}>{fm(Math.abs(pending))}</b>{hidden > 0 && <small> with {hidden} chosen outside this filter</small>}</span><button type="button" className="btn main" disabled={!chosen.length || pending !== 0 || !head.can.e} onClick={() => match(chosen)}>Match</button><button type="button" className="btn" onClick={() => setTab(1)}>Categorize Manually</button></div>
      </>}
    </>
  );
}

function filterWindow(here: Here, d: PanelData, now: Record<string, string>, set: (x: Record<string, string>) => void) {
  const Body = () => {
    const [v, setV] = useState(now), at = useRef(now), put = (k: string, x: string) => { at.current = { ...at.current, [k]: x }; setV(at.current); };
    const send = () => { const x = at.current; closeWin(id); set(Object.fromEntries(Object.entries(x).filter(([k, y]) => y && (k !== "name" || x.party)))); };
    const row = (l: string, c: ReactNode) => <div className="f"><label>{l}</label><div>{c}</div></div>, two = { display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 };
    return (
      <form onSubmit={(ev) => { ev.preventDefault(); (document.activeElement as HTMLElement | null)?.blur(); setTimeout(send); }}>
        {row("Amount Range", <div style={two}><TextIn num label="Amount from" ph="From" v={v.lo ?? ""} take={(x) => put("lo", x)} /><TextIn num label="Amount to" ph="To" v={v.hi ?? ""} take={(x) => put("hi", x)} /></div>)}
        {row("Date Range", <div style={two}><DateIn label="Date from" today={here.frame.today} v={v.from ?? ""} take={(x) => put("from", x)} /><DateIn label="Date to" today={here.frame.today} v={v.to ?? ""} take={(x) => put("to", x)} /></div>)}
        {row("Customer or Vendor", <Pick label="Customer or Vendor" text={v.party ? v.name ?? "" : ""} v={v.party ?? ""} load={source(here, "party", "any")} take={(x, o) => { put("party", x); put("name", o[1]); }} />)}
        {row("Type", <Pick label="Type" text={v.type ?? ""} ph="All types" v={v.type ?? ""} opts={[["", "All types"], ...plainOpts(d.types)!]} take={(x) => put("type", x)} />)}
        {row("Reference#", <TextIn label="Reference#" v={v.ref ?? ""} take={(x) => put("ref", x)} />)}
        {row("", <label className="tick"><input type="checkbox" checked={!!v.more} onChange={(ev) => put("more", ev.target.checked ? "1" : "")} />Include {d.in ? "Withdrawals" : "Deposits"}, and all open invoices and bills</label>)}
        <div style={{ display: "flex", gap: 9, marginTop: 14 }}><button className="btn main">Filter</button><button type="button" className="btn" onClick={() => { closeWin(id); set(NONE); }}>Clear</button></div>
      </form>
    );
  };
  const id: number = openWin("Filter", <Body />, { w: 560 });
}

interface Part { acc: string; name?: string; amt: string; gst?: string; tax?: string; text?: string }
function CatForm({ here, at, line, start, head, panel }: { here: Here; at: string; line: string; start: Drawn; head: Head; panel: PanelData }) {
  const url = `bank/${e(at)}`, [d, setD] = useState(start), [v, setV] = useState<V>(start.v), [text, setText] = useState<Record<string, string>>({}), [busy, setBusy] = useState(false), turn = useRef(0), now = useRef(v);
  const [ask, setAsk] = useState(true), [question, setQuestion] = useState("What is this amount for, and do you have a bill for it?");
  const redraw = async (nv: V) => {
    const n = ++turn.current;
    setBusy(true);
    try { const x = await here.api.post<Drawn>(`${url}/line/${e(line)}`, { v: nv }); if (n === turn.current) { now.current = x.v; setV(x.v); setD((o) => ({ ...x, rule: o.rule && x.v.cat === start.v.cat ? o.rule : "" })); setText({}); } } catch (x) { toast(why(x), true); } finally { if (n === turn.current) setBusy(false); }
  };
  const put = (k: string, x: unknown, f?: Field, t?: string) => {
    const nv = { ...now.current, [k]: x };
    if (k === "cat") { for (const y of ["acc", "party", "al", "al_of", "split", "from", "tds", "gst"]) delete nv[y]; }
    if (k === "party") { delete nv.al; delete nv.al_of; delete nv.from; if (!x) delete nv.acc; }
    now.current = nv;
    setV(nv);
    if (t !== undefined) setText((o) => ({ ...o, [k]: t }));
    if (f?.re) void redraw(nv);
  };
  const split = (v.split as Part[] | undefined) ?? [], parts = (x: Part[]) => { const nv: V = { ...now.current, split: x }; if (!x.length) delete nv.split; else { delete nv.gst; delete nv.tds; } now.current = nv; setV(nv); void redraw(nv); };
  const files = (v.files as { key: string; name: string }[] | undefined) ?? [];
  const save = () => {
    (document.activeElement as HTMLElement | null)?.blur();
    setTimeout(() => act(here, url, "Save", [line], { ...now.current, ...(d.suspense && ask ? { question } : {}) }, {}, (a) => { if (a.offer) offer(here, at, panel, now.current); }));
  };
  const row = (l: string, c: ReactNode, must = false, k = l) => <div key={k} className={`f ${must ? "must" : ""}`} style={{ gridTemplateColumns: "150px 1fr", marginBottom: 8 }}><label>{l}{must ? "*" : ""}</label><div>{c}</div></div>;
  const control = (f: Field) => f.opts2 ? <Pick label={f.l} text={text[f.key] ?? f.text ?? ""} v={String(v[f.key] ?? "")} opts={f.opts2} take={(x, o) => put(f.key, x, f, o[1])} />
    : <WinControl here={here} f={f} v={v[f.key] ?? f.v} text={text[f.key] ?? f.text ?? String(f.v ?? "")} set={(x, t) => put(f.key, x, f, t)} />;
  const [cat, ...others] = d.fields, tail = others.filter((f) => ["ref", "text", "cc"].includes(f.key)), mid = others.filter((f) => !tail.includes(f));
  return (
    <form onSubmit={(ev) => { ev.preventDefault(); save(); }} aria-busy={busy}>
      {d.rule && <div className="warn ok" style={{ margin: "0 0 12px" }}>Filled by the rule "{d.rule}"</div>}
      {panel.asked && <div className="warn" style={{ margin: "0 0 12px" }}>Asked the client: {panel.asked}{panel.answer && <><br /><b>Answer: {panel.answer}</b></>}</div>}
      {row(cat.l, control(cat), true)}
      {row("Date", <div className="show">{d.date}</div>)}
      {row("Amount", <div className="show"><b>{d.amount}</b> <small style={{ display: "inline" }}>from the bank, cannot be changed</small> {d.split?.on && !split.length && <button type="button" className="btn link" onClick={() => parts([{ acc: String(v.acc ?? ""), name: text.acc ?? d.fields.find((f) => f.key === "acc")?.text, gst: String(v.gst ?? ""), amt: String(Math.abs(paise(panel.amount)) / 100) }, { acc: "", amt: "" }])}>{d.split.text}</button>}</div>)}
      {split.length > 0 && <div style={{ margin: "4px 0 12px" }}>
        <table className="t tight"><thead><tr><th>Account</th>{d.split?.tax && <th style={{ width: 120 }}>Tax</th>}<th>Description</th><th className="r" style={{ width: 118 }}>Amount</th><th /></tr></thead>
          <tbody>{split.map((s, n) => { const set = (x: Partial<Part>) => parts(((now.current.split as Part[]) ?? split).map((o, i) => (i === n ? { ...o, ...x } : o))); return <tr key={n}><td><Pick label={`Account, line ${n + 1}`} text={s.name ?? ""} v={s.acc} load={source(here, "account", d.split?.tax ? "expense" : "all")} take={(x, o) => set({ acc: x, name: o[1] })} /></td>{d.split?.tax && <td><Pick label={`Tax, line ${n + 1}`} ph="No tax" text={s.tax ?? (s.gst ? `GST${s.gst}` : "")} v={s.gst ?? ""} load={source(here, "tax", "")} take={(x, o) => set({ gst: x, tax: x ? o[1] : "" })} /></td>}<td><TextIn label={`Description, line ${n + 1}`} v={s.text ?? ""} take={(x) => set({ text: x })} /></td><td><TextIn num cls="r" label={`Amount, line ${n + 1}`} v={s.amt} take={(x) => set({ amt: x })} /></td><td><button type="button" className="ib" aria-label={`Remove line ${n + 1}`} onClick={() => parts(split.length > 2 ? split.filter((_, i) => i !== n) : [])}><Ic n="x" /></button></td></tr>; })}</tbody></table>
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}><button type="button" className="btn link" onClick={() => parts([...split, { acc: "", amt: "" }])}>+ Add line</button><span style={{ flex: 1 }} /><span>Left <b className={d.split?.ok ? "green" : "red"}>{d.split?.left}</b></span><button type="button" className="btn link" onClick={() => parts([])}>One account only</button></div>
      </div>}
      {mid.map((f) => row(f.k === "tick" ? "" : f.l, control(f), f.must, f.key))}
      {d.table && (d.table.rows.length ? <><div className="ofl"><table className="t tight"><thead><tr>{d.table.cols.map((c, n) => <th key={c} className={n > 1 ? "r" : ""}>{c}</th>)}</tr></thead><tbody>{d.table.rows.map((r) => <tr key={r.key}>{r.v.map((x, n) => <td key={n} className={n > 1 ? "r" : ""}>{x}</td>)}<td className="r" style={{ width: 130 }}><TextIn num cls="r" label={`Payment, ${r.v[0]}`} v={String(r.amt ?? "")} take={(x) => { const nv = { ...now.current, al: { ...(now.current.al as V), [r.key]: x } }; now.current = nv; void redraw(nv); }} /></td></tr>)}</tbody></table></div><p className={d.table.over ? "red" : "grey"}>{d.table.text}</p></> : <p className="grey">{d.table.text}</p>)}
      {tail.map((f) => row(f.l, control(f), f.must, f.key))}
      {String(v.cat) === "Expense" && row("Receipt", <><button type="button" className="btn sm" onClick={() => choose(true, (x) => sendFiles(here, x, "expenses").then((y) => put("files", [...files, ...y.files]), (x2) => toast(why(x2), true)))}><Ic n="clip" />Attach</button> {files.map((f) => <span key={f.key} className="chip n" style={{ marginRight: 6 }}>{f.name} <button type="button" className="btn link" aria-label={`Take ${f.name} off`} onClick={() => put("files", files.filter((x) => x !== f))}>x</button></span>)}</>)}
      {d.suspense && row("Ask the client", <><label className="tick"><input type="checkbox" checked={ask} onChange={(ev) => setAsk(ev.target.checked)} />Keep a question for the client portal</label>{ask && <textarea className="in" aria-label="Question" value={question} onChange={(ev) => setQuestion(ev.target.value)} />}</>)}
      <div style={{ display: "flex", gap: 9 }}><button className="btn main" disabled={busy || !head.can.c}>Save</button><button type="button" className="btn" disabled={!head.can.c} onClick={() => ruleFrom(here, panel, now.current)}>Make a rule from this line</button></div>
    </form>
  );
}

function offer(here: Here, at: string, d: PanelData, v: V) {
  const id: number = openWin("Make a rule?", <p style={{ margin: 0 }}>Three lines with this text were booked in the same way: {d.text}. A rule can fill the next ones by itself.</p>, { w: 460, foot: <><button type="button" className="btn main" onClick={() => { closeWin(id); ruleFrom(here, d, v); }}>Make a rule</button><button type="button" className="btn" onClick={() => closeWin(id)}>Not now</button></> });
  void at;
}

// ------------------------------------------------ rules
interface Rule { name: string; apply: string; match: number; crit: [string, string, string][]; as: string; acc: string; party: string; gst: string | number | null; tds: string; mode: string; ref: string; text: string; what: string; auto: number; firm: number; at?: string }
interface RulesData { rows: { at: string; v: string[]; rule: Rule }[]; lists: Record<string, string[]>; auto: boolean; firm: boolean; can: boolean; demo: boolean }
const HEADS = ["Rule Name", "Apply To", "Criteria", "Record As", "Account", "Tax", "Lines go to", "Used for"];
function Rules({ here, back }: { here: Here; back: string }) {
  const { api, client, go } = here, q = useQuery({ queryKey: ["ac", client, "bank", "rules"], queryFn: () => api.get<RulesData>("bank/rules") }), d = q.data;
  if (q.error) return <Empty t="The rules cannot be shown" p={why(q.error)} />;
  if (!d) return <Busy on />;
  const run = (name: string, at: string) => perform(here, (_, ok, token) => api.post<Answer>("bank/rules", { do: name, at, ok, token }));
  return (
    <>
      <div className="ph"><h1>Transaction Rules</h1><div className="grow" />{d.can && <button type="button" className="btn main" onClick={() => ruleWindow(here, d, {})}><Ic n="plus" />New Rule</button>}<button type="button" className="ib" aria-label="Close" onClick={() => go(back ? `banking/${back}` : "banking")}><Ic n="x" /></button></div>
      <p className="note" style={{ padding: "12px 20px 0" }}>The first rule that fits is used. A rule of the firm works in the books of all clients.</p>
      {d.rows.length ? <div className="ofl"><table className="t"><thead><tr>{HEADS.map((c) => <th key={c}>{c}</th>)}<th /></tr></thead>
        <tbody>{d.rows.map((r, n) => <tr key={r.at}>{r.v.map((x, i) => <td key={i}>{i ? x : <b style={{ fontWeight: 500 }}>{x}</b>}</td>)}<td>{d.can && <span style={{ display: "flex", alignItems: "center" }}><button type="button" className="btn link" onClick={() => ruleWindow(here, d, { ...r.rule, at: r.at })}>Edit</button><button type="button" className="ib" aria-label={`${r.v[0]}, up`} title="Up" disabled={!n || d.rows[n - 1].at[0] !== r.at[0]} onClick={() => run("Up", r.at)}><span style={{ display: "flex", transform: "rotate(180deg)" }}><Ic n="down" /></span></button><button type="button" className="ib" aria-label={`${r.v[0]}, down`} title="Down" disabled={n === d.rows.length - 1 || d.rows[n + 1].at[0] !== r.at[0]} onClick={() => run("Down", r.at)}><Ic n="down" /></button><button type="button" className="btn link" onClick={() => run("Delete", r.at)}>Delete</button></span>}</td></tr>)}</tbody></table></div>
        : <Empty t="No rules yet" p="A rule fills the category of a bank line by the words in it." />}
    </>
  );
}

async function ruleFrom(here: Here, l: PanelData, v: V) {
  try {
    const d = await here.api.get<RulesData>("bank/rules"), w = l.text.split(/\s+/).filter((x) => !/\d/.test(x)).slice(0, 3).join(" ");
    ruleWindow(here, d, { name: w, apply: d.lists.ruleApply[l.in ? 0 : 1], crit: [[d.lists.ruleField[1], "contains", w]], as: String(v.cat ?? ""), acc: String(v.acc ?? ""), party: String(v.party ?? ""), gst: (v.gst as string) ?? "", tds: String(v.tds ?? ""), what: String(v.what ?? "") });
  } catch (x) { toast(why(x), true); }
}

const CASH = /Transfer|Deposit From|Card Payment/, WITH_PARTY = /Customer|Retainer|Vendor/;
function ruleWindow(here: Here, d: RulesData, start: Partial<Rule>) {
  const L = d.lists, [amount] = [L.ruleField.at(-1)!];
  const Body = () => {
    const [v, setV] = useState<Rule>({ name: "", apply: L.ruleApply[1], match: 0, crit: [[L.ruleField[1], "contains", ""]], as: "Expense", acc: "", party: "", gst: "", tds: "", mode: "", ref: "", text: "", what: "", auto: 0, firm: 0, ...start }), [n, setN] = useState<Record<string, string>>({});
    const now = useRef(v), put = (x: Partial<Rule>) => { now.current = { ...now.current, ...x }; setV(now.current); };
    const inn = v.apply === L.ruleApply[0], cats = inn ? L.moneyIn : L.moneyOut;
    // names of what is stored as a key
    useEffect(() => { void (async () => { const out: Record<string, string> = {}; for (const [k, kind, of] of [["acc", "account", "all"], ["party", "party", "any"], ["tds", "list", "tds"]] as const) if (v[k]) { const got = await here.api.pick(kind, of); out[k] = got.items.find((x) => x[0] === v[k])?.[1] ?? ""; } setN(out); })().catch(() => undefined); }, []); // eslint-disable-line react-hooks/exhaustive-deps
    const row = (l: string, c: ReactNode, must = false) => <div className={`f ${must ? "must" : ""}`}><label>{l}{must ? "*" : ""}</label><div>{c}</div></div>;
    const crit = (i: number, x: Partial<[string, string, string]>) => put({ crit: now.current.crit.map((c, k) => (k === i ? (Object.assign([...c], x) as [string, string, string]) : c)) });
    const save = () => { (document.activeElement as HTMLElement | null)?.blur(); setTimeout(() => perform(here, async (_, ok, token) => { const a = await here.api.post<Answer>("bank/rules", { do: "Save", v: now.current, ok, token }); closeWin(id); return a; })); };
    return (
      <form onSubmit={(ev) => { ev.preventDefault(); save(); }}>
        {row("Rule Name", <TextIn label="Rule Name" v={v.name} take={(x) => put({ name: x })} auto />, true)}
        {row("Apply To", <div className="seg">{L.ruleApply.map((x) => <label key={x}><input type="radio" name="apply" checked={v.apply === x} onChange={() => put({ apply: x, as: x === L.ruleApply[0] ? L.moneyIn[0] : L.moneyOut[0], party: "", tds: "" })} />{x}</label>)}</div>, true)}
        {row("Categorise the transactions when", <div className="seg">{L.ruleMatch.map((x, i) => <label key={x}><input type="radio" name="match" checked={!!v.match === !!i} onChange={() => put({ match: i })} />{x}</label>)}</div>, true)}
        {v.crit.map((c, i) => { const conds = c[0] === amount ? L.ruleAmount : L.ruleText; return <div key={i} style={{ display: "grid", gridTemplateColumns: "150px 190px 1fr 30px", gap: 8, marginBottom: 8 }}>
          <Pick label={`Field ${i + 1}`} text={c[0]} v={c[0]} opts={plainOpts(L.ruleField)} take={(x) => x && crit(i, { 0: x, 1: (x === amount) === (c[0] === amount) ? c[1] : (x === amount ? L.ruleAmount[0] : "contains") } as never)} />
          <Pick label={`Condition ${i + 1}`} text={c[1]} v={c[1]} opts={plainOpts(conds)} take={(x) => x && crit(i, { 1: x } as never)} />
          {c[1] === "is empty" ? <span /> : <TextIn num={c[0] === amount} label={`Value ${i + 1}`} ph="Value" v={String(c[2] ?? "")} take={(x) => crit(i, { 2: x } as never)} />}
          <button type="button" className="ib" aria-label={`Remove criterion ${i + 1}`} disabled={v.crit.length < 2} onClick={() => put({ crit: v.crit.filter((_, k) => k !== i) })}><Ic n="x" /></button></div>; })}
        <button type="button" className="btn link" style={{ marginBottom: 10 }} onClick={() => put({ crit: [...v.crit, [L.ruleField[1], "contains", ""]] })}>+ Add Criterion</button>
        {row("Record As", <Pick label="Record As" text={v.as} v={v.as} opts={plainOpts(cats)} take={(x) => x && put({ as: x, party: "", acc: CASH.test(x) !== CASH.test(v.as) ? "" : v.acc })} />, true)}
        {/^Tax Payment/.test(v.as) ? row("Tax", <Pick label="Tax" text={v.what || L.taxPay[0]} v={v.what} opts={plainOpts(L.taxPay)} take={(x) => put({ what: x })} />, true)
          : !WITH_PARTY.test(v.as) && row("Account", <Pick label="Account" text={n.acc ?? ""} v={v.acc} load={source(here, "account", CASH.test(v.as) ? "bank" : v.as === "Expense" ? "expense" : "all")} take={(x, o) => { put({ acc: x }); setN({ ...n, acc: o[1] }); }} />, CASH.test(v.as) || v.as === "Expense")}
        {(WITH_PARTY.test(v.as) || v.as === "Expense") && row("Party", <Pick label="Party" text={v.party ? n.party ?? "" : ""} v={v.party} load={source(here, "party", inn ? "customer" : "vendor")} take={(x, o) => { put({ party: x }); setN({ ...n, party: o[1] }); }} />, WITH_PARTY.test(v.as))}
        {v.as === "Expense" && <>{row("Tax", <Pick label="Tax rate" ph="No tax" text={v.gst !== "" && v.gst != null ? `GST${v.gst}` : ""} v={String(v.gst ?? "")} load={source(here, "tax", "")} take={(x) => put({ gst: x })} />)}{row("TDS", <Pick label="TDS" ph="No TDS" text={v.tds ? n.tds ?? v.tds : ""} v={v.tds} load={source(here, "list", "tds")} take={(x, o) => { put({ tds: x }); setN({ ...n, tds: o[1] }); }} />)}</>}
        {WITH_PARTY.test(v.as) && L.mode && row("Payment Mode", <Pick label="Payment Mode" ph="Found from the text" text={v.mode} v={v.mode} opts={plainOpts(L.mode)} take={(x) => put({ mode: x })} />)}
        {row("Reference Number", <TextIn label="Reference Number" ph="Empty: the value from the bank statement" v={v.ref} take={(x) => put({ ref: x })} />)}
        {row("Description", <TextIn label="Description" ph="Empty: the text of the bank" v={v.text} take={(x) => put({ text: x })} />)}
        {row("Add Transactions in This Rule To", <div className="seg">{L.ruleAdd.map((x, i) => <label key={x} title={i && !d.auto ? "Only the Partner may switch this on" : undefined}><input type="radio" name="add" disabled={!!i && !d.auto} checked={!!v.auto === !!i} onChange={() => put({ auto: i })} />{x}</label>)}</div>, true)}
        <p className="note">Recognized: the line is filled and a person confirms it. Categorised: the line is booked at once when the statement comes.</p>
        {d.firm && <label className="tick"><input type="checkbox" checked={!!v.firm} onChange={(ev) => put({ firm: ev.target.checked ? 1 : 0 })} />Use this rule for all clients of the firm</label>}
        <div style={{ display: "flex", gap: 9, marginTop: 14 }}><button className="btn main">Save</button><button type="button" className="btn" onClick={() => closeWin(id)}>Cancel</button></div>
      </form>
    );
  };
  const id: number = openWin(start.at ? "Edit Rule" : "New Rule", <Body />, { w: 680 });
}

// ------------------------------------------------ import of a statement
interface Mapped { batch: number; file: string; head: string[]; first: string[]; n: number; at: Record<string, number>; fields: [string, boolean][]; how: string; dec: string; dates: string[]; decimals: string[]; bank: string; same: boolean; kept: boolean }
interface Previewed { ready: number; old: number; bad: number; notes: [string, string][]; rows: { state: string; v: string[] }[] }
const CHIP: Record<string, string> = { ok: "g", old: "a", bad: "r" };
function Import({ here, at }: { here: Here; at: string }) {
  const { api, client, go } = here, q = useQuery({ queryKey: ["ac", client, "bank", at, "Overview", "", false, 1, ""], queryFn: () => api.get<Head>(`bank/${e(at)}`, { part: "Overview" }) }), d = q.data;
  const [step, setStep] = useState(0), [file, setFile] = useState<File | null>(null), [o, setO] = useState<Record<string, string>>({}), [m, setM] = useState<Mapped | null>(null), [p, setP] = useState<Previewed | null>(null), [keep, setKeep] = useState(true), [busy, setBusy] = useState(false), [over, setOver] = useState(false);
  if (q.error) return <Empty t="This account cannot be shown" p={why(q.error)} />;
  if (!d) return <Busy on />;
  const url = `bank/${e(at)}/statement`;
  const wait = async (f: () => Promise<void>) => { setBusy(true); try { await f(); } catch (x) { toast(why(x), true); } finally { setBusy(false); } };
  const read = (demo = false) => wait(async () => {
    const f = new FormData();
    f.append("do", "read");
    if (demo) f.append("demo", "1"); else if (file) f.append("file", file);
    Object.entries(o).forEach(([k, x]) => f.append(k, x));
    setM(await http.upload<Mapped>(`${api.at}/${url}`, f));
    setP(null); setStep(1);
  });
  const look = () => wait(async () => { setP(await api.post<Previewed>(url, { do: "preview", batch: m!.batch, at: m!.at, how: m!.how, dec: m!.dec, keep })); setStep(2); });
  const take = () => { setBusy(true); void perform(here, (_, ok, token) => api.post<Answer>(url, { do: "take", batch: m!.batch, ok, token })).finally(() => setBusy(false)); };
  const row = (l: string, c: ReactNode, must = false) => <div className={`f ${must ? "must" : ""}`} style={{ marginBottom: 9 }}><label>{l}{must ? "*" : ""}</label><div>{c}</div></div>;
  return (
    <>
      <div className="ph"><h1>Import Statement: {d.name}</h1><div className="grow" /><button type="button" className="ib" aria-label="Close" onClick={() => go(`banking/${at}`)}><Ic n="x" /></button></div>
      <Busy on={busy} />
      <div className="pad" style={{ maxWidth: 940, margin: "auto" }}>
        <div className="steps">{["Configure", "Map Fields", "Preview"].map((s, i) => <span key={s} className={i === step ? "on" : ""} aria-current={i === step ? "step" : undefined}><i>{i + 1}</i>{s}</span>)}</div>
        {step === 0 && <form onSubmit={(ev) => { ev.preventDefault(); if (!file) { toast("Choose the statement file", true); return; } void read(); }}>
          {row("Bank Account", <Pick label="Bank Account" text={d.name} v={at} opts={d.others.map((x) => [x[0], x[1]])} take={(x) => x && go(`banking/${x}/import`)} />, true)}
          {row("Statement file", <div className={`drop ${over ? "on" : ""}`} onDragOver={(ev) => { ev.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={(ev) => { ev.preventDefault(); setOver(false); const f = ev.dataTransfer.files[0]; if (f) setFile(f); }}><button type="button" className="btn" onClick={() => choose(false, (f) => setFile(f[0]), ".csv,.tsv,.txt,.xls,.xlsx,.ofx,.qfx,.qif,.xml,.pdf")}><Ic n="up" />Choose File</button> <b style={{ fontWeight: 500 }}>{file?.name ?? "or drop it here"}</b><small>CSV, TSV, XLS, XLSX, OFX, QIF, CAMT.053 or PDF with text. At most 5 MB.</small></div>, true)}
          {row("Password of the file", <><input className="in" type="password" autoComplete="new-password" aria-label="Password of the file" placeholder="only when the PDF or XLSX is protected" value={o.password ?? ""} onChange={(ev) => setO({ ...o, password: ev.target.value })} /><small>Used once to open the file, not stored</small></>)}
          {row("Character Encoding", <Pick label="Character Encoding" ph="Found by itself" text={o.code ?? ""} v={o.code ?? ""} opts={[["", "Found by itself"], ...plainOpts(d.codes)!]} take={(x) => setO({ ...o, code: x })} />)}
          {row("File Delimiter", <Pick label="File Delimiter" ph="Found by itself" text={o.sep ?? ""} v={o.sep ?? ""} opts={[["", "Found by itself"], ...plainOpts(d.seps)!]} take={(x) => setO({ ...o, sep: x })} />)}
          <br /><button className="btn main" disabled={busy || !file || !d.can.c}>Next</button> {d.demo && at === d.others[0]?.[0] && <button type="button" className="btn" disabled={busy || !d.can.c} onClick={() => read(true)}>Use the demo statement of January</button>}
        </form>}
        {step === 1 && m && <>
          <p style={{ marginTop: 0 }}>{m.file}: <span className="green">{m.n} lines read</span>{m.bank && `, it looks like a statement of ${m.bank}`}</p>
          {m.same && <div className="warn" style={{ margin: "0 0 10px" }}>This file was imported before. Lines that are there already are skipped.</div>}
          {m.kept && <div className="warn ok" style={{ margin: "0 0 10px" }}>The choices of the last import of this bank are filled in.</div>}
          <table className="t tight"><thead><tr><th>CA Mitra field</th><th>Column of the file</th><th>First line</th></tr></thead><tbody>{m.fields.map(([f, must]) => { const i = m.at[f]; return <tr key={f}><td>{f}{must && <span className="red">*</span>}</td><td style={{ width: 300 }}><Pick label={f} text={i >= 0 ? m.head[i] || `Column ${i + 1}` : ""} v={String(i)} opts={[["-1", "Select"], ...m.head.map((h, k) => [String(k), h || `Column ${k + 1}`] as [string, string])]} take={(x) => setM({ ...m, at: { ...m.at, [f]: x === "" ? -1 : +x } })} /></td><td>{i >= 0 ? m.first[i] : ""}</td></tr>; })}</tbody></table><br />
          {row("Date format", <Pick label="Date format" text={m.how} v={m.how} opts={plainOpts(m.dates)} take={(x) => x && setM({ ...m, how: x })} />)}
          {row("Decimal format", <Pick label="Decimal format" text={m.dec} v={m.dec} opts={plainOpts(m.decimals)} take={(x) => x && setM({ ...m, dec: x })} />)}
          <label className="tick"><input type="checkbox" checked={keep} onChange={(ev) => setKeep(ev.target.checked)} />Save these selections for use during future imports of this bank</label><br />
          <button type="button" className="btn" onClick={() => setStep(0)}>Previous</button> <button type="button" className="btn main" disabled={busy} onClick={look}>Next</button>
        </>}
        {step === 2 && p && <>
          <div className="warn ok" style={{ margin: "0 0 8px" }}>{p.ready} {p.ready === 1 ? "line is" : "lines are"} ready to import</div>
          {p.old > 0 && <div className="warn" style={{ margin: "0 0 8px" }}>{p.old} {p.old === 1 ? "line is" : "lines are"} already imported and will be skipped</div>}
          {p.bad > 0 && <div className="warn bad" style={{ margin: "0 0 8px" }}>{p.bad} {p.bad === 1 ? "line" : "lines"} cannot be read and will not be imported. They are marked below.</div>}
          {p.notes.map(([t, x]) => <div key={x} className={`warn ${t}`} style={{ margin: "0 0 8px" }}>{x}</div>)}
          <div className="ofl"><table className="t tight"><thead><tr><th>Date</th><th>Description</th><th>Reference</th><th className="r">Withdrawals</th><th className="r">Deposits</th><th /></tr></thead><tbody>{p.rows.map((r, n) => <tr key={n}>{r.v.map((x, i) => <td key={i} className={i === 3 || i === 4 ? "r" : ""}>{i === 5 ? <span className={`chip ${CHIP[r.state]}`}>{x}</span> : x}</td>)}</tr>)}</tbody></table></div><br />
          <button type="button" className="btn" onClick={() => setStep(1)}>Previous</button> <button type="button" className="btn main" disabled={busy || !p.ready} onClick={take}>Import</button>
        </>}
      </div>
    </>
  );
}

export async function payoutFile(here: Here, at: string, file: File) {
  const form = new FormData();
  form.append("file", file);
  try {
    const first = await http.upload<Answer>(`${here.api.at}/bank/${e(at)}/payout`, form);
    let batch = first.win?.do.split(":")[1], given = true;
    await perform(here, async (v, ok, token) => { if (given && !v) { given = false; return first; } const a = await here.api.post<Answer>(`bank/${e(at)}/payout`, { v: { ...v, batch }, ok, token }); batch = a.win?.do.split(":")[1] ?? batch; return a; });
  } catch (x) { toast(why(x), true); }
}
function payout(here: Here, at: string) { choose(false, (f) => void payoutFile(here, at, f[0]), ".csv,.tsv,.xls,.xlsx"); }

// ------------------------------------------------ reconcile
interface RecRow { id: string; bank: boolean; v: string[]; small: string; n: string }
interface Rec { name: string; start: string; fixed: boolean; end: string; close: string; op: string; un: number; ticks: string[]; rows: RecRow[]; opn: string; closen: string; paper: [string, string] | null; can: boolean }
function Reconcile({ here, at }: { here: Here; at: string }) {
  const { api, client, go } = here, url = `bank/${e(at)}/reconcile`;
  const q = useQuery({ queryKey: ["ac", client, "bank", at, "reconcile"], queryFn: () => api.get<Rec>(url), staleTime: 0 }), [d, setD] = useState<Rec | null>(null), [on, setOn] = useState<Set<string>>(new Set()), [busy, setBusy] = useState(false), close = useRef("");
  const put = (x: Rec) => { setD(x); setOn(new Set(x.ticks)); close.current = x.close; };
  useEffect(() => { if (q.data) put(q.data); }, [q.data]);
  if (q.error) return <Empty t="This account cannot be reconciled" p={why(q.error)} />;
  if (!d) return <Busy on />;
  const show = async (v: V) => { setBusy(true); try { put(await api.post<Rec>(url, { do: "show", v: { from: d.start, to: d.end, ...v } })); } catch (x) { toast(why(x), true); } finally { setBusy(false); } };
  const got = paise(d.opn) + d.rows.reduce((a, r) => a + (on.has(r.id) ? paise(r.n) : 0), 0), closing = paise(close.current), diff = closing - got;
  const save = (name: string) => perform(here, (_, ok, token) => api.post<Answer>(url, { do: name, v: { from: d.start, to: d.end, close: close.current, ticks: [...on] }, ok, token }));
  const tick = (id: string, x: boolean) => setOn((o) => { const n = new Set(o); if (x) n.add(id); else n.delete(id); return n; });
  return (
    <>
      <div className="ph"><h1>Reconcile: {d.name}</h1><div className="grow" /><button type="button" className="ib" aria-label="Close" onClick={() => go(`banking/${at}`)}><Ic n="x" /></button></div>
      <Busy on={busy} />
      <div className="sec"><div style={{ display: "flex", gap: 26, flexWrap: "wrap", alignItems: "end" }}>
        <div><small>Start Date*</small><br />{d.fixed ? <b>{dmy(d.start)}</b> : <div style={{ width: 130 }}><DateIn label="Start Date" today={here.frame.today} v={d.start} take={(x) => x && show({ from: x })} /></div>}</div>
        <div><small>End Date*</small><br /><div style={{ width: 130 }}><DateIn label="End Date" today={here.frame.today} v={d.end} take={(x) => x && show({ to: x })} /></div></div>
        <div><small>Closing Balance of the bank statement*</small><br /><div style={{ width: 160 }}><TextIn num cls="r" label="Closing Balance" v={d.close} take={(x) => { close.current = x; setD({ ...d, close: x }); }} /></div></div>
        <div><small>Opening Balance</small><br /><b>{d.op}</b></div>
        {d.paper ? <span className="chip n"><Ic n="clip" s={12} /> {d.paper[1]}</span> : null}
        <button type="button" className="btn sm" disabled={!d.can} onClick={() => choose(false, (f) => sendFiles(here, f, "reconcile", at).then(({ files: x, twice }) => { if (!x.length) { toast(twice[0], true); return; } toast("The statement is attached"); setD((o) => o && { ...o, paper: [x[0].key, x[0].name] }); }, (x) => toast(why(x), true)))}><Ic n="clip" />Attach Statement</button></div></div>
      {d.un > 0 && <div className="warn">{d.un} {d.un === 1 ? "line" : "lines"} of the bank {d.un === 1 ? "is" : "are"} not booked yet. Book them first, then the difference goes to zero. <a role="link" tabIndex={0} onClick={() => go(`banking/${at}?part=Uncategorized Transactions`)} onKeyDown={enter(() => go(`banking/${at}`))}>Open them</a></div>}
      <div className="ofl" style={{ paddingBottom: 90 }}><table className="t tight"><thead><tr><th className="ck"><input type="checkbox" aria-label="Select all" checked={d.rows.length > 0 && on.size === d.rows.length} onChange={(ev) => setOn(new Set(ev.target.checked ? d.rows.map((r) => r.id) : []))} /></th><th>Date</th><th>Transaction Details</th><th>Reference#</th><th className="r">Deposits</th><th className="r">Withdrawals</th></tr></thead>
        <tbody>{d.rows.map((r) => <tr key={r.id}><td className="ck"><input type="checkbox" aria-label={`Cleared, ${r.v[1]}`} checked={on.has(r.id)} onChange={(ev) => tick(r.id, ev.target.checked)} /></td>{r.v.map((x, n) => <td key={n} className={n > 2 ? "r" : ""}>{x}{n === 1 && <><br /><small>{r.small}</small></>}</td>)}</tr>)}</tbody></table>{!d.rows.length && <p className="grey" style={{ padding: "0 20px" }}>No entry in this time.</p>}</div>
      <div className="foot"><button type="button" className="btn main" disabled={diff !== 0 || !d.can} onClick={() => save("Reconcile")}>Reconcile</button><button type="button" className="btn" disabled={!d.can} onClick={() => save("Save and Reconcile Later")}>Save and Reconcile Later</button><button type="button" className="btn" onClick={() => go(`reports/brs?acc=${at}&to=${d.end}`)}>Bank Reconciliation Statement</button><span className="grow" /><span>Closing Balance <b>{fm(closing)}</b></span><span>Cleared Amount <b>{fm(got)}</b></span><span>Difference <b className={diff ? "red" : "green"}>{fm(diff)}</b></span></div>
    </>
  );
}

function History({ here, at }: { here: Here; at: string }) {
  const { api, client, go } = here, url = `bank/${e(at)}/history`;
  const q = useQuery({ queryKey: ["ac", client, "bank", at, "history"], queryFn: () => api.get<{ name: string; rows: { id: number; v: string[]; undo: boolean; view: boolean }[] }>(url) }), d = q.data;
  if (q.error) return <Empty t="The history cannot be shown" p={why(q.error)} />;
  if (!d) return <Busy on />;
  const view = async (id: number) => {
    try {
      const x = await api.get<{ title: string; facts: [string, string][]; rows: { v: string[] }[] }>(url, { one: id });
      openWin(x.title, <><dl className="facts" style={{ marginBottom: 12 }}>{x.facts.map(([t, y]) => [<dt key={t}>{t}</dt>, <dd key={`${t}|`}>{y}</dd>])}</dl><div className="ofl" style={{ maxHeight: 380, overflow: "auto" }}><table className="t tight"><thead><tr><th>Date</th><th>Transaction Details</th><th>Reference#</th><th className="r">Deposits</th><th className="r">Withdrawals</th></tr></thead><tbody>{x.rows.map((r, n) => <tr key={n}>{r.v.map((y, i) => <td key={i} className={i > 2 ? "r" : ""}>{y}</td>)}</tr>)}</tbody></table></div></>, { w: 860 });
    } catch (x) { toast(why(x), true); }
  };
  return (
    <>
      <div className="ph"><h1>Reconciliation History: {d.name}</h1><div className="grow" /><button type="button" className="btn main" onClick={() => go(`banking/${at}/reconcile`)}>Reconcile Account</button><button type="button" className="ib" aria-label="Close" onClick={() => go(`banking/${at}`)}><Ic n="x" /></button></div>
      {d.rows.length ? <div className="ofl"><table className="t"><thead><tr><th>Reconciled Date</th><th>Reconciliation Period</th><th className="r">Closing Balance</th><th>Status</th><th /></tr></thead><tbody>{d.rows.map((r) => <tr key={r.id}>{r.v.map((x, n) => <td key={n} className={n === 2 ? "r" : ""}>{n === 3 ? <St t={x} /> : x}</td>)}<td className="nw">{r.view && <button type="button" className="btn link" onClick={() => view(r.id)}>View</button>}{r.undo && <button type="button" className="btn link" onClick={() => perform(here, (_, ok, token) => api.post<Answer>(url, { id: r.id, ok, token }))}>Undo Reconciliation</button>}{r.v[3] === "Saved" && <button type="button" className="btn link" onClick={() => go(`banking/${at}/reconcile`)}>Go on</button>}</td></tr>)}</tbody></table></div>
        : <Empty t="Not reconciled yet" p="Book the lines of the bank, then reconcile up to the end of a month." />}
    </>
  );
}
