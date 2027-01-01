// One record: the short list at the left, what can be done with it, its tabs.
import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useHere } from "./api";
import { Blocks, RecordAt } from "./Blocks";
import { perform } from "./run";
import { Busy, Empty, Ic, pop, St, toast, why } from "./ui";

const SIGN: Record<string, string> = { Edit: "edit", Mail: "mail", "PDF/Print": "print", Attach: "clip", "Send Later": "clock", "Record Payment": "pay", "Log Time": "clock", "Adjust Stock": "box" };

export default function Record({ page, id, view }: { page: string; id: string; view: Record<string, string | undefined> }) {
  const here = useHere(), { api, go, client } = here, [tab, setTab] = useState("");
  const q = useQuery({ queryKey: ["ac", client, "record", page, id, tab], queryFn: () => api.record(page, id, tab), placeholderData: (old) => (old?.key === id ? old : undefined) });
  const list = useQuery({ queryKey: ["ac", client, "strip", page, id, view], queryFn: () => api.strip(page, id, view), placeholderData: (old) => old });
  const side = useRef<HTMLElement>(null), d = q.data;
  useEffect(() => { side.current?.querySelector(".on")?.scrollIntoView({ block: "nearest" }); }, [id, list.data]);
  const act = (what: string) => perform(here, (v, ok, token) => api.act(page, id, { do: what, v, ok, token }), { tab: setTab });
  const now = useRef({ act, d });
  now.current = { act, d };
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const x = now.current;
      if (!x.d || e.defaultPrevented || document.querySelector(".ac .win,.ac .dd,.ac .pop")) return;
      if (e.altKey && e.key.toLowerCase() === "a" && x.d.next?.do.includes("Approve")) { e.preventDefault(); x.act("Approve"); }
      else if (e.altKey && e.key.toLowerCase() === "e" && x.d.buttons.includes("Edit")) { e.preventDefault(); x.act("Edit"); }
      else if (e.key === "Escape" && !/INPUT|TEXTAREA/.test((e.target as HTMLElement).tagName)) { e.preventDefault(); here.go(page); }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [page]); // eslint-disable-line react-hooks/exhaustive-deps
  const copy = async () => { try { await navigator.clipboard.writeText(location.href); toast("The link of this page is copied"); } catch { toast("Copy it from the address line", true); } };
  return (
    <div className="two">
      <aside ref={side}>
        <div className="ph" style={{ padding: "0 12px 0 16px", flexWrap: "nowrap" }}><b style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{list.data?.view ?? ""}</b><div className="grow" />{d?.can.c && <button type="button" className="btn main sm" aria-label="New" title="New (Alt+N)" onClick={() => go(`${page}/new`)}><Ic n="plus" /></button>}</div>
        {list.data?.rows.map((r) => <button type="button" key={r.id} className={`mini ${r.id === id ? "on" : ""}`} onClick={() => { go(`${page}/${r.id}${view.view ? `?view=${encodeURIComponent(view.view)}` : ""}`); }}><div><b>{r.name}</b><span>{r.amt}</span></div><div><small>{r.small}</small>{r.state && <small><St t={r.state} /></small>}</div></button>)}
      </aside>
      <section>
        <Busy on={q.isFetching && !d} />
        {q.error ? <Empty t="This record cannot be shown" p={why(q.error)}><button type="button" className="btn" onClick={() => go(page)}>Back to the list</button></Empty> : d && <>
          <div className="ph"><h1>{d.title}</h1><St t={d.state} />{d.approved && <span className="chip g">Approved by {d.approved}</span>}<div className="grow" /><button type="button" className="ib" aria-label="Copy the link" title="Copy the link" onClick={copy}><Ic n="share" /></button><button type="button" className="ib" aria-label="Close" title="Close (Esc)" onClick={() => go(page)}><Ic n="x" /></button></div>
          <div className="acts">
            {d.buttons.map((b, n) => [n > 0 && <span key={`${b}|`} className="v" />, <button type="button" key={b} onClick={() => act(b)}>{SIGN[b] && <Ic n={SIGN[b]} />}{b}{b === "Attach" && d.files > 0 && ` (${d.files})`}</button>])}
            {d.main && <><span className="v" /><button type="button" className="m" onClick={() => act(d.main!)}>{SIGN[d.main] && <Ic n={SIGN[d.main]} />}{d.main}</button></>}
            {d.more.length > 0 && <><span className="v" /><button type="button" aria-label="More" onClick={(e) => pop(e.currentTarget, d.more.map((m) => ({ text: m, do: () => act(m) })), { right: true })}><Ic n="dots" /></button></>}
          </div>
          {d.next && <div className="next"><Ic n={/wait/.test(d.next.text) ? "clock" : "edit"} /><span style={{ flex: 1 }}>{d.next.text}</span>{d.next.do.map((x, n) => <button type="button" key={x} className={`btn sm ${n ? "" : "main"}`} onClick={() => act(x)}>{d.next!.names?.[x] ?? x}</button>)}</div>}
          {d.flags.map((f) => <div key={f.text} className={`warn ${f.tone}`}>{f.text}</div>)}
          {d.tabs.length > 1 && <div className="tabs" role="tablist">{d.tabs.map((t) => <button type="button" key={t} role="tab" aria-selected={t === d.tab} className={t === d.tab ? "on" : ""} onClick={() => setTab(t)}>{t}</button>)}</div>}
          <div style={q.isPlaceholderData ? { opacity: .55 } : undefined}>{d.blocks.length ? <RecordAt.Provider value={[page, id]}><Blocks blocks={d.blocks} /></RecordAt.Provider> : <Empty t="Nothing here yet" />}</div>
        </>}
      </section>
    </div>
  );
}
