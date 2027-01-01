// The pages of the accountant: vouchers with the keys of Tally, bulk entry, currency adjustments, transaction locking.
// What is typed goes to the server after each change; names, sums, open bills and problems come back from there.
import { useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState, type KeyboardEvent as Key } from "react";
import type { PageProps } from "./Books";
import type { Answer, Here } from "./api";
import { makeNew } from "./Form";
import { perform, source } from "./run";
import { Busy, closeWin, DateIn, Empty, Ic, openWin, Pick, pop, St, TextIn, toast, why, type Opt } from "./ui";

const enter = (f: () => void) => (ev: Key) => { if (ev.key === "Enter" && ev.target === ev.currentTarget) { ev.preventDefault(); f(); } };
const later = (f: () => void) => setTimeout(f, 30);

// ------------------------------------------------ vouchers
interface VLine { acc: string; dr: string; cr: string }
interface VState { k: string; acc?: string; date?: string; lines: VLine[]; text?: string; al?: Record<string, string> | null; al_of?: string }
interface VDrawn {
  s: VState; keys: [string, string, string][]; title: string; no: string; date: string; journal: boolean; top: { label: string; text: string; small: string } | null; lines: { text: string; small: string }[]; dr: string; cr: string; diff: string;
  bills: { cols: string[]; rows: { key: string; v: string[]; amt: string }[]; used: string; rest: string; over: boolean; text: string } | null; can: boolean; waits: boolean; locked: string; help: [string, string][];
  day: { title: string; cols: string[]; rows: { id: number; go: string; v: string[] }[] };
}
const OPENS: Record<string, string> = { F8: "invoices/new", F9: "bills/new", "Alt+F8": "creditnotes/new", "Alt+F9": "vendorcredits/new" };
const kept: Record<number, VState> = {};
const fresh = (k: string, o?: VState): VState => ({ k, acc: o?.acc, date: o?.date, lines: [], text: "", al: null, al_of: "" });

export function Vouchers({ here }: PageProps) {
  const { api, client, go } = here, [d, setD] = useState<VDrawn | null>(null), [err, setErr] = useState(""), [wait, setWait] = useState(false);
  const now = useRef<VState>(kept[client] ?? fresh("F5")), turn = useRef(0), box = useRef<HTMLDivElement>(null), busy = useRef(false);
  const draw = useCallback(async () => {
    const n = ++turn.current;
    try { const r = await api.post<VDrawn>("voucher", { do: "draw", s: now.current }); if (n === turn.current) { now.current = r.s; kept[client] = r.s; setD(r); } } catch (e) { if (n === turn.current) { setErr(why(e)); toast(why(e), true); } }
  }, [api, client]);
  const set = (x: Partial<VState>) => { now.current = { ...now.current, ...x }; setD((o) => o && { ...o, s: now.current }); void draw(); };
  const more = (ls: VLine[]) => (ls.length && !ls[ls.length - 1].dr && !ls[ls.length - 1].cr ? ls : [...ls, { acc: "", dr: "", cr: "" }]); // the next line is there at once, for Tab
  const line = (i: number, x: Partial<VLine>) => set({ lines: more(now.current.lines.map((l, n) => (n === i ? { ...l, ...x } : l))), ...(x.acc !== undefined || x.dr !== undefined ? { al: null } : {}) });
  const focus = (at: string) => later(() => box.current?.querySelector<HTMLElement>(`[data-v="${at}"] .in`)?.focus());
  const kind = useCallback((k: string) => {
    if (OPENS[k]) { go(OPENS[k]); return; }
    now.current = fresh(k, now.current);
    void draw().then(() => focus("l0"));
  }, [draw, go]);
  const save = useCallback(() => {
    if (busy.current) return;
    (document.activeElement as HTMLElement | null)?.blur();
    setTimeout(async () => {
      busy.current = true; setWait(true);
      await perform(here, (v, ok, token) => api.post<Answer>("voucher", { do: "save", s: now.current, v, ok, token }), { clear: () => { now.current = fresh(now.current.k, now.current); void draw().then(() => focus("l0")); } });
      busy.current = false; setWait(false);
    });
  }, [api, draw, here]);
  useEffect(() => { void draw(); }, [draw]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (document.querySelector(".ac .win")) return;
      const k = (e.altKey ? "Alt+" : "") + e.key;
      if (/^(Alt\+)?F[4-9]$/.test(k) && !e.ctrlKey && !e.shiftKey && (!e.altKey || OPENS[k])) { e.preventDefault(); kind(k); }
      else if (e.key === "F2") { e.preventDefault(); focus("date"); }
      else if (e.key === "Enter" && e.ctrlKey) { e.preventDefault(); save(); }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [kind, save]);
  if (!d) return err ? <Empty t="Vouchers cannot be shown" p={err} /> : <Busy on />;
  const s = d.s, last = s.lines.length - 1;
  const next = (ev: Key) => { // Enter in a box goes to the next box, as in Tally
    if (ev.key !== "Enter" || ev.ctrlKey || (ev.target as HTMLElement).tagName !== "INPUT" || !box.current?.contains(ev.target as HTMLElement)) return; // an open list is drawn elsewhere
    ev.preventDefault();
    const all = [...box.current!.querySelectorAll<HTMLElement>("input.in, button.in, textarea.in")];
    const to = all[all.indexOf(ev.target as HTMLElement) + 1];
    (ev.target as HTMLElement).blur(); later(() => to?.isConnected && to.focus());
  };
  return (
    <>
      <div className="ph"><h1>Vouchers</h1><div className="grow" /><button type="button" className="btn" onClick={() => go("reports/day")}>Day Book</button></div>
      <div className="pad" ref={box} onKeyDown={next}>
        <div className="keyb">{d.keys.map(([k, t, tip]) => <button type="button" key={k} title={tip} className={`btn ${k === s.k ? "main" : ""}`} aria-pressed={k === s.k} onClick={() => kind(k)}><kbd>{k}</kbd> {t}</button>)}</div>
        {!d.can && <div className="warn" style={{ margin: "14px 0 0" }}>Your role can look at the vouchers and cannot enter one.</div>}
        <section className="card" style={{ marginTop: 14, maxWidth: 980 }}>
          <header><h2>{d.title}</h2><span style={{ display: "flex", alignItems: "center", gap: 10 }}>No. {d.no}<span data-v="date" style={{ width: 140 }}><DateIn label="Date" v={s.date ?? ""} today={here.frame.today} take={(x) => x && set({ date: x })} /></span></span></header>
          <div className="in0">
            {d.top && <div className="f"><label>{d.top.label}</label><div style={{ display: "flex", gap: 10, alignItems: "center" }}><Pick label={d.top.label} v={s.acc ?? ""} text={d.top.text} load={source(here, "account", "bank", { date: s.date ?? "" })} take={(x) => { set({ acc: x }); focus("l0"); }} w={320} /><small className="grey">{d.top.small}</small></div></div>}
            <div className="ofl"><table className="lines" style={{ minWidth: 0, marginTop: 10 }}>
              <thead><tr><th>Particulars</th>{d.journal ? <><th className="r" style={{ width: 150 }}>Debit</th><th className="r" style={{ width: 150 }}>Credit</th></> : <th className="r" style={{ width: 170 }}>Amount</th>}<th style={{ width: 34 }} /></tr></thead>
              <tbody>
                {s.lines.map((l, i) => <tr key={i}>
                  <td data-v={`l${i}`}><Pick label={`Ledger or party, line ${i + 1}`} ph="Ledger or party" v={l.acc} text={d.lines[i]?.text ?? ""} load={source(here, "ledger", s.k, { date: s.date ?? "" })} make={(k, t, take) => makeNew(here, k, t, take)} take={(x) => { line(i, { acc: x }); focus(`a${i}`); }} w={340} />{d.lines[i]?.small && <small>{d.lines[i].small}</small>}</td>
                  <td className="r" data-v={`a${i}`}><TextIn num label={d.journal ? "Debit" : "Amount"} v={l.dr} take={(x) => line(i, { dr: x, ...(x ? { cr: "" } : {}) })} /></td>
                  {d.journal && <td className="r"><TextIn num label="Credit" v={l.cr} take={(x) => line(i, { cr: x, ...(x ? { dr: "" } : {}) })} /></td>}
                  <td>{(l.acc || l.dr || l.cr || i < last) && <button type="button" className="x" aria-label={`Remove line ${i + 1}`} tabIndex={-1} onClick={() => set({ lines: now.current.lines.filter((_, n) => n !== i), al: null })}><Ic n="x" /></button>}</td>
                </tr>)}
                <tr><td className="r" style={{ padding: 8, textAlign: "right" }}><b>Total</b></td><td className="amt">{d.dr}</td>{d.journal && <td className="amt">{d.cr}</td>}<td /></tr>
              </tbody></table></div>
            {d.bills && <div style={{ marginTop: 12 }}><h3 style={{ margin: "0 0 6px", fontSize: 13 }}>Against bills</h3>
              {d.bills.rows.length > 0 && <div className="ofl"><table className="t tight"><thead><tr>{d.bills.cols.map((c, n) => <th key={c} className={n === 3 ? "r" : ""}>{c}</th>)}<th className="r" style={{ width: 160 }}>Amount</th></tr></thead>
                <tbody>{d.bills.rows.map((r) => <tr key={r.key}>{r.v.map((x, n) => <td key={n} className={n === 3 ? "r" : ""}>{x}</td>)}<td className="r"><TextIn num label={`Amount for ${r.v[0]}`} v={r.amt} take={(x) => set({ al: { ...Object.fromEntries(d.bills!.rows.map((z) => [z.key, z.amt])), ...(now.current.al ?? {}), [r.key]: x || "0" }, al_of: s.al_of })} /></td></tr>)}</tbody></table></div>}
              <p className={d.bills.over ? "red" : "grey"} style={{ margin: "6px 0 0" }}>{d.bills.text}{s.al && <> <button type="button" className="btn link" onClick={() => set({ al: null })}>Oldest first again</button></>}</p></div>}
            <div className="f" style={{ marginTop: 10 }}><label>Narration</label><div><TextIn area label="Narration" v={s.text ?? ""} max={500} take={(x) => set({ text: x })} /></div></div>
            <div style={{ display: "flex", gap: 9, alignItems: "center", marginTop: 10, flexWrap: "wrap" }}>
              <button type="button" className="btn main" disabled={!d.can || wait} onClick={save}>{d.waits ? "Submit for Approval" : "Save"} <kbd>Ctrl+Enter</kbd></button><button type="button" className="btn" onClick={() => kind(s.k)}>Clear</button>
              {d.diff && <span className="red" role="status">Difference {d.diff}</span>}{d.locked && <span className="red">{d.locked}</span>}
              {!d.journal && s.k !== "F4" && <span className="grey">A party takes the oldest open bill first. Change it under "Against bills".</span>}</div>
          </div>
        </section>
        <h2 style={{ marginTop: 22 }}>{d.day.title}</h2>
        {d.day.rows.length ? <div className="ofl"><table className="t tight"><thead><tr>{d.day.cols.map((c, n) => <th key={c} className={n === 3 ? "r" : ""}>{c}</th>)}</tr></thead><tbody>{d.day.rows.map((r) => <tr key={r.id} className={r.go ? "go" : ""} tabIndex={r.go ? 0 : undefined} onClick={() => r.go && go(r.go)} onKeyDown={enter(() => r.go && go(r.go))}>{r.v.map((x, n) => <td key={n} className={n === 3 ? "r" : ""}>{x}</td>)}</tr>)}</tbody></table></div> : <span className="grey">None on this day yet.</span>}
        <p className="note">{d.help.map(([k, t]) => <span key={k} style={{ marginRight: 14, display: "inline-block" }}><kbd>{k}</kbd> {t}</span>)}</p>
      </div>
    </>
  );
}

// ------------------------------------------------ bulk entry
interface BRow { date?: string; acc?: string; amt?: string; gst?: string; via?: string; party?: string; notes?: string }
interface BDrawn { cols: [string, string][]; total: string; n: number; today: string; waits: boolean; banks: Opt[]; rows: { date: string; acc: string; via: string; party: string; gst: string; bad: string }[] }
const table: Record<number, BRow[] | undefined> = {};
const WIDE: Record<string, number> = { date: 124, acc: 210, amt: 110, gst: 110, via: 170, party: 180, notes: 230 };

/** Enter goes to the next box; a list that was chosen from does the same. */
const step = (box: HTMLElement | null, from: Element | null) => { const all = [...(box?.querySelectorAll<HTMLElement>(".lines .in") ?? [])], to = all[all.indexOf(from as HTMLElement) + 1]; later(() => to?.isConnected && to.focus()); };
const onEnter = (box: () => HTMLElement | null) => (ev: Key) => { const el = ev.target as HTMLElement; if (ev.key !== "Enter" || el.tagName !== "INPUT" || !box()?.contains(el)) return; ev.preventDefault(); el.blur(); step(box(), el); };

export function Bulk({ here, query }: PageProps) {
  const [bank, setBank] = useState(query.bank ?? "");
  return bank ? <BulkBank key={bank} here={here} at={bank} other={setBank} /> : <BulkExpenses here={here} bank={setBank} />;
}

function BulkExpenses({ here, bank }: { here: Here; bank: (k: string) => void }) {
  const { api, client, frame } = here, blank = (n: number, like?: BRow): BRow[] => Array.from({ length: n }, () => ({ date: like?.date ?? frame.today, via: like?.via ?? "cash" }));
  const [rows, setRows] = useState<BRow[]>(() => table[client] ?? blank(8)), [d, setD] = useState<BDrawn | null>(null), [err, setErr] = useState(""), [tried, setTried] = useState(false), box = useRef<HTMLDivElement>(null), turn = useRef(0), now = useRef(rows);
  const put = useCallback((r: BRow[]) => {
    now.current = r; table[client] = r; setRows(r);
    const n = ++turn.current;
    api.post<BDrawn>("bulk-entry", { do: "draw", rows: r }).then((x) => { if (n === turn.current) setD(x); }, (e) => { setErr(why(e)); toast(why(e), true); });
  }, [api, client]);
  useEffect(() => { put(now.current); }, [put]);
  const used = (r: BRow) => !!(r.acc || r.amt || r.notes);
  const set = (i: number, x: BRow) => put(now.current.map((r, n) => (n === i ? { ...r, ...x } : n > i && !used(r) && (x.date || x.via) ? { ...r, ...(x.date ? { date: x.date } : {}), ...(x.via ? { via: x.via } : {}) } : r)));
  const paste = () => {
    const Win = () => { const [t, setT] = useState(""); return <form onSubmit={async (e) => { e.preventDefault(); try { const r = await api.post<{ rows: BRow[]; toast: string }>("bulk-entry", { do: "paste", text: t }); closeWin(id); setTried(true); put([...now.current.filter(used), ...r.rows, ...blank(4, r.rows[r.rows.length - 1])]); toast(r.toast); } catch (x) { toast(why(x), true); } }}>
      <p className="note" style={{ marginTop: 0 }}>Copy the lines in Excel and paste them here. With a heading line the columns may stand in any order. Without one: date, account, amount, notes.</p>
      <textarea className="in" autoFocus rows={10} aria-label="Lines" placeholder={"15-12-2026\tOffice Supplies\t840\tFiles and pens"} value={t} onChange={(e) => setT(e.target.value)} style={{ fontFamily: "monospace", height: 200 }} />
      <div style={{ display: "flex", gap: 9, marginTop: 14 }}><button className="btn main" disabled={!t.trim()}>Fill the table</button><button type="button" className="btn" onClick={() => closeWin(id)}>Cancel</button></div></form>; };
    const id: number = openWin("Paste from Excel", <Win />, { w: 640 });
  };
  const save = () => { (document.activeElement as HTMLElement | null)?.blur(); setTried(true); later(() => void perform(here, (v, ok, token) => api.post<Answer>("bulk-entry", { do: "save", rows: now.current, v, ok, token }), { clear: () => { table[client] = undefined; } })); };
  if (!d) return err ? <Empty t="Bulk entry cannot be opened" p={err} /> : <Busy on />;
  return (
    <>
      <div className="ph"><h1>Bulk Entry</h1><div className="grow" /><button type="button" className="btn" onClick={paste}>Paste from Excel</button><button type="button" className="btn" disabled={!d.banks.length} title={d.banks.length ? undefined : "No bank has lines that are not booked"} onClick={(e) => (d.banks.length === 1 ? bank(d.banks[0][0]) : pop(e.currentTarget, d.banks.map((b) => ({ text: b[1], k: b[2], do: () => bank(b[0]) })), { right: true }))}>Bank lines</button><button type="button" className="btn main" onClick={save}>{d.waits ? "Submit all" : "Save all"}</button></div>
      <p className="note" style={{ padding: "12px 20px 0" }}>One line is one expense, the tax is inside the amount. The line before is copied for date and paid through. Enter goes to the next box. All lines are checked before the first one is saved.</p>
      <div className="pad ofl" ref={box} onKeyDown={onEnter(() => box.current)}><table className="lines" style={{ width: "auto", minWidth: 0 }}><thead><tr><th style={{ width: 34 }}>#</th>{d.cols.map(([k, t]) => <th key={k} style={{ width: WIDE[k] }} className={k === "amt" ? "r" : ""}>{t}</th>)}<th style={{ width: 34 }} /></tr></thead>
        <tbody>{rows.map((r, i) => { const x = d.rows[i], list = (k: "acc" | "gst" | "via" | "party", kind: string, of: string, text: string, ph: string, more?: Record<string, string>) => <Pick label={`${d.cols.find((c) => c[0] === k)![1]}, line ${i + 1}`} ph={ph} v={r[k] ?? ""} text={text} load={source(here, kind, of, more)} make={(a, t, take) => makeNew(here, a, t, take)} take={(v) => { const el = document.activeElement; set(i, { [k]: v }); step(box.current, el); }} w={260} />;
          return <tr key={i}><td className="c" style={{ padding: 8 }}>{i + 1}</td>
            <td><DateIn label={`Date, line ${i + 1}`} v={r.date ?? ""} today={frame.today} take={(v) => set(i, { date: v })} /></td>
            <td>{list("acc", "account", "expense", x?.acc ?? "", "Select")}{tried && x?.bad && <small className="red" style={{ whiteSpace: "normal" }}>{x.bad}</small>}</td>
            <td className="r"><TextIn num label={`Amount, line ${i + 1}`} v={r.amt ?? ""} take={(v) => set(i, { amt: v })} /></td>
            <td>{list("gst", "tax", "", x?.gst ?? "No tax", "No tax", { date: r.date ?? "" })}</td><td>{list("via", "account", "bank", x?.via ?? "", "Select")}</td><td>{list("party", "party", "vendor", x?.party ?? "", "None")}</td>
            <td><TextIn label={`Notes, line ${i + 1}`} v={r.notes ?? ""} max={500} take={(v) => set(i, { notes: v })} /></td>
            <td>{used(r) && <button type="button" className="x" tabIndex={-1} aria-label={`Remove line ${i + 1}`} onClick={() => put(now.current.filter((_, n) => n !== i))}><Ic n="x" /></button>}</td></tr>; })}</tbody></table>
        <div style={{ display: "flex", gap: 12, marginTop: 10, alignItems: "center" }}><button type="button" className="btn sm" onClick={() => put([...now.current, ...blank(5, now.current[now.current.length - 1])])}><Ic n="plus" />Add 5 rows</button><b>Total {d.total}</b><span className="grey">{d.n} {d.n === 1 ? "line" : "lines"}</span></div></div>
    </>
  );
}

interface LRow { key: string; v: string[]; in: boolean; acc: string; accText: string; party: string; partyText: string; gst: string; notes: string }
function BulkBank({ here, at, other }: { here: Here; at: string; other: (k: string) => void }) {
  const { api } = here, [d, setD] = useState<{ name: string; cols: string[]; rows: LRow[]; banks: Opt[] } | null>(null), [err, setErr] = useState(""), box = useRef<HTMLDivElement>(null), now = useRef<LRow[]>([]);
  const load = useCallback(() => api.get<{ name: string; cols: string[]; rows: LRow[]; banks: Opt[] }>(`bulk-entry/${at}`).then((x) => { now.current = x.rows; setD(x); }, (e) => setErr(why(e))), [api, at]);
  useEffect(() => { void load(); }, [load]);
  const set = (i: number, x: Partial<LRow>) => { now.current = now.current.map((r, n) => (n === i ? { ...r, ...x } : r)); setD((o) => o && { ...o, rows: now.current }); };
  const save = () => { (document.activeElement as HTMLElement | null)?.blur(); later(() => void perform(here, (v, ok, token) => api.post<Answer>(`bulk-entry/${at}`, { rows: now.current, v, ok, token }), { clear: () => void load() })); };
  if (err) return <Empty t="These lines cannot be shown" p={err}><button type="button" className="btn" onClick={() => other("")}>Expenses</button></Empty>;
  if (!d) return <Busy on />;
  const n = d.rows.filter((r) => r.acc || r.party).length;
  return (
    <>
      <div className="ph"><h1>Bulk Entry</h1><button type="button" className="btn" onClick={(e) => pop(e.currentTarget, d.banks.map((b) => ({ text: b[1], k: b[2], on: b[0] === at, do: () => other(b[0]) })))}>{d.name} <Ic n="down" /></button><div className="grow" /><button type="button" className="btn" onClick={() => other("")}>Expenses</button><button type="button" className="btn main" disabled={!n} onClick={save}>Save {n || ""} {n === 1 ? "line" : "lines"}</button></div>
      <p className="note" style={{ padding: "12px 20px 0" }}>Choose what each line is. A party alone pays its oldest open bill first; an account books the line there. Lines without a choice stay open. What a rule knows is filled in already.</p>
      {d.rows.length ? <div className="pad ofl" ref={box} onKeyDown={onEnter(() => box.current)}><table className="lines" style={{ width: "auto", minWidth: 0 }}><thead><tr>{d.cols.map((c, i) => <th key={c} style={{ width: [96, 300, 100, 100, 190, 180, 100, 200][i] }} className={i === 2 || i === 3 ? "r" : ""}>{c}</th>)}</tr></thead>
        <tbody>{d.rows.map((r, i) => <tr key={r.key}>{r.v.map((x, c) => <td key={c} className={c > 1 ? "r" : ""} style={{ padding: 8 }}>{x}</td>)}
          <td><Pick label={`Account, line ${i + 1}`} ph="Select" v={r.acc} text={r.accText} load={source(here, "account", "all")} make={(a, t, take) => makeNew(here, a, t, take)} take={(v, o) => { const el = document.activeElement; set(i, { acc: v, accText: o[1] }); step(box.current, el); }} w={280} /></td>
          <td><Pick label={`Party, line ${i + 1}`} ph="None" v={r.party} text={r.partyText} load={source(here, "party", r.in ? "customer" : "vendor")} make={(a, t, take) => makeNew(here, a, t, take)} take={(v, o) => { const el = document.activeElement; set(i, { party: v, partyText: o[1] }); step(box.current, el); }} w={280} /></td>
          <td>{r.in ? <span className="grey" style={{ padding: 8, display: "block" }}>-</span> : <Pick label={`Tax, line ${i + 1}`} ph="No tax" v={r.gst} text={r.gst ? `GST${r.gst}` : "No tax"} load={source(here, "tax", "")} take={(v) => { const el = document.activeElement; set(i, { gst: v }); step(box.current, el); }} w={240} />}</td>
          <td><TextIn label={`Narration, line ${i + 1}`} v={r.notes} max={500} take={(v) => set(i, { notes: v })} /></td></tr>)}</tbody></table></div>
        : <Empty t="Every line is booked" p="A new bank statement brings new lines." />}
    </>
  );
}

// ------------------------------------------------ currency adjustments
type Col = [string, string];
export function Fx({ here }: PageProps) {
  const { api, client, go } = here, q = useQuery({ queryKey: ["ac", client, "fx"], queryFn: () => api.get<{ cols: Col[]; rows: { go: string; v: string[] }[]; madeCols: Col[]; made: { go: string; v: string[] }[]; can: boolean; on: boolean }>("fx") }), d = q.data;
  if (q.error) return <Empty t="Currency Adjustments cannot be shown" p={why(q.error)} />;
  if (!d) return <Busy on />;
  const show = (cols: Col[], rows: { go: string; v: string[] }[], st = -1) => <div className="ofl"><table className="t"><thead><tr>{cols.map(([c, r]) => <th key={c} className={r}>{c}</th>)}</tr></thead><tbody>{rows.map((r, n) => <tr key={n} className="go" tabIndex={0} onClick={() => go(r.go)} onKeyDown={enter(() => go(r.go))}>{r.v.map((x, i) => <td key={i} className={cols[i][1]}>{i === st ? <St t={x} /> : x}</td>)}</tr>)}</tbody></table></div>;
  return (
    <>
      <div className="ph"><h1>Currency Adjustments</h1><div className="grow" />{d.can && <button type="button" className="btn main" onClick={() => perform(here, (v, ok, token) => api.post<Answer>("fx", { v, ok, token }))}><Ic n="plus" />Make an Adjustment</button>}</div>
      <div style={{ padding: "16px 0" }}><h2 style={{ padding: "0 20px" }}>Open amounts in foreign currency</h2>{d.rows.length ? show(d.cols, d.rows) : <p className="grey" style={{ padding: "0 20px" }}>Nothing is open in a foreign currency.</p>}
        <h2 style={{ padding: "22px 20px 0" }}>Adjustments</h2>{d.made.length ? show(d.madeCols, d.made, 5) : <p className="grey" style={{ padding: "0 20px" }}>None yet.</p>}</div>
    </>
  );
}

// ------------------------------------------------ transaction locking
interface Locked { date: string; reason: string; open: string }
export function Locking({ here }: PageProps) {
  const { api, client } = here, q = useQuery({ queryKey: ["ac", client, "locking"], queryFn: () => api.get<{ parts: { name: string; text: string; lock: Locked | null }[]; all: boolean; negative: boolean; can: boolean; unlock: boolean; last: { at: string; who: string; text: string; why: string }[] }>("locking") }), d = q.data;
  const run = (name: string, part = "") => perform(here, (v, ok, token) => api.post<Answer>("locking", { do: name, part, v, ok, token }));
  if (q.error) return <Empty t="Transaction Locking cannot be shown" p={why(q.error)} />;
  if (!d) return <Busy on />;
  const no = d.unlock ? undefined : "Only the Partner can unlock";
  return (
    <>
      <div className="ph"><h1>Transaction Locking</h1><div className="grow" />{d.can && <button type="button" className="btn" onClick={() => run("negative")}>{d.negative ? "Restrict" : "Allow"} transaction locking with negative stock</button>}</div>
      <div className="pad" style={{ maxWidth: 980 }}>
        <p className="note">Nobody can add, change or delete an entry with a date up to the lock date. Every lock and unlock is written down with its reason, and the partner gets a message.</p>
        {d.parts.map((x) => <div key={x.name} className="card" style={{ marginBottom: 12 }}><div className="in0" style={{ display: "flex", gap: 14, alignItems: "center", flexWrap: "wrap" }}>
          <span style={{ flex: 1, minWidth: 240 }}><b style={{ fontSize: 14 }}>{x.name}</b> {x.lock && <Ic n="lock" />}<br /><small>{x.text}</small></span>
          {x.lock && <span>Lock Date <b>{x.lock.date}</b>{x.lock.open && <><br /><span className="amber">{x.lock.open}</span></>}<br /><small>{x.lock.reason}</small></span>}
          {d.can && (x.lock ? <><button type="button" className="btn sm" onClick={() => run("Edit", x.name)}>Edit</button><button type="button" className="btn sm" onClick={(e) => pop(e.currentTarget, [{ text: "Unlock", off: no, do: () => run("Unlock", x.name) }, { text: "Unlock Partially", off: no, do: () => run("Unlock Partially", x.name) }, { text: "Disable Partial Unlock", off: x.lock!.open ? undefined : "No part is open", do: () => run("Disable Partial Unlock", x.name) }], { right: true })}>Unlock <Ic n="down" /></button></>
            : <button type="button" className="btn main sm" onClick={() => run("Lock", x.name)}>Lock</button>)}</div></div>)}
        {d.can && <button type="button" className="btn link" onClick={() => run("switch")}>{d.all ? "Switch to Lock Individual Modules" : "Switch to Lock All Transactions"}</button>}
        {d.last.length > 0 && <><h2 style={{ marginTop: 22 }}>Locks and unlocks</h2><div className="ofl"><table className="t tight"><thead><tr><th>Date</th><th>Person</th><th>What</th><th>Reason</th></tr></thead><tbody>{d.last.map((r, n) => <tr key={n}><td>{r.at}</td><td>{r.who}</td><td>{r.text}</td><td>{r.why}</td></tr>)}</tbody></table></div></>}
      </div>
    </>
  );
}
