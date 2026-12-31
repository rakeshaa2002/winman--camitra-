// The windows of the Salary screen: the employees at the top, the table, and |< << >> >| to go on to the next one without closing.
// The server works everything out; while something is typed it is asked for the totals and keeps nothing until OK.
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { tds } from "../tdsApi";
import { work, type SalaryColumn, type SalaryLine, type SalaryWin } from "../tdsWorkApi";
import ScheduleDrawer from "./ScheduleDrawer";
import { Btn, Frame, Wrong, useTry, type WinProps } from "./TdsWorkFrame";
import { Combo } from "./TdsWorkList";
import { Find } from "./TdsWorkMenu";

export const OF_SHEET = ["salary", "perq", "lieu", "exempt"]; // these four are one window of the income tax module
export const SALARY_KINDS = [...OF_SHEET, "otherIncome", "landlord", "invest", "medical", "donation", "otherDed", "fund"];

type Line = SalaryLine & { n: number };
const EMPTY = (columns: SalaryColumn[], n: number): Line => ({ n, item: "", cells: Object.fromEntries(columns.map((c) => [c.key, ""])) });
const blank = (r: SalaryLine) => Object.values(r.cells).every((v) => !v);

export default function SalaryWindows(p: WinProps) {
  const people = p.page.columns.filter((c) => /^\d+$/.test(c.id));
  const [who, setWho] = useState(p.win.column ?? people[0]?.id ?? "");
  const at = people.findIndex((c) => c.id === who);
  const line = (go: (id: string) => void) => (
    <span className="tw-nav">{([["|<", "First employee", 0], ["<<", "Previous employee", at - 1], [">>", "Next employee", at + 1], [">|", "Last employee", people.length - 1]] as const).map(([w, title, to]) => (
      <Btn key={w} title={title} aria-label={title} disabled={to < 0 || to >= people.length || to === at} onClick={() => go(people[to].id)}>{w}</Btn>))}</span>);
  const list = (go: (id: string) => void, input?: React.RefObject<HTMLInputElement | null>) => <Combo label="Employee" width={330} inputRef={input} value={people[at] ? `${at + 1}   ${people[at].cells.name}` : ""} items={people.map((c, i) => `${i + 1}   ${c.cells.name}`)} onPick={(_, i) => { if (people[i]) go(people[i].id); }} />;
  return OF_SHEET.includes(p.win.kind) ? <OfSheet key={who} {...p} who={who} setWho={setWho} line={line} list={list} /> : <OfTable key={who} {...p} who={who} setWho={setWho} line={line} list={list} />;
}

type Inner = WinProps & { who: string; setWho: (id: string) => void; line: (go: (id: string) => void) => React.ReactNode; list: (go: (id: string) => void, input?: React.RefObject<HTMLInputElement | null>) => React.ReactNode };

/** Salary, perquisites, profits in lieu and exempt allowances: the window of the income tax sheet, with the employees above it. */
function OfSheet({ who, setWho, line, list, ...p }: Inner) {
  const qc = useQueryClient(), nav = useNavigate(), [at, setAt] = useState<{ comp: number; row: number } | null>(null), { error, run } = useTry();
  const ret = p.page.ret, name = p.page.columns.find((c) => c.id === who)?.cells.name ?? "";
  useEffect(() => {
    run(async () => {
      const s = await tds.salary(ret, Number(who));
      const row = s.locked || !p.page.can.PREPARE ? s.windows.salary : (await tds.salaryByParts(ret, Number(who))).row;
      if (!row) throw new Error("There is no salary window for this employee.");
      setAt({ comp: s.computation, row });
    });
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const changed = () => { qc.invalidateQueries({ queryKey: ["tds-salary", ret] }); p.onChanged(); };
  if (!at) return <Frame title="Salary" onClose={p.onClose} foot={<Btn main onClick={p.onClose}>Close</Btn>}>{error ? <Wrong text={error} /> : <p>Opening the salary window…</p>}</Frame>;
  return <ScheduleDrawer compId={at.comp} target={{ row_id: at.row, title: `Salary of ${name}` }} onSheet={changed} onClose={() => { changed(); p.onClose(); }}
    top={(leave) => { const go = async (id: string) => { if (await leave()) { changed(); setWho(id); } }; return <div className="tw-root tw-inline">{list(go)}{line(go)}<Btn title="The computation of this employee: both regimes, every row" onClick={async () => { if (await leave()) nav(`/tds/returns/${ret}/salary/${who}`); }}>Whole computation</Btn></div>; }} />;
}

function OfTable({ who, setWho, line, list, ...p }: Inner) {
  const kind = p.win.kind, find = useRef<HTMLInputElement>(null);
  const [d, setD] = useState<SalaryWin | null>(null), [rows, setRows] = useState<Line[]>([]), [on, setOn] = useState(0), [dirty, setDirty] = useState(false), { busy, error, setError, run } = useTry();
  const next = useRef(1), asked = useRef(0);
  const numbered = (w: SalaryWin): Line[] => w.rows.map((r) => ({ ...r, n: next.current++ }));
  useEffect(() => { run(() => work.salary(p.place, who, kind)).then((w) => { if (w) { setD(w); setRows(numbered(w)); } }); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const free = !!d?.options.length, can = !!d && !d.locked && p.page.can.PREPARE;
  // the free rows stand first; an empty one is always under them
  const shown = useMemo(() => {
    if (!d || !free || !can) return rows;
    const at = rows.findIndex((r) => r.fixed), head = at < 0 ? rows : rows.slice(0, at), tail = at < 0 ? [] : rows.slice(at);
    return head.length && blank(head[head.length - 1]) ? rows : [...head, EMPTY(d.columns, 0), ...tail];
  }, [d, rows, free, can]);
  const plain = (all: Line[]) => all.filter((r) => !r.auto && !blank({ ...r, cells: { ...r.cells, ...(r.fixed ? { item: "" } : {}), allowed: "" } })).map((r) => ({ key: r.item, ...r.cells }));
  // half a second after the last key the server says what comes of it
  useEffect(() => {
    if (!dirty || !d) return;
    const t = setTimeout(async () => {
      const n = ++asked.current;
      try {
        const w = await work.saveSalary(p.place, who, kind, plain(rows), true);
        if (n !== asked.current) return;
        setError(""); setD((x) => (x ? { ...x, total: w.total } : w));
        const left = w.rows.map((r) => ({ ...r }));
        setRows((now) => now.map((r) => {
          const i = left.findIndex((x) => x.cells.item.toLowerCase() === r.cells.item.toLowerCase() && !!x.auto === !!r.auto), x = i < 0 ? null : left.splice(i, 1)[0];
          return x ? { ...r, flag: x.flag, cells: { ...r.cells, ...("allowed" in x.cells ? { allowed: x.cells.allowed } : {}) } } : r;
        }));
      } catch (x) { if (n === asked.current) setError(x instanceof Error ? x.message : String(x)); }
    }, 450);
    return () => clearTimeout(t);
  }, [rows, dirty]); // eslint-disable-line react-hooks/exhaustive-deps
  const set = (r: Line, key: string, v: string) => {
    setDirty(true);
    if (r.n) return setRows((all) => all.map((x) => (x.n === r.n ? { ...x, cells: { ...x.cells, [key]: v } } : x)));
    const made = { ...r, n: next.current++, cells: { ...r.cells, [key]: v } };
    setOn(made.n);
    setRows((all) => { const at = all.findIndex((x) => x.fixed); return at < 0 ? [...all, made] : [...all.slice(0, at), made, ...all.slice(at)]; });
  };
  const save = async (): Promise<boolean> => {
    if (!dirty) return true;
    asked.current++;
    const w = await run(() => work.saveSalary(p.place, who, kind, plain(rows), false));
    if (!w) return false;
    setDirty(false); p.onChanged();
    return true;
  };
  const go = async (id: string) => { if (await save()) setWho(id); };
  const drop = () => {
    const r = shown.find((x) => x.n === on);
    if (!r || r.auto || !r.n) return p.onSay("Select a row first.");
    setDirty(true);
    setRows((all) => (r.fixed ? all.map((x) => (x.n === on ? { ...x, cells: { ...Object.fromEntries(Object.keys(x.cells).map((k) => [k, ""])), item: x.cells.item } } : x)) : all.filter((x) => x.n !== on)));
  };
  const close = () => { if (!dirty || window.confirm("Close without saving what you typed?")) p.onClose(); };
  const box = (r: Line, c: SalaryColumn) => {
    const v = r.cells[c.key] ?? "", label = `${c.label}, ${r.cells.item || "new row"}`;
    if (c.kind === "item") return r.fixed || !can ? <>{v}{r.note && <span className="tw-small"> {r.note}</span>}</> : <Combo label={label} value={v} items={d!.options} onPick={(x) => set(r, c.key, x)} />;
    if (c.kind === "auto" || r.auto || !can) return v;
    if (c.kind === "yes") return r.flag || v ? <select aria-label={label} value={v || "No"} onChange={(e) => set(r, c.key, e.target.value)}><option>No</option><option>Yes</option></select> : null;
    return <input aria-label={label} className={["text", "pan", "date"].includes(c.kind) ? "tw-l" : ""} value={v} placeholder={c.kind === "date" ? "dd-mm-yyyy" : c.kind === "rate" ? "%" : undefined} maxLength={c.kind === "pan" ? 10 : undefined} inputMode={["amount", "rate"].includes(c.kind) ? "decimal" : undefined}
      onChange={(e) => set(r, c.key, c.kind === "pan" ? e.target.value.toUpperCase() : e.target.value)} onFocus={(e) => e.currentTarget.select()} />;
  };
  return (
    <Frame title={d?.title ?? "Opening…"} name={kind} width={kind === "fund" ? 860 : 700} onClose={close} foot={undefined}>
      <div className="tw-line"><label>Employee</label>{list(go, find)}{d && <span className="tw-small">Opting out of the default regime: <b>{d.regime}</b></span>}</div>
      <Wrong text={error} />
      {d && <div className="tw-scroll" style={{ maxHeight: 400 }}><table className="tw-tb tw-sw">
        <thead><tr>{d.columns.map((c) => <th key={c.key} className={["amount", "auto", "rate"].includes(c.kind) ? "tw-n" : ""}>{c.label}</th>)}</tr></thead>
        <tbody>{shown.map((r) => <tr key={r.n} className={r.n === on && r.n ? "tw-on" : ""} data-item={r.item || undefined} onFocus={() => setOn(r.n)} onMouseDown={() => setOn(r.n)}>
          {d.columns.map((c) => <td key={c.key} className={`${["amount", "auto", "rate"].includes(c.kind) ? "tw-n" : ""}${c.kind === "auto" || r.auto ? " tw-auto" : ""}${r.minus && c.kind === "amount" ? " tw-less" : ""}`}>{box(r, c)}</td>)}</tr>)}
          {d.total && <tr className="tw-tot">{d.columns.map((c) => <td key={c.key} className={["amount", "auto"].includes(c.kind) ? "tw-n" : ""} data-sum={c.key}>{d.total![c.key] ?? ""}</td>)}</tr>}</tbody></table></div>}
      {d?.notes.map((n) => <p key={n} className="tw-small" style={{ marginTop: 8 }}>{n}</p>)}
      <div className="tw-swf"><span><button type="button" title="Search an employee" aria-label="Search an employee" onClick={() => find.current?.focus()}><Find /></button><button type="button" className="tw-del" title="Delete the selected row" disabled={!can} onClick={drop}><b>×</b>Delete</button></span>
        <Btn main disabled={busy || !d} onClick={async () => { if (await save()) p.onClose(); }}>OK</Btn>{line(go)}</div>
    </Frame>
  );
}
