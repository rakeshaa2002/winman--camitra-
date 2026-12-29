// Smaller windows of the GST screens: what is done on the portal and how, the keys, the lists behind the dropdowns, a workbook
// of a whole return on its way back in, leaving the composition scheme, and Tools > Settings.
import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { dmy, errorText } from "../format";
import { gst } from "../gstApi";
import type { Go, GstScreen, Way, WholeExcel, WindowSettings } from "../gstApi";
import { CellPick } from "./CellList";
import { HelpDot } from "./GstRows";
import { Icon } from "./GstWindow";

/** A window with a title, a body and buttons. Esc and F12 close it. */
export function Small({ title, sub, name, wide, onClose, foot, children }: { title: string; sub?: string; name?: string; wide?: boolean; onClose: () => void; foot?: React.ReactNode; children: React.ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => { if (!box.current?.contains(document.activeElement)) box.current?.focus(); }, []);
  return (
    <div className="overlay gst-over">
      <div className={`gst-window small-window${wide ? "" : " narrow"}`} data-window={name ?? title} role="dialog" aria-modal aria-label={title} tabIndex={-1} ref={box} onKeyDown={(e) => { if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); e.stopPropagation(); if (!e.repeat) onClose(); } else if (["F1", "F3", "F5", "F6", "F9", "F11"].includes(e.key)) e.preventDefault(); }}>
        <div className="win-title"><h2>{title}</h2>{sub && <span className="muted small">{sub}</span>}<span className="saving" /><button type="button" className="win-x" aria-label="Close" onClick={onClose}><Icon name="close" /></button></div>
        <div className="win-body">{children}</div>
        <div className="win-foot"><div className="row">{foot ?? <button type="button" className="btn primary win-ok" onClick={onClose}>OK</button>}</div></div>
      </div>
    </div>
  );
}

/** Something that is done on the portal, or step by step. Nothing is said to be done that was not. */
export function WayWindow({ way, onGo, onClose }: { way: Way; onGo: (go: Go) => void; onClose: () => void }) {
  return (
    <Small title={way.title} name="way" onClose={onClose} foot={<>
      {way.url && <a className="btn primary" autoFocus href={way.url} target="_blank" rel="noopener noreferrer" data-portal>Open the portal</a>}
      {way.also && <button type="button" className={`btn${way.url ? "" : " primary"}`} autoFocus={!way.url} data-also onClick={() => { onClose(); onGo(way.also!.go); }}>{way.also.label}</button>}
      <button type="button" className="btn" onClick={onClose}>Close</button></>}>
      {way.text.map((t) => <p key={t} className="way-text">{t}</p>)}
    </Small>
  );
}

export const KEYS: [string, string][] = [["F1", "FAQ"], ["F2", "Edit"], ["F3", "Add to List"], ["F4", "List"], ["F5", "Compute"], ["F6", "Financial Year"], ["F9", "e-Return"], ["F11", "Open sub table"], ["F12", "Close sub table"]];
const MORE: [string, string][] = [["Up, Down", "from line to line"], ["Enter", "open the line, or run its stage when you are in the third column"], ["Alt+Down", "open the list of a cell, as F4 does"], ["Tab, Enter", "in a table: to the next cell, then to the next row"], ["Ctrl+Z, Ctrl+Y", "undo and redo in a table"], ["Alt+Page Up, Alt+Page Down", "the table before and after"], ["Esc", "save and close a table"]];
export const KeysWindow = ({ onClose }: { onClose: () => void }) => <Small title="Keys" name="keys" onClose={onClose}><table className="list keys-list"><tbody>{[...KEYS, ...MORE].map(([k, l]) => <tr key={k}><td><span className="kbd">{k}</span></td><td>{l}</td></tr>)}</tbody></table></Small>;

export function ListsWindow({ onClose }: { onClose: () => void }) {
  const q = useQuery({ queryKey: ["gst-lists"], queryFn: () => gst.lists() });
  const [code, setCode] = useState("");
  const all = q.data?.lists ?? [], at = all.find((l) => l.code === code) ?? all[0];
  return (
    <Small title="Lists in the dropdowns" name="lists" wide onClose={onClose}>
      {q.error && <div className="alert err">{errorText(q.error)}</div>}
      {!q.data && !q.error && <div className="muted">Loading…</div>}
      {at && <div className="lists-two"><ul>{all.map((l) => <li key={l.code}><button type="button" className={l.code === at.code ? "on" : ""} aria-pressed={l.code === at.code} onClick={() => setCode(l.code)}><span className="muted small">{l.code}</span> {l.name} <span className="muted small">{l.entries.length}</span></button></li>)}</ul>
        <div><table className="list"><thead><tr><th className="num">No.</th><th>In the list</th><th>Stored as</th><th>From</th><th>Until</th><th>Where it is from</th></tr></thead><tbody>{at.entries.map((e, i) => <tr key={e.id}><td className="num">{i + 1}</td><td>{e.label}</td><td>{e.stored}</td><td className="nowrap">{dmy(e.from)}</td><td className="nowrap">{e.to ? dmy(e.to) : ""}</td><td className="muted small">{e.source}</td></tr>)}</tbody></table></div></div>}
      <div className="muted small">{q.data?.can_change ? <>An entry is changed under <a href="/admin/gst/gstlistitem/" target="_blank" rel="noopener noreferrer">Administration</a>. </> : "An administrator changes the entries. "}The lists are shown as they are today; a document of an earlier date has those of its date.</div>
    </Small>
  );
}

/** Every table of a return from one workbook. What would change is shown before it is taken. */
export function WorkbookWindow({ name, ret, onDone, onClose }: { name: string; ret: number; onDone: (said: string[]) => void; onClose: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [found, setFound] = useState<WholeExcel | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const send = async (go: boolean) => {
    if (!file) return;
    setBusy(true); setError("");
    try {
      const r = await gst.fromWorkbook(ret, file, go);
      if (!go) setFound(r); else return onDone([`${name}: ${r.changes.length} figure${r.changes.length === 1 ? "" : "s"} taken from ${file.name}.`, ...(r.refused ?? []).map((x) => `Not taken, ${x.label}: ${x.text}`)]);
    } catch (e) { setError(errorText(e)); }
    setBusy(false);
  };
  const none = found && !found.changes.length && !found.rows.length;
  return (
    <Small title={`${name}: paste from Excel`} name="workbook" onClose={onClose} foot={<>{found && !none ? <button type="button" className="btn primary" autoFocus disabled={busy} data-take onClick={() => send(true)}>Overwrite</button> : <button type="button" className="btn primary" disabled={busy || !file} onClick={() => send(false)}>Read the file</button>}<button type="button" className="btn" onClick={onClose}>Cancel</button></>}>
      <div className="muted small">Take the workbook of Excel &gt; Export format, fill it in, and choose it here. You see every figure that changes before it is taken.</div>
      <label className="field"><span>Workbook</span><input className="input file" type="file" name="workbook" accept=".xlsx" onChange={(e) => { setFile(e.target.files?.[0] ?? null); setFound(null); setError(""); }} /></label>
      {error && <div className="alert err" role="alert">{error}</div>}
      {none && <div className="alert info">Nothing in it differs from what is here.</div>}
      {found && found.changes.length > 0 && <table className="list"><thead><tr><th>Row</th><th>Column</th><th className="num">Now</th><th className="num">In the workbook</th></tr></thead><tbody>{found.changes.map((c) => <tr key={c.key}><td>{c.row}</td><td>{c.column}</td><td className="num">{c.old}</td><td className="num"><b>{c.new}</b></td></tr>)}</tbody></table>}
      {found?.rows.map((r) => <div key={r.table + r.grid}><b>{r.label}: {r.lines.length} row{r.lines.length === 1 ? "" : "s"} in the workbook</b><div className="muted small">They take the place of the rows that are there now.</div></div>)}
      {found && found.left > 0 && <div className="muted small">{found.left} cell{found.left === 1 ? "" : "s"} left out: worked out here, or not to be typed.</div>}
    </Small>
  );
}

/** Leaving the composition scheme: from which day. */
export function OptOutWindow({ out, onSave, onClose }: { out: NonNullable<GstScreen["opt_out"]>; onSave: (from: string) => Promise<unknown>; onClose: () => void }) {
  const [from, setFrom] = useState(out.earliest);
  const [error, setError] = useState("");
  return (
    <Small title="Opt out of the composition scheme" name="optout" onClose={onClose} foot={<><button type="submit" form="opt-out" className="btn primary">OK</button><button type="button" className="btn" onClick={onClose}>Cancel</button></>}>
      <form id="opt-out" className="stack" style={{ gap: 10 }} onSubmit={(e) => { e.preventDefault(); setError(""); onSave(from).catch((x) => setError(errorText(x))); }}>
        <label className="field"><span>Regular taxpayer from</span><input className="input" type="date" name="opt_out_from" autoFocus required min={out.earliest} max={out.latest} value={from} onChange={(e) => setFrom(e.target.value)} /></label>
        <div className="muted small">From that day on the returns are GSTR-1 and GSTR-3B. It is opted for on the portal as well.</div>
        {error && <div className="alert err" role="alert">{error}</div>}
      </form>
    </Small>
  );
}

/** Tools > Settings. The narrower column wins; OK saves all of it at once. */
export function SettingsWindow({ client, onClose, onSaved }: { client?: number; onClose: () => void; onSaved: () => void }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["gst-window-settings", client ?? 0], queryFn: () => gst.windowSettings(client), staleTime: 0, gcTime: 0 });
  const [now, setNow] = useState<Record<string, string | null>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const d: WindowSettings | undefined = q.data;
  const save = async () => {
    const changes = Object.entries(now).map(([k, value]) => { const [key, column] = k.split("|"); return { key, column, value }; });
    if (!changes.length) return onClose();
    setBusy(true); setError("");
    try { await gst.putWindowSettings(client, changes); qc.invalidateQueries({ predicate: (x) => String(x.queryKey[0]).startsWith("gst-") }); onSaved(); } catch (e) { setError(errorText(e)); setBusy(false); }
  };
  return (
    <Small title={d?.title ?? "GST"} sub={d?.client ? `Current file: ${d.client}` : ""} name="settings" wide onClose={onClose} foot={<><button type="button" className="btn primary win-ok" disabled={busy || !d} onClick={save}>OK</button><button type="button" className="btn" onClick={onClose}>Cancel</button></>}>
      {(q.error || error) && <div className="alert err" role="alert">{error || errorText(q.error)}</div>}
      {!d && !q.error && <div className="muted">Loading…</div>}
      {d && <table className="cells settings-table"><colgroup><col style={{ width: "46%" }} />{d.columns.map((c) => <col key={c.key} />)}</colgroup><thead><tr><th>Description</th>{d.columns.map((c) => <th key={c.key}>{c.label}</th>)}</tr></thead>
        {d.sections.map((x) => <tbody key={x.title}><tr className="block-title"><td colSpan={1 + d.columns.length}>{x.title}</td></tr>
          {x.rows.map((r) => <tr key={r.key} className={r.off ? "shut-row" : ""} data-setting={r.code}><td className="says">{r.label}{r.about && <HelpDot about={r.label} text={r.about} />}</td>
            {d.columns.map((c) => { const cell = r.cells[c.key], id = `${r.key}|${c.key}`; return cell ? <td key={c.key} className={cell.can ? "" : "shut"} title={cell.why || undefined}><CellPick name={id} label={`${r.label} ${c.label}`} disabled={!cell.can || busy} value={(id in now ? now[id] : cell.value) ?? ""} options={c.key === "firm" ? r.options : [{ value: "", label: "" }, ...r.options]} onPick={(v) => setNow((n) => ({ ...n, [id]: v || null }))} /></td> : <td key={c.key} className="shut" />; })}</tr>)}</tbody>)}</table>}
      {d && <div className="muted small">The narrower column wins: an answer for this file counts before that for all files, and that of the user before both. A blank cell takes the answer of the column to its left.</div>}
    </Small>
  );
}
