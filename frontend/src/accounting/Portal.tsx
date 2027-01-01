// The portal of a customer: opened with a link, without a login. Own documents, payments, statement; a quote is accepted, a file is sent.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { HereContext, type Block, type Here } from "./api";
import "./accounting.css";
import { Blocks } from "./Blocks";
import { Busy, Empty, Ic, why } from "./ui";

interface PageData { client: string; party: string; banner: string; tabs: [string, string][]; tab: string; demo: boolean; owed: [string, string][]; can: { files: boolean }; cols?: string[]; rows?: { key: string; v: string[] }[]; blocks?: Block[] }
interface DocData { key: string; title: string; state: string; accept: boolean; blocks: Block[]; comments: { who: string; text: string; at: string }[] }
const RIGHT = new Set(["Amount", "Balance Due"]), KINDS = ".pdf,.jpg,.jpeg,.png,.xlsx,.xls,.csv";

async function call<T>(token: string, q: Record<string, string>, body?: FormData): Promise<T> {
  const r = await fetch(`/api/accounting/portal/${encodeURIComponent(token)}?${new URLSearchParams(q)}`, body ? { method: "POST", body } : undefined), d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.detail ?? "This link does not work.");
  return d as T;
}

export default function Portal() {
  const { token = "" } = useParams(), [at, to] = useSearchParams(), tab = at.get("tab") ?? "", doc = at.get("doc") ?? "", qc = useQueryClient();
  const q = useQuery({ queryKey: ["ac-portal", token, tab], retry: false, queryFn: () => call<PageData>(token, { tab }), placeholderData: (old) => old }), d = q.data;
  const one = useQuery({ queryKey: ["ac-portal", token, "doc", doc], enabled: !!doc && !q.error, retry: false, queryFn: () => call<DocData>(token, { doc }) });
  const [said, setSaid] = useState<[string, boolean] | null>(null), [busy, setBusy] = useState(false), file = useRef<HTMLInputElement>(null);
  useEffect(() => { if (d) document.title = `${d.client}, portal`; }, [d]);
  useEffect(() => { setSaid(null); window.scrollTo(0, 0); }, [tab, doc]);
  const send = async (v: Record<string, string>, files?: FileList | null) => {
    const f = new FormData();
    Object.entries(v).forEach(([k, x]) => f.append(k, x));
    for (const x of files ?? []) f.append("file", x);
    setBusy(true);
    try { setSaid([(await call<{ toast: string }>(token, {}, f)).toast, false]); await qc.invalidateQueries({ queryKey: ["ac-portal", token] }); return true; } catch (e) { setSaid([why(e), true]); return false; } finally { setBusy(false); }
  };
  if (q.error) return <div className="ac portal"><Empty t="This page cannot be shown" p={why(q.error)} /></div>;
  if (!d) return <div className="ac portal"><Busy on /></div>;
  return (
    <HereContext.Provider value={{ go: () => undefined } as unknown as Here}>
      <div className="ac portal">
        <header><h1>{d.client}</h1><span>{d.party}{d.demo && <span className="chip n">Demo client</span>}</span></header>
        {d.banner && <p className="banner">{d.banner}</p>}
        <div className="owed">{d.owed.map(([t, v]) => <div key={t}><small>{t}</small><b>{v}</b></div>)}</div>
        <nav className="tabs" aria-label="Documents">{d.tabs.map(([k, t]) => <button type="button" key={k} className={!doc && d.tab === k ? "on" : ""} aria-current={!doc && d.tab === k ? "page" : undefined} onClick={() => to({ tab: k })}>{t}</button>)}</nav>
        {said && <div className={`warn ${said[1] ? "bad" : "ok"}`} role={said[1] ? "alert" : "status"}>{said[0]}</div>}
        {doc ? (one.error ? <Empty t="This document cannot be shown" p={why(one.error)} /> : !one.data ? <Busy on /> : <Doc d={one.data} busy={busy} send={send} back={() => to({ tab: d.tab })} />)
          : <section>
            {d.tab === "files" && <div className="send"><p>Send a bill, a receipt or a statement. PDF, photo, Excel or CSV, up to 7 MB each.</p><input ref={file} type="file" multiple hidden accept={KINDS} onChange={async (e) => { await send({ do: "upload" }, e.target.files); if (file.current) file.current.value = ""; }} /><button type="button" className="btn main" disabled={busy} onClick={() => file.current?.click()}><Ic n="clip" />Choose files</button></div>}
            {d.blocks && <><div className="r"><button type="button" className="btn" onClick={() => print()}><Ic n="print" />Print or save as PDF</button></div><Blocks blocks={d.blocks} /></>}
            {d.rows && (d.rows.length ? <div className="ofl"><table className="t"><thead><tr>{d.cols!.map((c) => <th key={c} className={RIGHT.has(c) ? "r" : ""}>{c}</th>)}</tr></thead>
              <tbody>{d.rows.map((r, i) => <tr key={r.key || i}>{r.v.map((v, j) => <td key={j} className={RIGHT.has(d.cols![j]) ? "r" : ""}>{j === 1 && r.key ? <button type="button" className="btn link" onClick={() => to({ tab: d.tab, doc: r.key })}>{v}</button> : v}</td>)}</tr>)}</tbody></table></div> : <p className="grey">Nothing here yet.</p>)}
          </section>}
      </div>
    </HereContext.Provider>
  );
}

function Doc({ d, busy, send, back }: { d: DocData; busy: boolean; send: (v: Record<string, string>) => Promise<boolean>; back: () => void }) {
  const [text, setText] = useState(""), [no, setNo] = useState(false), [reason, setReason] = useState("");
  return <section>
    <div className="bar"><button type="button" className="btn" onClick={back}><Ic n="left" />Back</button><h2>{d.title}</h2><span className="chip">{d.state}</span><div className="grow" />
      {d.accept && <><button type="button" className="btn" disabled={busy} onClick={() => setNo(!no)}>Decline</button><button type="button" className="btn main" disabled={busy} onClick={() => send({ do: "accept", key: d.key })}>Accept the quote</button></>}
      <button type="button" className="btn" onClick={() => print()}><Ic n="print" />Print or save as PDF</button></div>
    {no && d.accept && <form className="say" onSubmit={async (e) => { e.preventDefault(); if (await send({ do: "decline", key: d.key, text: reason })) setNo(false); }}><label>Why not? You can leave this empty.<input className="in" autoFocus value={reason} onChange={(e) => setReason(e.target.value)} /></label><button className="btn main" disabled={busy}>Decline the quote</button></form>}
    <Blocks blocks={d.blocks} />
    <div className="talk"><h3>Comments</h3>{d.comments.map((c, i) => <p key={i}><b>{c.who}</b> <small>{c.at}</small><br />{c.text}</p>)}
      <form onSubmit={async (e) => { e.preventDefault(); if (await send({ do: "comment", key: d.key, text })) setText(""); }}><label>Write a comment<textarea className="in" rows={3} value={text} onChange={(e) => setText(e.target.value)} /></label><button className="btn" disabled={busy || !text.trim()}>Send the comment</button></form></div>
  </section>;
}
