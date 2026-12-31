// Who does what for the returns of a quarter, and by when.
import { useEffect, useState } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import PageHead, { EmptyRow } from "../components/PageHead";
import { Demo } from "../components/TdsBits";
import TdsNav from "../components/TdsNav";
import TdsSteps from "../components/TdsSteps";
import { dmy, errorText } from "../format";
import { firm } from "../tdsFirmApi";
import type { Task, TaskFilter, TaskList } from "../tdsFirmApi";

const KEYS = ["fy", "quarter", "who", "show", "search", "tan", "from"] as const;
const QUARTERS = ["1", "2", "3", "4"];

/** Makes the tasks of a quarter for every TAN with a form begun or expected. */
function Make({ d, onDone, onClose }: { d: TaskList; onDone: (said: string) => void; onClose: () => void }) {
  const [error, setError] = useState(""), [busy, setBusy] = useState(false);
  const save = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const data = Object.fromEntries([...new FormData(e.currentTarget)].map(([k, v]) => [k, String(v)]));
    setBusy(true); setError("");
    try {
      const r = await firm.makeTasks(data);
      onDone(r.made ? `${r.made} new tasks. The quarter has ${r.returns} ${r.returns === 1 ? "return" : "returns"}.${r.nobody ? ` ${r.nobody} have nobody to do them yet.` : ""}${r.same ? ` For ${r.same} the reviewer is also in charge, so somebody else has to review them.` : ""}` : "These tasks are there already.");
    } catch (x) { setError(errorText(x)); setBusy(false); }
  };
  return (
    <div className="overlay" onMouseDown={onClose}>
      <form className="modal stack" style={{ gap: 12, width: "min(520px, 94vw)" }} role="dialog" aria-label="Make the tasks of a quarter" onSubmit={save} onMouseDown={(e) => e.stopPropagation()} onKeyDown={(e) => { if (e.key === "Escape") onClose(); }}>
        <h2>Make the tasks of a quarter</h2>
        <p className="muted">For every TAN with a return that is begun or expected in this quarter. The preparer is the person in charge of the TAN.</p>
        <div className="grid-2">
          <label className="field"><span>Year</span><select className="select" name="fy" autoFocus>{d.years.map((y) => <option key={y}>{y}</option>)}</select></label>
          <label className="field"><span>Quarter</span><select className="select" name="quarter">{QUARTERS.map((n) => <option key={n}>{n}</option>)}</select></label>
          <label className="field"><span>Reviewer</span><select className="select" name="reviewer"><option value="">Later</option>{d.users.filter((u) => u.reviews).map((u) => <option key={u.value} value={u.value}>{u.label}</option>)}</select></label>
        </div>
        {error && <div className="alert err" role="alert">{error}</div>}
        <div className="row"><span className="grow" /><button type="button" className="btn" onClick={onClose}>Cancel</button><button className="btn primary" disabled={busy}>Make tasks</button></div>
      </form>
    </div>
  );
}

export default function TdsTasks() {
  const qc = useQueryClient(), [at, setAt] = useSearchParams(), f = Object.fromEntries(KEYS.map((k) => [k, at.get(k) ?? (k === "who" && !at.has("who") ? "me" : "")])) as TaskFilter;
  const [text, setText] = useState(f.search), [open, setOpen] = useState<"" | "make" | "steps">(""), [error, setError] = useState(""), [said, setSaid] = useState(""), [picked, setPicked] = useState<number[]>([]), [skip, setSkip] = useState<{ ids: number[]; note: string } | null>(null);
  const asked = { ...f, who: f.who === "all" ? "" : f.who };
  const q = useQuery({ queryKey: ["tds-tasks", asked], queryFn: () => firm.tasks(asked), placeholderData: keepPreviousData, staleTime: 0 }), d = q.data;
  const set = (k: string, v: string) => { const p = new URLSearchParams(at); if (v) p.set(k, v); else p.delete(k); if (k !== "from") p.delete("from"); setAt(p, { replace: true }); setPicked([]); };
  // somebody without a task of their own begins with everybody's, not with an empty page
  const nothing = !!d && !q.isPlaceholderData && !d.rows.length && !at.toString();
  useEffect(() => { if (nothing) setAt({ who: "all" }, { replace: true }); }, [nothing]); // eslint-disable-line react-hooks/exhaustive-deps
  const change = async (ids: number[], data: Parameters<typeof firm.changeTasks>[1]) => {
    setError(""); setSaid("");
    try { await firm.changeTasks(ids, data); setPicked([]); setSkip(null); await qc.invalidateQueries({ queryKey: ["tds-tasks"] }); } catch (x) { setError(errorText(x)); }
  };
  const may = !!d?.can.PREPARE, all = d?.rows.map((r) => r.id) ?? [], last = d ? d.from + d.rows.length : 0;
  const row = (t: Task) => (
    <tr key={t.id} data-task={t.id} className={t.done ? "done" : ""}>
      {may && <td><input type="checkbox" aria-label={`Pick ${t.name}, ${t.client_name}`} checked={picked.includes(t.id)} onChange={() => setPicked((old) => (old.includes(t.id) ? old.filter((x) => x !== t.id) : [...old, t.id]))} /></td>}
      <td className="task-name"><b>{t.name}</b>{t.note && <div className="muted small">{t.note}</div>}</td>
      <td><Link to={t.ret ? `/tds/returns/${t.ret}` : `/tds/${t.tan_id}?fy=${t.fy}`}>{t.client_name}</Link> {t.demo && <Demo />}<div className="muted small">{[t.branch, `Form ${t.form}, Q${t.quarter} ${t.fy}`].filter(Boolean).join(". ")}</div></td>
      <td className="small">{t.who_name || <span className="muted">Nobody</span>}<div className="muted">{t.by_label}</div></td>
      <td className={`nowrap${t.late ? " minus" : ""}`}>{t.due && dmy(t.due)}{t.late && <div className="small">Late</div>}</td>
      <td className="small">{t.done ? <><span className="badge ok">{t.state === "SKIPPED" ? "Not needed" : "Done"}</span><div className="muted">{t.said}</div></> : t.fact ? <span className="muted" title="CA Mitra ticks it when the return says so">Ticked by itself: {t.fact_label[0].toLowerCase() + t.fact_label.slice(1)}</span> : null}
        {may && <div className="row">{t.state !== "OPEN" ? <button className="link-btn small" onClick={() => change([t.id], { state: "OPEN" })}>Open again</button> : !t.done && <>{!t.fact && <button className="btn sm" onClick={() => change([t.id], { state: "DONE" })}>Done</button>}<button className="link-btn small" onClick={() => setSkip({ ids: [t.id], note: "" })}>Not needed</button></>}</div>}</td></tr>
  );
  return (
    <div className="stack">
      <PageHead title="Tasks" said="The steps of each return, from the preparer to the reviewer." way={<Link to="/tds/firm">TDS and TCS</Link>}>
        <button className="btn" onClick={() => setOpen("steps")}>Steps</button>{may && <button className="btn primary" onClick={() => setOpen("make")}>Make the tasks of a quarter</button>}
      </PageHead>
      <TdsNav />
      {(error || q.error) && <div className="alert err" role="alert">{error || errorText(q.error)}</div>}{said && <div className="alert ok" role="status">{said}</div>}
      {d && <form className="row wrap ends two-up" onSubmit={(e) => { e.preventDefault(); set("search", text.trim()); }}>
        <label className="field grow"><span>Client, full TAN, or task</span><input className="input" name="search" value={text} onChange={(e) => { setText(e.target.value); if (!e.target.value) set("search", ""); }} /></label>
        <label className="field"><span>Whose</span><select className="select" aria-label="Whose" value={f.who} onChange={(e) => set("who", e.target.value)}><option value="me">Mine</option><option value="all">Everybody's</option>{d.users.filter((u) => Number(u.value) !== d.me).map((u) => <option key={u.value} value={u.value}>{u.label}</option>)}<option value="none">Nobody's</option></select></label>
        <label className="field"><span>Show</span><select className="select" aria-label="Show" value={f.show || "open"} onChange={(e) => set("show", e.target.value)}>{d.show.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}</select></label>
        <label className="field"><span>Year</span><select className="select" aria-label="Year" value={f.fy} onChange={(e) => set("fy", e.target.value)}><option value="">All years</option>{d.years.map((y) => <option key={y}>{y}</option>)}</select></label>
        <label className="field"><span>Quarter</span><select className="select" aria-label="Quarter" value={f.quarter} onChange={(e) => set("quarter", e.target.value)}><option value="">All</option>{QUARTERS.map((n) => <option key={n}>{n}</option>)}</select></label>
        <button className="btn">Search</button></form>}
      {picked.length > 0 && d && <div className="card row wrap ends" data-picked={picked.length}><b className="grow">{picked.length} picked</b>
        <label className="field"><span>Give to</span><select className="select" aria-label="Give to" value="" onChange={(e) => e.target.value && change(picked, { who: e.target.value === "none" ? "" : e.target.value })}><option value="" />{d.users.map((u) => <option key={u.value} value={u.value}>{u.label}</option>)}<option value="none">Nobody</option></select></label>
        <label className="field"><span>Last day</span><input className="input" type="date" aria-label="New last day" onChange={(e) => { if (/^20\d\d-/.test(e.target.value)) change(picked, { due: e.target.value }); }} /></label>
        <button className="btn" onClick={() => change(picked, { state: "DONE" })}>Done</button><button className="btn" onClick={() => setSkip({ ids: picked, note: "" })}>Not needed</button></div>}
      {!d && !q.error && <div className="muted">Loading…</div>}
      {d && <><div className="muted small" data-total={d.total}>{d.count.open} open{d.count.late > 0 && <>, <b className="minus">{d.count.late} late</b></>}, {d.count.done} done.</div>
        <div className="table-wrap"><table className="list tasks"><thead><tr>{may && <th><input type="checkbox" aria-label="Pick all" checked={all.length > 0 && picked.length === all.length} onChange={() => setPicked(picked.length === all.length ? [] : all)} /></th>}<th>Task</th><th>Client</th><th>Who</th><th>Last day</th><th>State</th></tr></thead>
          <tbody>{d.rows.map(row)}{!d.rows.length && <EmptyRow span={6} title={d.any ? "Nothing here" : "No tasks yet"}>{d.any ? "Nothing fits these filters." : "Make the tasks of a quarter to begin."}</EmptyRow>}</tbody></table></div>
        {d.total > d.rows.length && <div className="row muted small"><span className="grow">{d.from + 1} to {last} of {d.total}</span>{d.from > 0 && <button className="btn sm" onClick={() => set("from", String(Math.max(0, d.from - 200)))}>Back</button>}{last < d.total && <button className="btn sm" onClick={() => set("from", String(last))}>Next {Math.min(200, d.total - last)}</button>}</div>}</>}
      {open === "make" && d && <Make d={d} onClose={() => setOpen("")} onDone={(x) => { setOpen(""); setSaid(x); qc.invalidateQueries({ queryKey: ["tds-tasks"] }); }} />}
      {open === "steps" && <TdsSteps onClose={() => setOpen("")} />}
      {skip && <div className="overlay" onMouseDown={() => setSkip(null)}><form className="modal stack" style={{ gap: 12, width: "min(460px, 94vw)" }} role="dialog" aria-label="Not needed" onMouseDown={(e) => e.stopPropagation()} onSubmit={(e) => { e.preventDefault(); change(skip.ids, { state: "SKIPPED", note: skip.note }); }}>
        <h2>Not needed</h2><label className="field"><span>Why {skip.ids.length === 1 ? "is this task" : "are these tasks"} not needed?</span><input className="input" autoFocus required maxLength={300} value={skip.note} onChange={(e) => setSkip({ ...skip, note: e.target.value })} /></label>
        {error && <div className="alert err" role="alert">{error}</div>}<div className="row"><span className="grow" /><button type="button" className="btn" onClick={() => setSkip(null)}>Cancel</button><button className="btn primary">Save</button></div></form></div>}
    </div>
  );
}
