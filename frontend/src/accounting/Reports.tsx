// The report centre and the page of one report. What was chosen stands in the address, so a report can be opened again, kept and gone back to.
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { openForm } from "../api";
import type { PageProps } from "./Books";
import { useHere, type Answer, type Cell, type Here } from "./api";
import { perform, plainOpts, printNode } from "./run";
import { Busy, CellView, closeWin, DateIn, Empty, Ic, openWin, Pick, pop, TextIn, toast, why } from "./ui";

interface Centre { n: number; fav: [string, string][]; groups: [string, [string, string][]][]; scheduled: string[][] }
interface Filter { f: string; c: string; v: string }
interface Choice { per: string; from: string; to: string; cmp: string; n: string; diff: string; ytd: string; basis: string; cc: string; show: string; group: string; cols: string[]; filters: Filter[]; join: string; acc: string; item: string; party: string }
interface Side { head: string; total: string; rows: { t: string; v: string; c: string; go: string }[] }
export interface ReportData {
  key: string; name: string; group: string; client: string; head: string; fav: boolean; button: string; periods: string[]; o: Choice; cols: { c: string; r: boolean }[]; rows: { v: Cell[]; c: string; i: number; go: string }[]; n: number; pg: number; pages: number;
  note: string; red: string; pick: { key: "acc" | "item"; label: string; v: string; items: [string, string][] } | null; sides: { title: string; sides: Side[] }[] | null; export: boolean;
  can: { cmp: string[]; basis: string[]; cc: string[]; show: string[]; group: string[]; filter: string[]; conditions: string[]; cols: string[]; period: boolean };
}

export default function Reports({ path, query, here }: PageProps) {
  return path[0] ? <One key={path[0]} id={path[0]} query={query} here={here} /> : <All here={here} />;
}

// ------------------------------------------------ all reports
let sought = "";
function All({ here }: { here: Here }) {
  const [t, setT] = useState(sought), q = useQuery({ queryKey: ["ac", here.client, "reports"], queryFn: () => here.api.get<Centre>("reports") });
  const fav = new Set(q.data?.fav.map((r) => r[1])), fits = (r: [string, string]) => r[0].toLowerCase().includes(t.trim().toLowerCase());
  const run = (key: string, what: string, v?: unknown) => perform(here, (x, ok, token) => here.api.post<Answer>(`reports/${key}/do`, { do: what, v: v ?? x, ok, token }));
  if (q.error) return <Empty t="The reports cannot be shown" p={why(q.error)} />;
  const groups = (q.data ? [["Favourites", q.data.fav] as [string, [string, string][]], ...q.data.groups] : []).map(([g, l]) => [g, l.filter(fits)] as const).filter(([, l]) => l.length);
  return (
    <>
      <div className="ph"><h1>Reports</h1><div className="find" style={{ maxWidth: 300 }}><input placeholder="Search reports" aria-label="Search reports" value={t} autoFocus onChange={(e) => { sought = e.target.value; setT(e.target.value); }} onKeyDown={(e) => { const one = groups[0]?.[1][0]; if (e.key === "Enter" && t.trim() && one) here.go(`reports/${one[1]}`); }} /></div><div className="grow" />{q.data && <span className="grey">{q.data.n} reports</span>}</div>
      <Busy on={q.isLoading} />
      <div className="pad">
        {q.data && !groups.length && <Empty t="No report has this name" p="Search for another word." />}
        <div className="rc">{groups.map(([g, l]) => <section key={g}><h2>{g}</h2>{l.map(([name, key]) => <div key={key} className="rl"><button type="button" onClick={() => here.go(`reports/${key}`)}>{name}</button>
          <button type="button" className={`star ${fav.has(key) ? "on" : ""}`} aria-pressed={fav.has(key)} aria-label={`Favourite: ${name}`} title={fav.has(key) ? "Take out of the favourites" : "Add to favourites"} onClick={() => run(key, "fav")}><Ic n="star" /></button></div>)}</section>)}</div>
        {!!q.data?.scheduled.length && !t && <section><h2>Scheduled Reports</h2><div className="ofl"><table className="t"><thead><tr><th>Report</th><th>Frequency</th><th>Next on</th><th>Recipients</th><th /></tr></thead><tbody>{q.data.scheduled.map(([key, name, freq, on, to, , rep]) => <tr key={key}><td><a onClick={() => here.go(`reports/${rep}`)}>{name}</a></td><td>{freq}</td><td>{on}</td><td>{to}</td><td className="r"><button type="button" className="btn sm" onClick={() => run(rep, "unschedule", { id: key })}>Stop</button></td></tr>)}</tbody></table></div></section>}
      </div>
    </>
  );
}

// ------------------------------------------------ one report
const USUAL: Partial<Choice> = { cmp: "None", n: "1", basis: "Accrual", join: "AND", show: "Accounts without zero" };
/** Only what is not as usual stands in the address. */
function address(o: Partial<Choice>, pg = 0) {
  const p = new URLSearchParams();
  (Object.entries(o) as [keyof Choice, unknown][]).forEach(([k, v]) => {
    if (((k === "from" || k === "to") && o.per !== "Custom") || v === "" || v == null || v === USUAL[k] || (Array.isArray(v) && !v.length)) return;
    p.set(k, typeof v === "string" ? v : JSON.stringify(v));
  });
  if (pg) p.set("pg", String(pg));
  return p.toString();
}

function One({ id, query, here }: { id: string; query: Record<string, string>; here: Here }) {
  const q = useQuery({ queryKey: ["ac", here.client, "report", id, query], queryFn: () => here.api.get<ReportData>(`reports/${id}`, query), placeholderData: keepPreviousData, retry: false }), d = q.data;
  const busy = useRef(false);
  if (q.error && !q.isFetching) return <Empty t="This report cannot be shown" p={why(q.error)}><button type="button" className="btn" onClick={() => here.go("reports")}>All reports</button></Empty>;
  if (!d) return <Busy on />;
  const to = (x: Partial<Choice>, pg = 0) => here.go(`reports/${id}?${address({ ...d.o, ...x }, pg)}`);
  const run = (what: string) => perform(here, (v, ok, token) => here.api.post<Answer>(`reports/${id}/do`, { do: what, v, ok, token, o: d.o }));
  const file = async (as: string) => {
    if (busy.current) return;
    busy.current = true; toast("The file is being made");
    const f = new FormData();
    f.append("o", JSON.stringify({ o: d.o, as }));
    try { await openForm(`/accounting/${here.client}/reports/${id}/export`, f); toast("The file is made"); } catch (e) { toast(why(e), true); }
    busy.current = false;
  };
  const print = async () => {
    try {
      const rest = await Promise.all(Array.from({ length: d.pages }, (_, n) => (n === d.pg ? d : here.api.get<ReportData>(`reports/${id}`, { ...query, pg: n }))));
      printNode(<div className="rep"><Body d={{ ...d, rows: rest.flatMap((x) => x.rows), pages: 1 }} /></div>, `${d.client} ${d.name}`);
    } catch (e) { toast(why(e), true); }
  };
  const days = () => { const w: number = openWin("Custom period", <Days o={d.o} here={here} done={(x) => { closeWin(w); if (x) to(x); }} />, { w: 440 }); };
  return (
    <>
      <div className="ph rp">
        <button type="button" className="ib" aria-label="All reports" title="All reports" onClick={() => here.go("reports")}><Ic n="menu" /></button>
        <div><small>{d.group}</small><h1>{d.name}</h1></div>
        <button type="button" className={`ib star ${d.fav ? "on" : ""}`} aria-pressed={d.fav} aria-label="Favourite" title={d.fav ? "Take out of the favourites" : "Add to favourites"} onClick={() => run("fav")}><Ic n="star" /></button>
        <div className="grow" />
        {d.can.period && <button type="button" className="btn" aria-haspopup="menu" onClick={(e) => pop(e.currentTarget, d.periods.map((x) => ({ text: x, on: x === d.o.per, do: () => (x === "Custom" ? days() : to({ per: x })) })), { right: true })}><Ic n="cal" />{d.button} <Ic n="down" /></button>}
        {d.can.cmp.length > 0 && <button type="button" className="btn" aria-haspopup="menu" onClick={(e) => pop(e.currentTarget, d.can.cmp.map((x) => ({ text: x, on: x === d.o.cmp, do: () => to({ cmp: x }) })), { right: true })}>Compare With <Ic n="down" /></button>}
        <button type="button" className="btn" onClick={() => { const w: number = openWin("Customize Report", <Customize d={d} here={here} done={(x) => { closeWin(w); if (x) to(x); }} />, { w: 700 }); }}>Customize Report</button>
        {d.export && <><button type="button" className="btn" onClick={() => run("schedule")}>Schedule Report</button><button type="button" className="btn" onClick={() => run("share")}>Share</button></>}
        <button type="button" className="btn" aria-label="Print" title="Print" onClick={print}><Ic n="print" /></button>
        {d.export && <button type="button" className="btn" aria-haspopup="menu" onClick={(e) => pop(e.currentTarget, ["PDF", "XLS", "XLSX", "CSV"].map((x) => ({ text: x, do: () => file(x) })), { right: true })}>Export As <Ic n="down" /></button>}
      </div>
      <Busy on={q.isFetching} />
      {d.pick && <div className="tools"><span className="grey">{d.pick.label}</span><div style={{ width: 320 }}><Pick label={d.pick.label} text={d.pick.items.find((x) => x[0] === d.pick!.v)?.[1] ?? ""} v={d.pick.v} opts={d.pick.items} take={(x) => to({ [d.pick!.key]: x })} /></div></div>}
      <div className="pad"><div className="rep"><Body d={d} page={(n) => to({}, n)} /></div></div>
    </>
  );
}

/** The report itself: on the page, on paper and behind a link. */
export function Body({ d, page, bare }: { d: ReportData; page?: (n: number) => void; bare?: boolean }) {
  const { go } = useHere();
  return (
    <>
      {!bare && <div className="rh">{d.client}<h2>{d.name}</h2><span className="grey">{d.head}</span></div>}
      {d.red && <p className="warn" role="alert">{d.red}</p>}
      {d.sides ? d.sides.map((t, n) => <div key={n} style={{ marginBottom: 16 }}>{t.title && <h3 style={{ textAlign: "center", margin: "0 0 6px" }}>{t.title}</h3>}<div className="tform">{t.sides.map((s, m) => <div key={m}><table className="t tight"><thead><tr><th>{d.cols[m * 2]?.c ?? s.head}</th><th className="r">{d.cols[m * 2 + 1]?.c ?? "Amount"}</th></tr></thead>
        <tbody>{s.rows.map((r, k) => <tr key={k} className={r.c === "head" ? "grp" : r.c || undefined}><td>{r.go ? <a onClick={() => go(r.go)}>{r.t}</a> : r.t || "\u00a0"}</td><td className="r">{r.v}</td></tr>)}</tbody><tfoot><tr className="big"><td>Total</td><td className="r">{s.total}</td></tr></tfoot></table></div>)}</div></div>)
        : d.rows.length ? <div className="ofl"><table className="t tight"><thead><tr>{d.cols.map((c) => <th key={c.c} className={c.r ? "r" : ""}>{c.c}</th>)}</tr></thead>
          <tbody>{d.rows.map((r, n) => <tr key={n} className={`${r.c} ${r.go ? "go" : ""}`} tabIndex={r.go ? 0 : undefined} onClick={r.go ? () => { if (!getSelection()?.toString()) go(r.go); } : undefined} onKeyDown={r.go ? (e) => { if (e.key === "Enter" && e.target === e.currentTarget) go(r.go); } : undefined}>{r.v.map((c, k) => <td key={k} className={`${d.cols[k]?.r ? "r" : ""} ${!k && r.i ? `i${r.i}` : ""}`}><CellView c={c} /></td>)}</tr>)}</tbody></table></div>
          : <Empty t="No data to display" p="There are no entries in this period." />}
      {page && d.pages > 1 && <div className="foot" style={{ position: "static", display: "flex", gap: 10, alignItems: "center", justifyContent: "flex-end", padding: "10px 0" }}><span className="grey">{d.n} lines, page {d.pg + 1} of {d.pages}</span><button type="button" className="btn sm" disabled={!d.pg} onClick={() => page(d.pg - 1)}>Back</button><button type="button" className="btn sm" disabled={d.pg + 1 >= d.pages} onClick={() => page(d.pg + 1)}>Next</button></div>}
      {d.note && <p className="note" style={{ whiteSpace: "pre-line" }}>{d.note}</p>}
    </>
  );
}

// ------------------------------------------------ windows
function Days({ o, here, done }: { o: Choice; here: Here; done: (x?: Partial<Choice>) => void }) {
  const [from, setFrom] = useState(o.from), [to, setTo] = useState(o.to);
  return (
    <form onSubmit={(e) => { e.preventDefault(); (document.activeElement as HTMLElement | null)?.blur(); setTimeout(() => { if (from > to) toast("The first day is after the last", true); else done({ per: "Custom", from, to }); }); }}>
      <div className="f"><label>From</label><div><DateIn label="From" v={from} take={setFrom} today={here.frame.today} /></div></div>
      <div className="f"><label>To</label><div><DateIn label="To" v={to} take={setTo} today={here.frame.today} /></div></div>
      <div style={{ display: "flex", gap: 9, marginTop: 14 }}><button className="btn main">Run Report</button><button type="button" className="btn" onClick={() => done()}>Cancel</button></div>
    </form>
  );
}

const TABS = ["General", "Show / Hide Columns", "Advanced Filters", "Reporting Tags"];
function Customize({ d, here, done }: { d: ReportData; here: Here; done: (x?: Partial<Choice>) => void }) {
  const [tab, setTab] = useState(0), [o, setO] = useState<Choice>({ ...d.o, filters: d.o.filters.length ? d.o.filters : d.can.filter.length ? [{ f: "", c: "is", v: "" }] : [] });
  const [cols, setCols] = useState<{ c: string; on: boolean }[]>(() => { const have = d.o.cols.filter((c) => d.can.cols.includes(c)); return have.length ? [...have.map((c) => ({ c, on: true })), ...d.can.cols.filter((c) => !have.includes(c)).map((c) => ({ c, on: false }))] : d.can.cols.map((c) => ({ c, on: true })); });
  const now = useRef(o), set = (x: Partial<Choice>) => { now.current = { ...now.current, ...x }; setO(now.current); };
  const list = (label: string, v: string, opts: string[], take: (v: string) => void, empty?: string) => <div className="f"><label>{label}</label><div><Pick label={label} text={v || empty || ""} v={v} opts={[...(empty ? [["", empty] as [string, string]] : []), ...(plainOpts(opts) ?? [])]} take={take} /></div></div>;
  const move = (n: number, by: number) => setCols((l) => { const x = [...l], [one] = x.splice(n, 1); x.splice(n + by, 0, one); return x; });
  const filter = (n: number, x: Partial<Filter>) => set({ filters: now.current.filters.map((f, k) => (k === n ? { ...f, ...x } : f)) });
  const go = () => {
    const x = now.current, on = cols.filter((c) => c.on).map((c) => c.c);
    if (d.can.cols.length && !on.length) { setTab(1); toast("Keep at least one column", true); return; }
    if (x.per === "Custom" && x.from > x.to) { setTab(0); toast("The first day is after the last", true); return; }
    done({ ...x, cols: on.join("|") === d.can.cols.join("|") ? [] : on, filters: x.filters.filter((f) => f.f && (f.v.trim() || f.c.endsWith("empty"))) });
  };
  return (
    <form onSubmit={(e) => { e.preventDefault(); (document.activeElement as HTMLElement | null)?.blur(); setTimeout(go); }}>
      <div className="tabs" role="tablist" style={{ padding: 0, marginBottom: 14 }}>{TABS.map((t, n) => <button key={t} type="button" role="tab" aria-selected={n === tab} className={n === tab ? "on" : ""} onClick={() => setTab(n)}>{t}</button>)}</div>
      <div style={{ minHeight: 300 }}>
        {tab === 0 && <>
          {d.can.period ? <>{list("Date Range", o.per, d.periods, (per) => set({ per }))}
            {o.per === "Custom" && <><div className="f"><label>From</label><div><DateIn label="From" v={o.from} take={(from) => set({ from })} today={here.frame.today} /></div></div><div className="f"><label>To</label><div><DateIn label="To" v={o.to} take={(to) => set({ to })} today={here.frame.today} /></div></div></>}
            <div className="f"><label /><div><label className="tick"><input type="checkbox" checked={!!o.ytd} onChange={(e) => set({ ytd: e.target.checked ? "1" : "" })} />Year To Date<small>From 1 April to the last day of the range.</small></label></div></div></> : <p className="note">This report has no period: it shows everything as it stands now.</p>}
          {d.can.basis.length > 0 && <div className="f"><label>Report Basis</label><div><div className="seg">{d.can.basis.map((b) => <label key={b}><input type="radio" name="basis" checked={o.basis === b} onChange={() => set({ basis: b })} />{b}</label>)}</div></div></div>}
          {d.can.cmp.length > 0 && <>{list("Compare With", o.cmp, d.can.cmp, (cmp) => set({ cmp }))}
            {/^Previous/.test(o.cmp) && <div className="f"><label>Number of periods</label><div style={{ width: 120 }}><TextIn num label="Number of periods" v={o.n} take={(n) => set({ n: String(Math.min(12, Math.max(1, +n || 1))) })} /></div></div>}
            {o.cmp !== "None" && <div className="f"><label /><div><label className="tick"><input type="checkbox" checked={!!o.diff} onChange={(e) => set({ diff: e.target.checked ? "1" : "" })} />Show the difference and the percent</label></div></div>}</>}
          {d.can.group.length > 0 && list("Group By", o.group, d.can.group, (group) => set({ group }), "None")}
          {d.can.show.length > 0 && list("Filter accounts", o.show, d.can.show, (show) => set({ show }))}
        </>}
        {tab === 1 && (cols.length ? <div className="cols" role="list">{cols.map((c, n) => <div key={c.c} role="listitem"><label><input type="checkbox" checked={c.on} onChange={(e) => setCols(cols.map((x, k) => (k === n ? { ...x, on: e.target.checked } : x)))} />{c.c}</label>
          <button type="button" className="btn sm" disabled={!n} aria-label={`${c.c}: earlier`} title="Earlier" onClick={() => move(n, -1)}>Up</button><button type="button" className="btn sm" disabled={n === cols.length - 1} aria-label={`${c.c}: later`} title="Later" onClick={() => move(n, 1)}>Down</button></div>)}</div> : <p className="note">A statement with two sides always shows its four columns.</p>)}
        {tab === 2 && (d.can.filter.length ? <>
          <div className="seg" style={{ marginBottom: 10 }}>{[["AND", "All of these are true"], ["OR", "One of these is true"]].map(([v, t]) => <label key={v}><input type="radio" name="join" checked={o.join === v} onChange={() => set({ join: v })} />{t} ({v})</label>)}</div>
          {o.filters.map((f, n) => <div key={n} className="fl"><Pick label="Field" ph="Field" text={f.f} v={f.f} opts={plainOpts(d.can.filter)} take={(x) => filter(n, { f: x })} /><Pick label="Condition" text={f.c} v={f.c} opts={plainOpts(d.can.conditions)} take={(c) => filter(n, { c })} />{f.c.endsWith("empty") ? <span /> : <TextIn label="Value" ph="Value" v={f.v} take={(v) => filter(n, { v })} />}<button type="button" className="ib" aria-label="Remove this filter" title="Remove" onClick={() => set({ filters: now.current.filters.filter((_, k) => k !== n) })}><Ic n="x" /></button></div>)}
          <button type="button" className="btn sm" onClick={() => set({ filters: [...now.current.filters, { f: "", c: "is", v: "" }] })}>Add a filter</button></> : <p className="note">A statement is always shown whole. Filters are there for lists.</p>)}
        {tab === 3 && (d.can.cc.length ? list("Cost Centre", o.cc, d.can.cc, (cc) => set({ cc }), "All") : <p className="note">This report does not follow cost centres, or the client has none.</p>)}
      </div>
      <div style={{ display: "flex", gap: 9, marginTop: 14 }}><button className="btn main">Run Report</button><button type="button" className="btn" onClick={() => done()}>Cancel</button></div>
    </form>
  );
}
