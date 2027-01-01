// The books of one client: menu at the left, bar on top, and the page that the address names.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState, type ComponentType } from "react";
import { useLocation, useNavigate, useParams } from "react-router-dom";
import { ApiError } from "../api";
import { books, firmPage, HereContext, type Frame, type Here } from "./api";
import "./accounting.css";
import { Bulk, Fx, Locking, Vouchers } from "./Accountant";
import Banking from "./Banking";
import { Gst, Tds } from "./Connect";
import Documents from "./Documents";
import Form, { guard } from "./Form";
import Home from "./Home";
import List, { type ViewState } from "./List";
import Record from "./Record";
import Reports from "./Reports";
import Final from "./Final";
import Settings from "./Settings";
import YearEnd from "./YearEnd";
import Weekly from "./Weekly";
import { Busy, closeAll, closePop, Empty, Ic, Overlays, pop, toast, why } from "./ui";

export interface PageProps { path: string[]; query: Record<string, string>; here: Here }
/** Pages with a screen of their own; every other name is a list with records and a form. */
const OWN: Record<string, ComponentType<PageProps>> = { banking: Banking, vouchers: Vouchers, bulk: Bulk, fx: Fx, locking: Locking, reports: Reports, gst: Gst, tds: Tds, documents: Documents, weekly: Weekly, settings: Settings, yearend: YearEnd, final: Final };
const SIGN: Record<string, string> = { Home: "home", Items: "box", Banking: "bank", Sales: "cart", Purchases: "bag", "Time Tracking": "clock", Accountant: "calc", "GST and TDS": "tax", Documents: "folder", Reports: "chart", Settings: "gear" };

export default function Books() {
  const { client = "", "*": rest = "" } = useParams(), id = Number(client), nav = useNavigate(), loc = useLocation(), qc = useQueryClient();
  const api = useMemo(() => books(id), [id]);
  const f = useQuery({ queryKey: ["ac", id, "frame"], queryFn: api.frame, retry: false, staleTime: 15_000 });
  const query = useMemo(() => Object.fromEntries(new URLSearchParams(loc.search)), [loc.search]);
  const go = useCallback((to: string, replace = false) => { const act = () => { closeAll(); nav(`/accounting/${id}/${to}`, { replace }); }; if (replace || !guard.ask?.(act)) act(); }, [id, nav]);
  const fresh = useCallback(() => void qc.invalidateQueries({ queryKey: ["ac"] }), [qc]);
  const here = useMemo<Here | null>(() => (f.data ? { client: id, api, frame: f.data, go, toast, fresh } : null), [f.data, id, api, go, fresh]);
  useEffect(() => { closePop(); }, [loc.pathname]);
  useEffect(() => { if (f.data) document.title = `${f.data.short} - Accounting, CA Mitra`; return () => { document.title = "CA Mitra"; }; }, [f.data]);
  if (f.error) return <div className="ac"><Empty t="These books cannot be opened" p={why(f.error)}>{f.error instanceof ApiError && f.error.code === "no_books" && <button type="button" className="btn main" onClick={() => nav(`/accounting/new?client=${id}`)}>Set up the books</button>} <button type="button" className="btn" onClick={() => nav("/accounting")}>All clients</button></Empty></div>;
  if (!here) return <div className="ac"><Busy on /></div>;
  const path = rest.split("/").filter(Boolean).map(decodeURIComponent);
  if (!path.length) path.push(here.frame.home);
  return <HereContext.Provider value={here}><Shell here={here} path={path} query={query} /><Overlays /></HereContext.Provider>;
}

function Shell({ here, path, query }: { here: Here; path: string[]; query: Record<string, string> }) {
  const { frame: d, go } = here, page = path[0], [nav, setNav] = useState(false), main = useRef<HTMLElement>(null), lists = useRef<Record<string, ViewState>>({});
  const [find, setFind] = useState("Invoices"), [text, setText] = useState(""), box = useRef<HTMLInputElement>(null);
  const group = d.nav.find((n) => n.sub?.some((s) => s.page === page))?.text;
  const [open, setOpen] = useState<Record<string, boolean>>({ Sales: true, Accountant: true });
  useEffect(() => { if (group) setOpen((o) => (o[group] ? o : { ...o, [group]: true })); setNav(false); }, [group, page]);
  useEffect(() => { main.current?.scrollTo(0, 0); }, [path.join("/")]); // eslint-disable-line react-hooks/exhaustive-deps
  const makes = d.nav.some((n) => n.sub?.some((s) => s.page === page && s.new));
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.defaultPrevented) return;
      if (e.altKey && e.key.toLowerCase() === "n" && !document.querySelector(".ac .win")) { e.preventDefault(); if (makes) go(`${page}/new`); else document.querySelector<HTMLElement>(".ac .plus")?.click(); }
      else if (e.key === "/" && !/INPUT|TEXTAREA/.test((e.target as HTMLElement).tagName)) { e.preventDefault(); box.current?.focus(); box.current?.select(); }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [go, page, makes]);
  const clients = async (el: HTMLElement) => {
    try {
      const all = await firmPage("All clients");
      pop(el, [{ h: "Clients with books" }, ...all.rows.map((r) => ({ text: r.v[0], k: r.v[1], on: r.id === here.client, do: () => leave(`/accounting/${r.id}/home`) })), "--", ...(all.canSetUp ? [{ text: "Set up the books of a client", do: () => leave("/accounting/new") }] : []), { text: "All clients", do: () => leave("/accounting") }]);
    } catch (e) { toast(why(e), true); }
  };
  const to = useNavigate(), leave = (a: string) => { const f = () => { closeAll(); to(a); }; if (!guard.ask?.(f)) f(); };
  const seeAs = async (r: string) => { try { await here.api.post("seat", { as: r }); here.fresh(); toast(`You now see the books as ${r}`); go("home"); } catch (e) { toast(why(e), true); } };
  const look = (e: React.FormEvent) => { e.preventDefault(); const p = d.find.find((x) => x.text === find)?.page ?? "invoices"; lists.current[p] = { q: text.trim() || undefined }; go(`${p}?q=${encodeURIComponent(text.trim())}`); };
  return (
    <div className={`ac app ${nav ? "nav" : ""}`}>
      <a className="skip" href="#page" onClick={(e) => { e.preventDefault(); main.current?.focus(); }}>To the page</a>
      <div className="brand"><i>CM</i><span role="link" tabIndex={0} style={{ cursor: "pointer" }} title="Back to CA Mitra" onClick={() => leave(d.outside ? "/accounting" : "/clients")} onKeyDown={(e) => { if (e.key === "Enter") leave(d.outside ? "/accounting" : "/clients"); }}>CA Mitra</span><small>Accounting</small></div>
      <header className="top">
        <button type="button" className="ib burger" aria-label="Menu" onClick={() => setNav(!nav)}><Ic n="menu" /></button>
        <button type="button" className="client" title="Change the client" onClick={(e) => clients(e.currentTarget)}><span><b>{d.name}</b><small>{d.gstin ? `${d.gstin} | ` : ""}FY {d.year}</small></span><Ic n="down" /></button>
        <form className="find" onSubmit={look}><button type="button" onClick={(e) => pop(e.currentTarget, d.find.map((x) => ({ text: x.text, on: x.text === find, do: () => { setFind(x.text); setTimeout(() => box.current?.focus()); } })))}>{find} <Ic n="down" s={13} /></button><input ref={box} placeholder={`Search in ${find}  ( / )`} aria-label="Search" value={text} onChange={(e) => setText(e.target.value)} /></form>
        <div className="grow" />
        <button type="button" className="btn sm" data-t="firm" onClick={() => leave("/accounting")}>All clients</button>
        <button type="button" className="plus" aria-label="New" title="New" onClick={(e) => pop(e.currentTarget, [], { right: true, cls: "mega", body: (shut) => <>{Object.entries(d.plus).map(([g, l]) => <div key={g}><h3>{g}</h3>{l.map((x) => <button type="button" key={x.text} onClick={() => { shut(); go(x.go); }}><Ic n="plus" /><span>{x.text}</span></button>)}</div>)}</> })}><Ic n="plus" /></button>
        <button type="button" className="ib" data-t="hist" aria-label="Opened last" title="Opened last" onClick={(e) => pop(e.currentTarget, d.recent.length ? [{ h: "Opened last" }, ...d.recent.map(([t, a]) => ({ text: t, do: () => go(a) }))] : [{ h: "Nothing opened yet" }], { right: true })}><Ic n="hist" /></button>
        <button type="button" className="ib" aria-label={`Messages, ${d.notes.length}`} title="Messages" onClick={(e) => pop(e.currentTarget, [{ h: d.notes.length ? "Messages" : "No messages" }, ...d.notes.map(([t, a]) => ({ text: t, do: () => go(a) }))], { right: true })}><Ic n="bell" />{d.notes.length > 0 && <em>{d.notes.length}</em>}</button>
        <button type="button" className="ib" data-t="gear" aria-label="Settings" title="Settings" onClick={() => go("settings")}><Ic n="gear" /></button>
        <button type="button" className="who" title={d.roles.length ? "See the books as another person" : d.role} onClick={(e) => d.roles.length && pop(e.currentTarget, [{ h: "See the books as" }, ...d.roles.map((r) => ({ text: r, on: r === d.role, do: () => seeAs(r) }))], { right: true })}><Ic n="users" /><span>{d.role === d.own ? d.user : d.role}</span>{d.roles.length > 0 && <Ic n="down" s={13} />}</button>
      </header>
      <nav className="side" aria-label="Accounting menu">{d.nav.map((n) => <div key={n.text} className={open[n.text] ? "open" : ""}>
        <button type="button" className={n.page === page ? "on" : ""} aria-current={n.page === page ? "page" : undefined} aria-expanded={n.sub ? !!open[n.text] : undefined} onClick={() => (n.sub ? setOpen({ ...open, [n.text]: !open[n.text] }) : go(n.page!))}><Ic n={SIGN[n.text] ?? "folder"} /><span>{n.text}</span>{n.sub ? <span className="arr"><Ic n="right" /></span> : n.n ? <span className="cnt">{n.n}</span> : null}</button>
        {n.sub && open[n.text] && <div className="sub">{n.sub.map((s) => <button type="button" key={s.page} className={s.page === page ? "on" : ""} aria-current={s.page === page ? "page" : undefined} onClick={() => go(s.page)}>{s.text}{s.new && <span role="button" aria-label={`New, ${s.text}`} title="New" onClick={(e) => { e.stopPropagation(); go(`${s.page}/new`); }}><Ic n="plus" /></span>}</button>)}</div>}
      </div>)}</nav>
      <main tabIndex={-1} id="page" ref={main}>{d.role !== d.own && <div className="warn" style={{ margin: 0, borderRadius: 0 }}>You see the books as {d.role}. <a onClick={() => seeAs("Partner")}>Back to your own rights</a></div>}<Page here={here} path={path} query={query} lists={lists.current} /></main>
    </div>
  );
}

function Page({ here, path, query, lists }: { here: Here; path: string[]; query: Record<string, string>; lists: Record<string, ViewState> }) {
  const [page, key] = path, [, again] = useState(0), own = OWN[page];
  const home = useRef<Record<string, string>>({});
  if (page === "home") return <Home seen={home.current} set={(x) => { home.current = x; again((n) => n + 1); }} />;
  if (own) { const P = own; return <P path={path.slice(1)} query={query} here={here} />; }
  const at = lists[page] ?? {}, asked = { view: query.view, q: query.q };
  if (key === "new" || query.edit) return <Form key={`${page}|${here.client}`} page={page} query={key === "new" ? query : { key }} onClose={() => here.go(key === "new" ? page : `${page}/${key}`)} />;
  if (key) return <Record key={page} page={page} id={key} view={{ view: query.view ?? at.view, q: at.q, sort: at.sort, dir: at.dir }} />;
  const now = (asked.view && asked.view !== at.view) || (asked.q !== undefined && asked.q !== (at.q ?? "")) ? { view: asked.view, q: asked.q || undefined } : at;
  lists[page] = now;
  return <List key={page} page={page} at={now} set={(x) => { lists[page] = x; if (query.view || query.q !== undefined) here.go(page, true); again((n) => n + 1); }} />;
}
export type { Frame };
