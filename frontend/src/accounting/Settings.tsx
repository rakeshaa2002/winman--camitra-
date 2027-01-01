// The settings of a client: the list at the left, and one page made of the blocks that the server names.
import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import type { PageProps } from "./Books";
import type { Answer, Block, Cell, Here, ListData, WinField } from "./api";
import { PaperView } from "./Blocks";
import { exportWindow, importWindow, tallyWindow } from "./files";
import { guard } from "./Form";
import { Grid, perform, Switch, WinControl, type GridRow } from "./run";
import { Busy, CellView, closeWin, Empty, Ic, openWin, pop, sure, why } from "./ui";

interface Page { page: string; groups: [string, string[]][]; can: boolean; save: boolean; buttons: string[]; blocks: Block[]; go?: string }
type Edits = Record<string, unknown>;
interface Z { here: Here; can: boolean; edits: Edits; texts: Record<string, string>; edit: (k: string, v: unknown, text?: string) => void; run: (what: string, key?: string) => void }
const address = (page: string) => `settings/${encodeURIComponent(page)}`;

export default function Settings({ path, query, here }: PageProps) {
  const name = path[0] ?? "", asked = useMemo(() => ({ ...query, page: name || "Organisation Profile", of: query.page }), [name, query]);
  const q = useQuery({ queryKey: ["ac", here.client, "settings", asked], retry: false, placeholderData: (o) => o, queryFn: () => here.api.get<Page>("settings", name === "Custom Fields" ? { page: name, of: query.page } : asked) });
  const at = `${name}|${query.page ?? ""}|${query.role ?? ""}`;
  const [edits, setEdits] = useState<Edits>({}), [texts, setTexts] = useState<Record<string, string>>({}), dirty = useRef(false), d = q.data, [menu, setMenu] = useState(false);
  const clean = () => { dirty.current = false; setEdits({}); setTexts({}); };
  useEffect(() => { clean(); setMenu(false); }, [at]);
  // what was typed stays on the screen until the saved figures have come
  useEffect(() => { if (!dirty.current) { setEdits({}); setTexts({}); } }, [q.dataUpdatedAt]);
  useEffect(() => { if (d?.go) here.go(d.go, true); }, [d?.go]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { const g = (to: () => void) => { if (!dirty.current) return false; sure("Leave this page?", "What you changed is not saved.", "Leave", () => { dirty.current = false; to(); }); return true; }; guard.ask = g; return () => { if (guard.ask === g) guard.ask = null; }; });
  const edit = (k: string, v: unknown, text?: string) => { dirty.current = true; setEdits((o) => ({ ...o, [k]: v })); if (text !== undefined) setTexts((o) => ({ ...o, [k]: text })); };
  const run = (what: string, key = "") => {
    const go = () => perform(here, (v, ok, token) => here.api.post<Answer>("settings", { page: d!.page, do: what, key, v, ok, token }));
    if (dirty.current) sure("Not saved yet", "What you changed on this page is not saved. Go on without it?", "Go on", () => { clean(); go(); }); else go();
  };
  const save = () => {
    if (!d?.save) return;
    const all: Edits = {};
    for (const b of d.blocks) {
      if (b.b === "fields" && !b.fixed) for (const f of b.rows as WinField[]) if (!["show", "grey"].includes(f.k)) all[f.key] = edits[f.key] ?? (f.k === "grid" ? (f as unknown as { rows: string[][] }).rows : f.v);
      if (b.b === "modules") for (const m of b.rows) all[m.key] = edits[m.key] ?? m.v;
      if (b.b === "grid") all[b.key] = ((edits[b.key] as GridRow[] | undefined) ?? b.rows).map((r: GridRow) => ({ key: r.key, v: r.v }));
      if (b.b === "template") all.template = edits.template ?? b.v;
      if (b.b === "roles") Object.assign(all, { role: b.sel, parts: edits.parts ?? b.parts, more: edits.more ?? b.more.filter((x: [string, boolean]) => x[1]).map((x: [string, boolean]) => x[0]), ticks: edits.ticks ?? b.ticks.filter((x: [string, boolean]) => x[1]).map((x: [string, boolean]) => x[0]) });
    }
    perform(here, (v, ok, token) => here.api.post<Answer>("settings", { page: d.page, do: "Save", v: { ...all, ...v }, ok, token }), { done: () => { dirty.current = false; } });
  };
  const kept = useRef(save); kept.current = save;
  useEffect(() => { const k = (e: KeyboardEvent) => { if (e.altKey && e.key.toLowerCase() === "s" && !document.querySelector(".ac .win")) { e.preventDefault(); (document.activeElement as HTMLElement | null)?.blur(); setTimeout(() => kept.current()); } }; window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k); }, []);
  if (q.error && !d) return <Empty t="This page cannot be shown" p={why(q.error)}><button type="button" className="btn" onClick={() => here.go("home")}>Home</button></Empty>;
  if (!d) return <Busy on />;
  const now = q.error ? name : d.page, z: Z = { here, can: d.can, edits, texts, edit, run };
  return (
    <div className={`set ${menu ? "open" : ""}`}>
      <Busy on={q.isFetching && q.isPlaceholderData} />
      <aside aria-label="Settings">{d.groups.map(([h, l]) => <div key={h}><h3>{h}</h3>{l.map((x) => <button type="button" key={x} className={x === now ? "on" : ""} aria-current={x === now ? "page" : undefined} onClick={() => here.go(address(x))}>{x}</button>)}</div>)}</aside>
      <div>
        <div className="ph"><button type="button" className="btn sm setmenu" onClick={() => setMenu(!menu)}>All settings</button><h1>{now}</h1><div className="grow" />
          {!q.error && d.buttons.map((b) => <button type="button" key={b} className={`btn ${d.save ? "" : "main"}`} onClick={() => run(b)}>{b}</button>)}
          {!q.error && d.save && <button type="button" className="btn main" title="Alt+S" onClick={() => { (document.activeElement as HTMLElement | null)?.blur(); setTimeout(() => kept.current()); }}>Save</button>}</div>
        {q.error ? <Empty t="This page cannot be shown" p={why(q.error)} /> : d.blocks.map((b, n) => <One key={`${d.page}${n}`} b={b} z={z} />)}
      </div>
    </div>
  );
}

const Note = ({ t }: { t: string }) => <p className="note setnote">{t}</p>;

function One({ b, z }: { b: Block; z: Z }) {
  const { here, run, edit, edits } = z;
  switch (b.b) {
    case "note": return <Note t={b.t} />;
    case "warn": return <div className="pad0"><div className="warn bad">{b.t}</div></div>;
    case "ok": return <div className="pad0"><div className="warn ok">{b.t}</div></div>;
    case "danger": return <div className="pad0" style={{ paddingBottom: 20 }}><div className="warn"><span style={{ flex: 1 }}>{b.t}</span>{z.can && <button type="button" className="btn sm" onClick={() => run(b.do)}>{b.do}</button>}</div></div>;
    case "modules": return <div className="pad" style={{ maxWidth: 860, paddingBottom: 0 }}><h2>{b.t}</h2><p className="note">{b.note}</p>{b.rows.map((m: { key: string; l: string; help: string; v: boolean }) => { const on = !!(edits[m.key] ?? m.v); return <div key={m.key} className="todo"><Switch on={on} label={m.l} off={!z.can} set={() => edit(m.key, !on)} /><span><b style={{ fontWeight: 500 }}>{m.l}</b><br /><small>{m.help}</small></span></div>; })}</div>;
    case "fields": return <Fields b={b} z={z} />;
    case "grid": return <div className="pad setgrid">{b.t && <h3>{b.t}</h3>}<Grid cols={b.cols} rows={(edits[b.key] as GridRow[] | undefined) ?? b.rows} set={(r) => edit(b.key, r)} add={b.add} today={here.frame.today} foot={edits[b.key] ? footOf(b, edits[b.key] as GridRow[]) : b.foot} linktext={b.linktext} off={!z.can} /></div>;
    case "table": return <Table b={b} z={z} />;
    case "tabs": return <div className="tabs" role="tablist">{b.rows.map(([t, to, on]: [string, string, boolean]) => <button type="button" role="tab" key={t} aria-selected={on} className={on ? "on" : ""} onClick={() => here.go(to)}>{t}</button>)}</div>;
    case "links": return b.rows.length ? <div className="pad0 setlinks">{b.rows.map(([t, to]: [string, string]) => <a key={t} role="link" tabIndex={0} onClick={() => go(here, to)} onKeyDown={(e) => e.key === "Enter" && go(here, to)}>{t}</a>)}</div> : null;
    case "buttons": return <div className="pad0" style={{ paddingTop: 12 }}>{b.t && <h3>{b.t}</h3>}<div className="setbtns">{b.rows.map(([what, key, t]: string[]) => <button type="button" key={key + t} className="btn sm" disabled={!z.can} onClick={() => run(what, key)}>{t}</button>)}</div></div>;
    case "keys": return <p className="note setnote">{b.t}: {b.rows.map((k: string) => <kbd key={k}>{k}</kbd>)}</p>;
    case "template": return <Template b={b} z={z} />;
    case "roles": return <Roles b={b} z={z} />;
    case "tally": return <Tally b={b} z={z} />;
    case "imports": return <Imports b={b} here={here} />;
    case "exports": return <div className="pad setbtns">{b.rows.map(([p, t]: string[]) => <button type="button" key={p} className="btn" onClick={() => exportWindow(here, p, `Export ${t}`, { title: t, n: 0 } as unknown as ListData, {})}>{t}</button>)}</div>;
    default: return null;
  }
}
/** An address inside the books, or one of CA Mitra itself. */
const go = (here: Here, to: string) => { if (to.startsWith("/")) { if (!guard.ask?.(() => location.assign(to))) location.assign(to); } else here.go(to); };
/** The server adds up; what is typed but not saved has no sum yet. */
const footOf = (b: Block, rows: GridRow[]) => (b.foot && rows ? [["The sums are worked out when you save", ...b.cols.slice(1).map(() => "")]] : undefined);

function Fields({ b, z }: { b: Block; z: Z }) {
  return <div className={`pad setfields ${b.wide ? "wide" : ""}`}>{(b.rows as (WinField & { rows?: string[][] })[]).map((f) => {
    const v = f.key in z.edits ? z.edits[f.key] : f.k === "grid" ? f.rows : f.v, text = z.texts[f.key] ?? f.text ?? String(v ?? "");
    return <div key={f.key} className={`f ${f.must ? "must" : ""}`}><label>{f.l}{f.must ? "*" : ""}</label><fieldset disabled={!z.can}><WinControl f={f} v={v} text={text} set={(x, t) => z.edit(f.key, x, t)} here={z.here} /></fieldset></div>;
  })}</div>;
}

interface TRow { key?: string; v: Cell[]; sw?: boolean; menu?: string[]; go?: string }
function Table({ b, z }: { b: Block; z: Z }) {
  const rows = b.rows as TRow[], sw = rows.some((r) => r.sw !== undefined), menu = rows.some((r) => r.menu?.length), cols = (b.cols as (string | [string, number])[]).map((c) => (typeof c === "string" ? [c, 0] : c) as [string, number]);
  return <div className="settable">{b.t && <h3 className="pad0" style={{ marginTop: 18 }}>{b.t}</h3>}
    {!rows.length ? <p className="note setnote">{b.empty ?? "Nothing here yet"}</p> : <div className="ofl"><table className="t"><thead><tr>{sw && <th>On</th>}{cols.map(([c, r]) => <th key={c} className={r ? "r" : ""}>{c}</th>)}{menu && <th className="ck" />}</tr></thead>
      <tbody>{rows.map((r, n) => <tr key={r.key ?? n} className={r.go ? "go" : ""} tabIndex={r.go ? 0 : undefined} onClick={() => r.go && z.here.go(r.go)} onKeyDown={(e) => e.key === "Enter" && e.target === e.currentTarget && r.go && z.here.go(r.go)}>
        {sw && <td onClick={(e) => e.stopPropagation()}>{r.sw !== undefined && <Switch on={r.sw} label={String(typeof r.v[0] === "object" ? r.v[0].t : r.v[0])} off={!z.can} set={() => z.run(`switch ${b.act}`, r.key)} />}</td>}
        {r.v.map((c, i) => <td key={i} className={cols[i]?.[1] ? "r" : ""}>{i === 0 ? <b style={{ fontWeight: 500 }}><CellView c={c} /></b> : <CellView c={c} />}</td>)}
        {menu && <td className="ck" onClick={(e) => e.stopPropagation()}>{!!r.menu?.length && z.can && <button type="button" className="btn sm" aria-label={`More, ${typeof r.v[0] === "object" ? r.v[0].t : r.v[0]}`} aria-haspopup="menu" onClick={(e) => pop(e.currentTarget, r.menu!.map((m) => ({ text: m, do: () => z.run(m, r.key) })), { right: true })}><Ic n="dots" /></button>}</td>}</tr>)}</tbody></table></div>}</div>;
}

// ------------------------------------------------ the template of the papers
interface Look { off: string[]; names: Record<string, string>; [k: string]: unknown }
function Template({ b, z }: { b: Block; z: Z }) {
  const t = (z.edits.template as Look | undefined) ?? (b.v as Look), [paper, setPaper] = useState<Block | null>(b.paper), [bad, setBad] = useState(""), timer = useRef(0);
  const change = (x: Partial<Look>) => {
    const next = { ...t, ...x } as Look;
    z.edit("template", next);
    clearTimeout(timer.current);
    timer.current = window.setTimeout(() => z.here.api.post<{ paper: Block | null }>("settings", { page: "Invoice Templates", do: "Preview", v: next }).then((r) => { setPaper(r.paper); setBad(""); }, (e) => setBad(why(e))), 350);
  };
  useEffect(() => { if (!z.edits.template) setPaper(b.paper); }, [b.paper, z.edits.template]);
  useEffect(() => () => clearTimeout(timer.current), []);
  return <div className="settpl"><div className="pad"><fieldset disabled={!z.can}>
    {(b.parts as [string, string[], [string, string, string, string[]?][]][]).map(([h, l, rows], n) => <details key={h} open={n < 2}><summary>{h}</summary>
      {rows.map(([k, label, kind, opts]) => <div key={k} className="f"><label>{label}</label><div><WinControl here={z.here} f={{ key: k, l: label, k: kind, v: t[k], opts }} v={t[k]} text={String(t[k] ?? "")} set={(x) => change({ [k]: x })} /></div></div>)}
      {l.map((x) => <label key={x} className="tick"><input type="checkbox" checked={!t.off.includes(x)} onChange={(e) => change({ off: e.target.checked ? t.off.filter((y) => y !== x) : [...t.off, x] })} />{x}</label>)}</details>)}
    <details><summary>Own names of the labels</summary>{(b.labels as string[]).map((l) => <div key={l} className="f"><label>{l}</label><input className="in" aria-label={`Own name of ${l}`} placeholder={l} value={t.names[l] ?? ""} onChange={(e) => change({ names: { ...t.names, [l]: e.target.value } })} /></div>)}</details></fieldset>
    <p className="note">Holds for: {(b.kinds as string[]).join(", ")}. The title is the one of the invoice.</p></div>
    <div className="setpaper">{bad && <div className="warn bad" style={{ margin: 12 }}>{bad}</div>}{paper ? <PaperView p={paper} /> : <Empty t="No invoice yet" p="When there is an invoice, it is shown here with this template." />}</div></div>;
}

// ------------------------------------------------ roles and rights
interface Part { part: string; cols: string[]; rows: { l: string; on: boolean[] }[] }
function Roles({ b, z }: { b: Block; z: Z }) {
  const parts = (z.edits.parts as Part[] | undefined) ?? (b.parts as Part[]), off = b.ready || !z.can;
  const on = (k: "more" | "ticks") => (z.edits[k] as string[] | undefined) ?? (b[k] as [string, boolean][]).filter((x) => x[1]).map((x) => x[0]);
  const flip = (k: "more" | "ticks", x: string) => z.edit(k, on(k).includes(x) ? on(k).filter((y) => y !== x) : [...on(k), x]);
  const tick = (p: number, r: number, c: number, v: boolean) => z.edit("parts", parts.map((x, i) => (i !== p ? x : { ...x, rows: x.rows.map((y, n) => {
    if (n !== r) return y;
    const full = x.cols.indexOf("Full Access"), four = x.cols.map((t, j) => (["View", "Create", "Edit", "Delete"].includes(t) ? j : -1)).filter((j) => j >= 0), see = x.cols.indexOf("View"), now = [...y.on];
    now[c] = v;
    if (c === full) four.forEach((j) => { now[j] = v; }); else if (v && see >= 0) now[see] = true; else if (!v && c === see) now.fill(false);
    if (full >= 0) now[full] = four.every((j) => now[j]);
    return { ...y, on: now };
  }) })));
  const latest = useRef(on); latest.current = on;
  const more = () => { const Win = () => { const [, again] = useState(0); return <><p className="note" style={{ marginTop: 0 }}>These hold for the whole role.</p>{(b.more as [string, boolean][]).map(([x]) => <label key={x} className="tick"><input type="checkbox" disabled={off} checked={latest.current("more").includes(x)} onChange={() => { flip("more", x); setTimeout(() => again((n) => n + 1)); }} />{x}</label>)}</>; };
    const id: number = openWin("More Permissions", <Win />, { w: 480, foot: <button type="button" className="btn main" onClick={() => closeWin(id)}>OK</button> }); };
  return <div className="pad">
    <div className="setbtns" role="tablist" aria-label="Roles">{(b.roles as string[]).map((r) => <button type="button" role="tab" aria-selected={r === b.sel} key={r} className={`btn sm ${r === b.sel ? "main" : ""}`} onClick={() => z.here.go(`settings/Roles?role=${encodeURIComponent(r)}`)}>{r}</button>)}</div>
    <p><b>{b.sel}</b>: {b.note} {(b.menu as string[]).map((m) => <button type="button" key={m} className="btn sm" style={{ marginLeft: 6 }} onClick={() => z.run(m, b.sel)}>{m}</button>)}</p>
    {b.ready && <p className="note">A ready role stays as it is. With New Role you make a copy of it, and change the copy.</p>}
    {parts.map((p, i) => <div key={p.part}><h3 style={{ marginTop: 16 }}>{p.part}</h3><div className="ofl"><table className="t tight rights"><thead><tr><th style={{ width: 280 }} />{p.cols.map((c) => <th key={c} className="c">{c}</th>)}<th /></tr></thead>
      <tbody>{p.rows.map((r, n) => <tr key={r.l}><td>{r.l}</td>{p.cols.map((c, j) => <td key={c} className="c"><input type="checkbox" disabled={off} checked={!!r.on[j]} aria-label={`${r.l}, ${c}`} onChange={(e) => tick(i, n, j, e.target.checked)} /></td>)}<td><button type="button" className="btn link" onClick={more}>More Permissions</button></td></tr>)}</tbody></table></div></div>)}
    <h3 style={{ marginTop: 20 }}>Single rights</h3>{(b.ticks as [string, boolean][]).map(([x]) => <label key={x} className="tick"><input type="checkbox" disabled={off} checked={on("ticks").includes(x)} onChange={() => flip("ticks", x)} />{x}</label>)}
  </div>;
}

// ------------------------------------------------ data from outside
function Tally({ b, z }: { b: Block; z: Z }) {
  return <div className="pad" style={{ maxWidth: 980 }}><div className="steps">{["Files", "Ledgers and groups", "Check", "Import"].map((s, i) => <span key={s} className={i ? "" : "on"}><i>{i + 1}</i>{s}</span>)}</div>
    <div className="setduo"><div><h2>What comes over</h2><ul>{b.take.map((x: string) => <li key={x}>{x}</li>)}</ul><h2>Files</h2><ul>{b.files.map((x: string) => <li key={x}>{x}</li>)}</ul><button type="button" className="btn main" disabled={!z.can} onClick={() => tallyWindow(z.here)}>Choose Files</button><p className="note">{b.note}</p></div>
      <div><h2>Groups of Tally</h2><table className="t tight"><thead><tr><th>Tally group</th><th>Account Type here</th></tr></thead><tbody>{b.groups.map((g: string[]) => <tr key={g[0]}><td>{g[0]}</td><td>{g[1]}</td></tr>)}</tbody></table></div></div></div>;
}
function Imports({ b, here }: { b: Block; here: Here }) {
  useEffect(() => { if (b.open) importWindow(here, "", b.open); }, [b.open]); // eslint-disable-line react-hooks/exhaustive-deps
  return <div className="pad setbtns">{b.rows.map((x: string) => <button type="button" key={x} className="btn" onClick={() => importWindow(here, "", x)}>{x}</button>)}</div>;
}
