// Every list of the module: filter in its title, search, sort, columns that can be moved and hidden, bulk actions.
import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useHere, type Col, type ListData } from "./api";
import { exportWindow } from "./files";
import { importWindow } from "./Import";
import { perform } from "./run";
import { CellView, closeWin, Empty, Busy, Ic, openWin, Pick, pop, sure, toast, why, type Entry } from "./ui";

export interface ViewState { view?: string; q?: string; sort?: string; dir?: string; pg?: string }

export default function List({ page, at, set }: { page: string; at: ViewState; set: (x: ViewState) => void }) {
  const here = useHere(), { api, go, client } = here;
  const q = useQuery({ queryKey: ["ac", client, "list", page, at], queryFn: () => api.list(page, { ...at }), placeholderData: (old) => (old?.page === page ? old : undefined) });
  const [sel, setSel] = useState<Set<string>>(new Set()), [find, setFind] = useState(at.q ?? ""), [cur, setCur] = useState(-1), last = useRef(-1), d = q.data;
  useEffect(() => { setSel(new Set()); setCur(-1); }, [page, at.view]);
  useEffect(() => setFind(at.q ?? ""), [at.q, page]);
  const send = (what: string) => perform(here, (v, ok, token) => api.bulk(page, { do: what, keys: [...sel], v, ok, token }), { clear: () => setSel(new Set()) });
  const body = useRef<HTMLTableSectionElement>(null);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.defaultPrevented || /INPUT|TEXTAREA|SELECT/.test((e.target as HTMLElement).tagName) || document.querySelector(".ac .win,.ac .dd,.ac .pop") || !d) return;
      if (e.key === "ArrowDown") setCur((c) => Math.min(c + 1, d.rows.length - 1)); else if (e.key === "ArrowUp") setCur((c) => Math.max(c - 1, 0));
      else if (e.key === "Enter" && cur >= 0 && (e.target as HTMLElement).tagName !== "BUTTON") go(`${page}/${d.rows[cur].id}`);
      else if (e.key === " " && cur >= 0 && (e.target as HTMLElement).tagName !== "BUTTON") tick(cur, !sel.has(d.rows[cur].id), false); else return;
      e.preventDefault();
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  });
  useEffect(() => { body.current?.children[cur]?.scrollIntoView({ block: "nearest" }); }, [cur]);
  if (q.error) return <Empty t="This list cannot be shown" p={why(q.error)} />;
  if (!d) return <Busy on />;
  const cols = d.cols.filter((c) => !c.off), all = d.ids.length > 0 && d.ids.every((i) => sel.has(i));
  const tick = (n: number, on: boolean, range: boolean) => { const s = new Set(sel), from = range && last.current >= 0 ? Math.min(last.current, n) : n, to = range && last.current >= 0 ? Math.max(last.current, n) : n; for (let i = from; i <= to; i++) on ? s.add(d.rows[i].id) : s.delete(d.rows[i].id); last.current = n; setSel(s); };
  const order = (c: string) => set({ ...at, sort: c, dir: String(d.sort === c ? -d.dir : 1), pg: undefined });
  const keep = (c: Col[]) => api.post("seat", { page, cols: c.map((x) => ({ c: x.c, w: x.w ? Math.round(x.w) : undefined, off: x.off || undefined })) }).then(() => here.fresh(), (e) => toast(why(e), true));
  const views = (): Entry[] => [
    ...d.views.map((v): Entry => ({ text: v.name, on: v.name === d.view, k: String(v.n), do: () => set({ view: v.name }) })), "--",
    { text: "New Custom View", ic: "plus", do: () => viewWindow(d) },
    ...(d.views.find((v) => v.name === d.view)?.mine ? [{ text: `Delete the view "${d.view}"`, ic: "trash", do: () => sure("Delete the view", `Delete the view "${d.view}"? The records stay.`, "Delete", () => api.post("seat", { page, view: { name: d.view, delete: 1 } }).then(() => { set({}); here.fresh(); }, (e) => toast(why(e), true))) } as Entry] : []),
  ];
  const viewWindow = (x: ListData) => { const id = openWin("New Custom View", <CustomView d={x} done={(name) => { closeWin(id); here.fresh(); set({ view: name }); }} />, { w: 680 }); };
  const menu = (): Entry[] => [
    { h: "Sort by" }, ...d.sorts.filter((c) => d.cols.some((x) => x.c === c)).map((c): Entry => ({ text: c, on: d.sort === c, k: d.sort === c ? (d.dir > 0 ? "up" : "down") : undefined, do: () => order(c) })), "--",
    { text: "Customize Columns", ic: "gear", do: () => { const id = openWin("Customize Columns", <Columns cols={d.cols} save={(c) => { closeWin(id); keep(c); }} />, { w: 420 }); } },
    ...d.menu.map((m): Entry => ({ text: m, do: () => listMenu(m) })),
  ];
  const listMenu = (m: string) => {
    if (m === "Refresh List") { here.fresh(); toast("List refreshed"); }
    else if (m === "Reset Column Width") keep(d.cols.map((c) => ({ ...c, w: undefined })));
    else if (m.startsWith("Import")) importWindow(here, page, m);
    else if (m.startsWith("Export")) exportWindow(here, page, m, d, at);
    else if (m === "Preferences") go(`settings/${encodeURIComponent(d.title)}`);
    else if (m === "Manage Custom Fields") go(`settings/Custom Fields?page=${page}`);
    else if (m === "Record Bulk Payment") go("payments/new?bulk=1");
    else perform(here, (v, ok, token) => api.post("tool", { page, do: m, v, ok, token }));
  };
  return (
    <>
      <div className="ph">
        <h1><button type="button" aria-haspopup="menu" onClick={(e) => pop(e.currentTarget, views())}>{d.view} <Ic n="down" /></button></h1><div className="grow" />
        {page === "assets" && d.menu.includes("Run depreciation") && <button type="button" className="btn" onClick={() => listMenu("Run depreciation")}>Run depreciation</button>}
        {page === "bills" && d.menu.includes("Record Bulk Payment") && <button type="button" className="btn" onClick={() => go("payments/new?bulk=1")}>Record Bulk Payment</button>}
        {d.new && <button type="button" className="btn main" title="New (Alt+N)" onClick={() => go(`${page}/new`)}><Ic n="plus" />New</button>}
        <button type="button" className="btn" aria-label="More" onClick={(e) => pop(e.currentTarget, menu(), { right: true })}><Ic n="dots" /></button>
      </div>
      {sel.size ? <div className="bulk">{d.bulk.map((b) => <button type="button" key={b} className="btn sm" onClick={() => send(b)}>{b}</button>)}<span className="sp" /><b>{sel.size} selected</b><button type="button" className="btn link" onClick={() => setSel(new Set())}>Clear</button></div>
        : <div className="tools"><form className="find" style={{ maxWidth: 280, height: 31 }} onSubmit={(e) => { e.preventDefault(); set({ ...at, q: find.trim() || undefined, pg: undefined }); }}><input placeholder="Search in this list" aria-label="Search in this list" value={find} onChange={(e) => { setFind(e.target.value); if (!e.target.value && at.q) set({ ...at, q: undefined, pg: undefined }); }} /></form><span className="grey">{d.n} {d.n === 1 ? "record" : "records"}</span></div>}
      <Busy on={q.isPlaceholderData} />
      {!d.n ? <Empty t={d.all ? "Nothing in this view" : `No ${d.title.toLowerCase()} yet`} p={d.all ? "Choose another view above, or clear the search." : "Make the first one, or bring them in from Excel or Tally."}>{d.new && !d.all && <><button type="button" className="btn main" onClick={() => go(`${page}/new`)}>New {d.one}</button> {d.menu.some((m) => m.startsWith("Import")) && <button type="button" className="btn" onClick={() => listMenu(d.menu.find((m) => m.startsWith("Import"))!)}>Import</button>}</>}</Empty> : (
        <div className="ofl"><table className="t">
          <thead><tr><th className="ck"><input type="checkbox" aria-label="Select all" checked={all} onChange={(e) => setSel(e.target.checked ? new Set(d.ids) : new Set())} /></th>
            {cols.map((c) => <Head key={c.c} c={c} sort={d.sort === c.c ? d.dir : 0} order={() => order(c.c)} size={(w) => keep(d.cols.map((x) => (x.c === c.c ? { ...x, w } : x)))} drop={(from) => { const rest = d.cols.filter((x) => x.c !== from), i = rest.findIndex((x) => x.c === c.c), moved = d.cols.find((x) => x.c === from)!; rest.splice(d.cols.findIndex((x) => x.c === from) < d.cols.findIndex((x) => x.c === c.c) ? i + 1 : i, 0, moved); keep(rest); }} />)}</tr></thead>
          <tbody ref={body}>{d.rows.map((r, n) => <tr key={r.id} className="go" style={n === cur ? { background: "var(--pick)" } : undefined} onClick={() => !getSelection()?.toString() && go(`${page}/${r.id}${at.view ? `?view=${encodeURIComponent(at.view)}` : ""}`)}>
            <td className="ck" onClick={(e) => e.stopPropagation()}><input type="checkbox" aria-label={`Select line ${n + 1}`} checked={sel.has(r.id)} onChange={() => undefined} onClick={(e) => tick(n, !sel.has(r.id), e.shiftKey)} /></td>
            {r.v.map((c, i) => <td key={i} className={cols[i]?.r ? "r" : ""} style={cols[i]?.w ? { maxWidth: cols[i].w, overflowWrap: "anywhere" } : undefined}><CellView c={c} /></td>)}</tr>)}</tbody>
        </table></div>
      )}
      {d.n > d.per && <div className="tools"><span className="sp" /><button type="button" className="btn sm" disabled={!d.pg} onClick={() => set({ ...at, pg: String(d.pg - 1) })}>Before</button><span>{d.pg * d.per + 1} - {Math.min(d.n, (d.pg + 1) * d.per)} of {d.n}</span><button type="button" className="btn sm" disabled={(d.pg + 1) * d.per >= d.n} onClick={() => set({ ...at, pg: String(d.pg + 1) })}>Next</button></div>}
    </>
  );
}

function Head({ c, sort, order, size, drop }: { c: Col; sort: number; order: () => void; size: (w: number) => void; drop: (from: string) => void }) {
  const ref = useRef<HTMLTableCellElement>(null), [w, setW] = useState<number | undefined>(c.w);
  useEffect(() => setW(c.w), [c.w]);
  const pull = (e: React.PointerEvent) => {
    e.preventDefault(); e.stopPropagation();
    const x0 = e.clientX, w0 = ref.current!.offsetWidth; let now = w0;
    const move = (m: PointerEvent) => { now = Math.max(60, w0 + m.clientX - x0); setW(now); };
    const end = () => { window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", end); if (now !== w0) size(now); };
    window.addEventListener("pointermove", move); window.addEventListener("pointerup", end);
  };
  return (
    <th ref={ref} className={`so ${c.r ? "r" : ""}`} style={w ? { width: w, minWidth: w } : undefined} aria-sort={sort > 0 ? "ascending" : sort < 0 ? "descending" : undefined} draggable onDragStart={(e) => e.dataTransfer.setData("text/plain", c.c)} onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); const from = e.dataTransfer.getData("text/plain"); if (from && from !== c.c) drop(from); }}>
      <span role="button" tabIndex={0} onClick={order} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); order(); } }}>{c.c}{sort ? (sort > 0 ? " (up)" : " (down)") : ""}</span><span className="gr" onPointerDown={pull} onClick={(e) => e.stopPropagation()} />
    </th>
  );
}

function Columns({ cols, save }: { cols: Col[]; save: (c: Col[]) => void }) {
  const [c, setC] = useState(cols);
  const move = (n: number, by: number) => { const x = [...c], [y] = x.splice(n, 1); x.splice(n + by, 0, y); setC(x); };
  return (
    <form onSubmit={(e) => { e.preventDefault(); if (c.every((x) => x.off)) { toast("Keep at least one column", true); return; } save(c); }}>
      <p className="note" style={{ marginTop: 0 }}>Ticked columns are shown. The order is kept for you only.</p>
      {c.map((x, n) => <div key={x.c} className="todo" style={{ padding: "3px 0" }}><label className="tick" style={{ flex: 1, paddingTop: 0 }}><input type="checkbox" checked={!x.off} onChange={(e) => setC(c.map((y) => (y === x ? { ...y, off: !e.target.checked } : y)))} />{x.c}</label><button type="button" className="ib" aria-label={`${x.c} up`} disabled={!n} onClick={() => move(n, -1)}><Ic n="up" /></button><button type="button" className="ib" aria-label={`${x.c} down`} disabled={n === c.length - 1} onClick={() => move(n, 1)}><Ic n="down" /></button></div>)}
      <button className="btn main" style={{ marginTop: 12 }}>Save</button>
    </form>
  );
}

const TESTS = ["is", "is not", "starts with", "contains", "does not contain", "is empty", "is not empty", "is more than", "is less than"];
function CustomView({ d, done }: { d: ListData; done: (name: string) => void }) {
  const { api } = useHere();
  const [cols, setCols] = useState(d.cols.filter((c) => !c.off).map((c) => c.c)), [users, setUsers] = useState<string[]>([]), here = useHere();
  const [name, setName] = useState(""), [fav, setFav] = useState(false), [who, setWho] = useState("Only Me"), [pattern, setPattern] = useState(""), [lines, setLines] = useState([{ f: d.cols[0].c, c: "contains", v: "" }]);
  const one = (n: number, x: Partial<(typeof lines)[0]>) => setLines(lines.map((l, i) => (i === n ? { ...l, ...x } : l)));
  const save = async (e: React.FormEvent) => { e.preventDefault(); try { await api.post("seat", { page: d.page, view: { name, fav, who, lines, pattern, cols, users } }); toast("The view is saved"); done(name.trim()); } catch (x) { toast(why(x), true); } };
  return (
    <form onSubmit={save}>
      <div className="f must"><label htmlFor="cvn">Name*</label><div><input id="cvn" className="in" autoFocus value={name} onChange={(e) => setName(e.target.value)} /><label className="tick"><input type="checkbox" checked={fav} onChange={(e) => setFav(e.target.checked)} />Mark as Favorite</label></div></div>
      <h3 style={{ marginTop: 12 }}>Define the criteria</h3>
      {lines.map((l, n) => <div key={n} style={{ display: "grid", gridTemplateColumns: "22px 1fr 150px 1fr 28px", gap: 6, marginBottom: 6, alignItems: "center" }}><span className="grey">{n + 1}</span><Pick label="Field" text={l.f} v={l.f} opts={d.cols.map((c) => [c.c, c.c])} take={(f) => one(n, { f })} /><Pick label="Condition" text={l.c} v={l.c} opts={TESTS.map((t) => [t, t])} take={(c) => one(n, { c })} /><input className="in" aria-label="Value" value={l.v} disabled={/empty/.test(l.c)} onChange={(e) => one(n, { v: e.target.value })} /><button type="button" className="ib" aria-label="Remove" disabled={lines.length < 2} onClick={() => setLines(lines.filter((_, i) => i !== n))}><Ic n="x" /></button></div>)}
      <button type="button" className="btn link" onClick={() => setLines([...lines, { f: d.cols[0].c, c: "contains", v: "" }])}>+ Add Criterion</button>
      {lines.length > 1 && <div className="f"><label htmlFor="cvp">Criteria Pattern</label><div><input id="cvp" className="in" placeholder={lines.map((_, i) => i + 1).join(" AND ")} value={pattern} onChange={(e) => setPattern(e.target.value)} /><small>Numbers with AND, OR and brackets, such as (1 AND 2) OR 3</small></div></div>}
      <div className="f"><label>Share With</label><div className="seg">{["Only Me", "Chosen Users", "Everyone"].map((x) => <label key={x}><input type="radio" name="who" checked={who === x} onChange={() => setWho(x)} />{x}</label>)}</div></div>
      {who === "Chosen Users" && <div className="f"><label>Users</label><div>{users.map((u) => <span key={u} className="chip" style={{ marginRight: 5 }}>{u} <a aria-label={`Remove ${u}`} onClick={() => setUsers(users.filter((x) => x !== u))}>x</a></span>)}<Pick label="Add a user" text="" ph="Add a user" v="" load={() => here.api.pick("user", "")} take={(u) => u && !users.includes(u) && setUsers([...users, u])} /></div></div>}
      <div className="f"><label>Columns to show</label><div className="seg">{d.cols.map((c) => <label key={c.c}><input type="checkbox" checked={cols.includes(c.c)} onChange={(e) => setCols(e.target.checked ? [...cols, c.c] : cols.filter((x) => x !== c.c))} />{c.c}</label>)}</div></div>
      <button className="btn main" style={{ marginTop: 10 }}>Save</button>
    </form>
  );
}
