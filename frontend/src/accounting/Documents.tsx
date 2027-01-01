// The documents of a client: what waits in the inbox, all files, statements of the bank, folders. The server reads the bills.
import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { openFile } from "../api";
import type { PageProps } from "./Books";
import type { Answer } from "./api";
import { choose, perform, sendFiles } from "./run";
import { Busy, Empty, Ic, pop, say, St, toast, why, type Entry } from "./ui";

interface InRow { key: string; file: boolean; name: string; date: string; by: string; state: string; read: [string, string] | null; unsure: string; twin: string }
interface Row { key: string; file?: boolean; v: string[]; go?: string }
interface Data { tab: string; tabs: string[]; can: boolean; edit: boolean; folder: string; add: [string, string][]; cols: string[]; rows: (InRow | Row)[]; n?: number; pg?: number; per?: number }
const TONE: Record<string, string> = { Processed: "g", Unreadable: "r" };

export default function Documents({ here, query }: PageProps) {
  const at = { tab: query.tab ?? "", folder: query.folder ?? "", q: query.q ?? "", pg: query.pg ?? "" }, [over, setOver] = useState(false), [busy, setBusy] = useState(false);
  const q = useQuery({ queryKey: ["ac", here.client, "documents", at], queryFn: () => here.api.get<Data>("documents", at), placeholderData: (o) => o }), d = q.data;
  const run = (name: string, key = "") => perform(here, (v, ok, token) => here.api.post<Answer>("documents", { do: name, key, v, ok, token }));
  const see = (x: { key: string; file?: boolean; name: string }) => openFile(`/accounting/${here.client}/file/${x.key}`, /\.(pdf|png|jpe?g)$/i.test(x.name) ? undefined : x.name).catch((e) => toast(why(e), true));
  const put = async (files: FileList | File[]) => {
    setBusy(true);
    try {
      const r = await sendFiles(here, files, "", "", d?.folder ?? ""), n = r.files.length, read = r.files.filter((f) => f.read).length;
      if (r.twice.length) say("The same file twice", r.twice.join("\n"));
      if (n) toast(`${n} ${n === 1 ? "file" : "files"} added${d?.folder ? "" : `, ${read} read`}`);
      here.fresh();
      if (n && !d?.folder && d?.tab !== "Inbox") here.go("documents");
    } catch (e) { toast(why(e), true); }
    setBusy(false);
  };
  const upload = () => choose(true, (f) => void put(f));
  useEffect(() => { if (query.add) here.go("documents", true); }, [query.add]); // eslint-disable-line react-hooks/exhaustive-deps
  if (q.error) return <Empty t="The documents cannot be shown" p={why(q.error)} />;
  if (!d) return <Busy on />;
  const addTo = (x: InRow): Entry[] => [...d.add.map(([t, p]) => ({ text: t, do: () => here.go(`${p}/new?scan=${x.key}`) })), ...(d.edit ? [{ text: "Attach to an entry", do: () => run("Attach to an entry", x.key) }, { text: "Move to folder", do: () => run("Move to folder", x.key) },
    ...(x.file && x.state === "Unreadable" && /\.pdf$/i.test(x.name) ? [{ text: "Read again", do: () => run("Read again", x.key) }] : [])] : [])];
  const fileMenu = (x: Row): Entry[] => [...(x.file ? [{ text: "Open the file", do: () => see({ ...x, name: x.v[0] }) }] : []), ...(x.go ? [{ text: `Open ${x.v[3] || "the entry"}`, do: () => here.go(x.go!) }] : []),
    ...(d.edit ? [...(x.go ? [] : [{ text: "Attach to an entry", do: () => run("Attach to an entry", x.key) }]), { text: "Move to folder", do: () => run("Move to folder", x.key) }, ...(x.go ? [] : [{ text: "Back to the inbox", do: () => run("Back to the inbox", x.key) }])] : [])];
  const more = (items: Entry[], name: string) => <button type="button" className="ib" aria-label={`More for ${name}`} onClick={(e) => { e.stopPropagation(); pop(e.currentTarget, items, { right: true }); }}><Ic n="dots" /></button>;
  const name = (x: { key: string; file?: boolean; name: string }) => (x.file ? <a role="link" tabIndex={0} onClick={(e) => { e.stopPropagation(); void see(x); }} onKeyDown={(e) => e.key === "Enter" && see(x)}>{x.name}</a> : <b style={{ fontWeight: 500 }}>{x.name}</b>);
  const right = (c: string) => (c === "Files" || c === "Lines" ? "r" : "");
  return (
    <div style={{ minHeight: "100%" }} className={over ? "over" : ""} onDragOver={(e) => { if (d.can && e.dataTransfer.types.includes("Files")) { e.preventDefault(); setOver(true); } }} onDragLeave={(e) => e.currentTarget === e.target && setOver(false)}
      onDrop={(e) => { e.preventDefault(); setOver(false); if (d.can && e.dataTransfer.files.length) void put(e.dataTransfer.files); }}>
      <Busy on={q.isFetching || busy} />
      <div className="ph"><h1>{d.folder || "Documents"}</h1>{d.folder && <button type="button" className="btn sm" onClick={() => here.go("documents?tab=Folders")}>All folders</button>}<div className="grow" />
        {d.can && <><button type="button" className="btn" onClick={() => run("New Folder")}>New Folder</button><button type="button" className="btn main" disabled={busy} onClick={upload}><Ic n="up" />Upload File</button></>}</div>
      <div className="tabs">{d.tabs.map((t) => <button type="button" key={t} className={t === d.tab ? "on" : ""} onClick={() => here.go(`documents?tab=${encodeURIComponent(t)}`)}>{t}</button>)}</div>
      {d.tab === "Inbox" && <p className="note" style={{ padding: "12px 20px 0" }}>Upload bills here, or drop them on this page. CA Mitra reads a PDF that carries text; a photo or a scan is typed by hand with the paper beside the form. A person checks and saves. <span className="grey" title="Not available yet">Bills by mail or WhatsApp: not available yet.</span></p>}
      {d.tab === "All Files" && <form style={{ padding: "12px 20px 0" }} onSubmit={(e) => { e.preventDefault(); here.go(`documents?tab=All+Files&q=${encodeURIComponent(String(new FormData(e.currentTarget).get("q") ?? ""))}`); }}><input className="in" name="q" style={{ maxWidth: 300 }} defaultValue={query.q ?? ""} placeholder="Search a file or a number" aria-label="Search a file" /></form>}
      {d.rows.length ? <div className="ofl"><table className="t"><thead><tr>{d.cols.map((c) => <th key={c} className={right(c)}>{c}</th>)}<th aria-label="Actions" /></tr></thead><tbody>
        {d.tab === "Inbox" ? (d.rows as InRow[]).map((x) => <tr key={x.key}><td>{name(x)}<br /><small>{x.date}</small></td><td>{x.by}</td>
          <td>{x.read && <>{x.read[0]}<br /><small>{x.read[1]}</small></>}{x.unsure && <><br /><span className="chip a">Check: {x.unsure}</span></>}{x.twin && <><br /><span className="chip r">{x.twin}</span></>}</td>
          <td><span className={`chip ${TONE[x.state] ?? "a"}`}>{x.state}</span></td><td className="r">{x.state !== "Scan in progress" && addTo(x).length > 0 && <button type="button" className={`btn sm ${x.state === "Processed" ? "main" : ""}`} aria-haspopup="menu" onClick={(e) => pop(e.currentTarget, addTo(x), { right: true })}>{x.state === "Processed" ? "Add To" : "Type it by hand"} <Ic n="down" /></button>}</td></tr>)
          : (d.rows as Row[]).map((x) => {
            const folder = d.tab === "Folders" && !d.folder, to = folder ? `documents?tab=Folders&folder=${encodeURIComponent(x.key)}` : d.tab === "Bank Statements" ? x.go : "";
            return <tr key={x.key} className={to ? "go" : ""} tabIndex={to ? 0 : undefined} onClick={() => to && here.go(to)} onKeyDown={(e) => to && e.key === "Enter" && e.target === e.currentTarget && here.go(to)}>
              {x.v.map((v, n) => <td key={n} className={right(d.cols[n])}>{d.cols[n] === "File Name" ? name({ ...x, name: v }) : d.cols[n] === "Associated To" && x.go ? <a role="link" tabIndex={0} onClick={() => here.go(x.go!)} onKeyDown={(e) => e.key === "Enter" && here.go(x.go!)}>{v}</a> : d.cols[n] === "State" ? <St t={v} /> : v}</td>)}
              <td className="r">{folder ? d.edit && more([{ text: "Edit Folder", do: () => run("Edit Folder", x.key) }, { text: "Delete Folder", do: () => run("Delete Folder", x.key) }], x.key) : d.tab !== "Bank Statements" && fileMenu(x).length > 0 && more(fileMenu(x), x.v[0])}</td></tr>;
          })}</tbody></table></div>
        : <Empty t={d.tab === "Inbox" ? "Nothing waits in the inbox" : d.tab === "Bank Statements" ? "No statement was imported yet" : "No files here"} p={d.tab === "Bank Statements" ? "Import one in Banking." : d.can ? "Upload a file, or drop it here." : undefined} />}
      {!!d.n && d.n > (d.per ?? 100) && <div className="pad" style={{ display: "flex", gap: 9, alignItems: "center" }}>{[["Before", -1], ["Next", 1]].map(([t, n]) => <button type="button" key={t} className="btn sm" disabled={n === -1 ? d.pg === 1 : d.pg! * d.per! >= d.n!} onClick={() => here.go(`documents?tab=${encodeURIComponent(d.tab)}&folder=${encodeURIComponent(d.folder)}&q=${encodeURIComponent(at.q)}&pg=${d.pg! + Number(n)}`)}>{t}</button>)}<span className="grey">{d.n} files</span></div>}
    </div>
  );
}
