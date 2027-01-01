// The week of one person: hours by project and task. The server adds up and writes the time sheet.
import { useEffect, useRef, useState } from "react";
import type { PageProps } from "./Books";
import { token } from "./api";
import { source } from "./run";
import { Busy, Empty, Ic, Pick, pop, sure, TextIn, toast, why } from "./ui";
import { guard } from "./Form";

interface Line { project: string; task: string; h: string[]; off: string[]; old: boolean; sum: string }
interface Week { week: string; said: string; before: string; next: string; user: string; people: string[]; days: string[]; can: boolean; sums: string[]; sum: string; rows: Line[]; toast?: string }

export default function Weekly({ here, query }: PageProps) {
  const [d, setD] = useState<Week | null>(null), [err, setErr] = useState(""), [busy, setBusy] = useState(false), dirty = useRef(false), tk = useRef(token()), now = useRef<Week | null>(null), line = useRef(Promise.resolve());
  const show = (x: Week) => { now.current = x; setD(x); };
  const at = { week: query.week ?? "", user: query.user ?? "" };
  useEffect(() => { let on = true; setErr(""); dirty.current = false; here.api.get<Week>("weekly", at).then((x) => on && show(x), (e) => on && setErr(why(e))); return () => { on = false; }; }, [at.week, at.user, here.client]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { const g = (to: () => void) => { if (!dirty.current) return false; sure("Leave the week?", "What you typed is not saved.", "Leave", () => { dirty.current = false; to(); }); return true; }; guard.ask = g; return () => { if (guard.ask === g) guard.ask = null; }; });
  /** One request after the other, so that Save takes along what was typed a moment before. */
  const send = (make: (r: Line[]) => Line[], save = false) => {
    line.current = line.current.then(async () => {
      const d = now.current;
      if (!d) return;
      setBusy(true);
      try {
        const x = await here.api.post<Week>("weekly", { do: save ? "save" : "draw", week: d.week, user: d.user, rows: make(d.rows), ...(save ? { token: tk.current } : {}) });
        dirty.current = !save; show(x);
        if (save) { tk.current = token(); toast(x.toast ?? "Week saved"); here.fresh(); }
      } catch (e) { toast(why(e), true); if (!save) show({ ...d, rows: d.rows.map((r) => ({ ...r, h: [...r.h] })) }); }
      setBusy(false);
    });
  };
  const edit = (i: number, x: Partial<Line>) => send((rows) => rows.map((r, n) => (n === i ? { ...r, ...x } : r)));
  const box = (i: number, k: number, v: string) => send((rows) => rows.map((r, n) => (n === i ? { ...r, h: r.h.map((o, m) => (m === k ? v : o)) } : r)));
  if (err) return <Empty t="The week cannot be shown" p={err} />;
  if (!d) return <Busy on />;
  const to = (week: string, user = d.user) => here.go(`weekly?week=${week}&user=${encodeURIComponent(user)}`);
  return (
    <>
      <Busy on={busy} />
      <div className="ph"><h1>Weekly Time Log</h1><button type="button" className="ib" aria-label="The week before" title="The week before" onClick={() => to(d.before)}><Ic n="left" /></button><span className="grey">{d.said}</span><button type="button" className="ib" aria-label="The next week" title="The next week" onClick={() => to(d.next)}><Ic n="right" /></button>
        <div className="grow" />{d.people.length > 1 ? <button type="button" className="btn" aria-haspopup="menu" onClick={(e) => pop(e.currentTarget, d.people.map((p) => ({ text: p, on: p === d.user, do: () => to(d.week, p) })), { right: true })}>{d.user} <Ic n="down" /></button> : <span className="grey">{d.user}</span>}
        {d.can && <button type="button" className="btn main" onClick={async () => { (document.activeElement as HTMLElement | null)?.blur(); await new Promise((r) => setTimeout(r)); send((r) => r, true); }}>Save</button>}</div>
      <div className="pad scroll"><table className="lines"><thead><tr><th style={{ width: 230 }}>Project</th><th style={{ width: 150 }}>Task</th>{d.days.map((x) => <th key={x} className="r">{x}</th>)}<th className="r">Total</th></tr></thead><tbody>
        {d.rows.map((r, i) => <tr key={i}>
          <td>{r.old || !d.can ? <div className="show">{r.project}</div> : <Pick label="Project" ph="Select a project" text={r.project} v={r.project} load={source(here, "list", "project", { page: "timesheet" })} take={(x) => edit(i, { project: x, task: "" })} w={260} />}</td>
          <td>{r.old || !d.can ? <div className="show">{r.task}</div> : <Pick label="Task" ph="Select a task" text={r.task} v={r.task} load={source(here, "list", "task", { project: r.project })} take={(x) => edit(i, { task: x })} w={220} />}</td>
          {r.h.map((h, n) => <td key={n} className="r" title={r.off[n] || undefined}>{r.off[n] || !d.can ? <div className="show" style={{ textAlign: "right" }}>{h}</div> : <TextIn label={`${r.project || "New line"}, ${d.days[n]}`} ph="00:00" v={h} take={(t) => t !== h && box(i, n, t)} />}</td>)}
          <td className="amt">{r.sum}</td></tr>)}
        <tr><td colSpan={2} style={{ padding: 8 }}><b>Total</b></td>{d.sums.map((x, n) => <td key={n} className="amt">{x}</td>)}<td className="amt">{d.sum}</td></tr></tbody></table>
        <p className="note">Write 1:30 or 1.5. Time that is on an invoice cannot be changed here.</p></div>
    </>
  );
}
