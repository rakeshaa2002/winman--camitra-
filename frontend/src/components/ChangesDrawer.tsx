// Changes summary: every edit of one return, newest first, for the person who has to sign it. Filtered by who and when,
// because the question is "what did they change on the 14th", or by what moved since it was last looked at.
import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api, openFile } from "../api";
import { dmyTime, errorText, inr } from "../format";
import type { ChangeFilter, ChangeLine, Place } from "../types";

const ALL: ChangeFilter = { by: "", since: "", until: "", after_review: false, page: 1 };
const SOFTWARE = "software";

export default function ChangesDrawer({ compId, name, onGo, onClose }: { compId: number; name: string; onGo: (at: Place) => void; onClose: () => void }) {
  const [f, setF] = useState(ALL);
  const [error, setError] = useState("");
  const q = useQuery({ queryKey: ["changes", compId, f], queryFn: () => api.changes(compId, f), placeholderData: keepPreviousData, gcTime: 0 });
  const set = (x: Partial<ChangeFilter>) => setF((s) => ({ ...s, page: 1, ...x }));
  const d = q.data;
  const shown = (l: ChangeLine, v: string) => (v === "" ? <span className="muted">-</span> : l.kind === "amount" ? inr(v) : v);
  const filtered = f.by || f.since || f.until || f.after_review;
  return (
    <div className="overlay" onMouseDown={onClose}>
      <div className="drawer wide-drawer" role="dialog" aria-label="Changes summary" onMouseDown={(e) => e.stopPropagation()} onKeyDown={(e) => { if (e.key === "Escape") { e.preventDefault(); onClose(); } }}>
        <div className="drawer-head"><h2 className="grow">Changes · {name}</h2>
          <button className="btn sm" disabled={!d?.total} onClick={() => openFile(api.changesCsv(compId, f), `${name.replace(/[^\w-]+/g, "-")}-changes.csv`).catch((e) => setError(errorText(e)))}>Export for Excel</button>
          <button className="btn ghost" onClick={onClose} aria-label="Close">✕</button></div>
        <div className="drawer-body stack" style={{ gap: 12 }}>
          <div className="row filters" role="group" aria-label="Filter">
            <label className="field"><span>Changed by</span>
              <select className="select" name="by" autoFocus value={f.by} onChange={(e) => set({ by: e.target.value })}>
                <option value="">Everyone</option>{d?.people.map((p) => <option key={p} value={p}>{p}</option>)}<option value={SOFTWARE}>The software itself</option>
              </select></label>
            <label className="field"><span>From</span><input className="input" type="date" name="since" value={f.since} max={f.until || undefined} onChange={(e) => set({ since: e.target.value })} /></label>
            <label className="field"><span>To</span><input className="input" type="date" name="until" value={f.until} min={f.since || undefined} onChange={(e) => set({ until: e.target.value })} /></label>
            {f.since && f.until !== f.since && <button className="btn sm self-end" onClick={() => set({ until: f.since })}>Only that day</button>}
            {d?.last_review && <label className="row self-end"><input type="checkbox" name="after_review" checked={f.after_review} onChange={(e) => set({ after_review: e.target.checked })} />
              Since the last review ({dmyTime(d.last_review.at)}, {d.last_review.by})</label>}
            {filtered && <button className="btn sm self-end" onClick={() => setF(ALL)}>Show everything</button>}
          </div>
          {(error || q.error) && <div className="alert err">{error || errorText(q.error)}</div>}
          {d && <div className="muted small" role="status">{d.total === 0 ? (filtered ? "Nothing was changed then." : "Nothing has been changed yet.") : `${d.total} change${d.total === 1 ? "" : "s"}${filtered ? " fit the filter" : ""}`}</div>}
          {d && d.lines.length > 0 && (
            <table className="list changes">
              <thead><tr><th className="num">Sl. No.</th><th>Particulars</th><th className="num">Old value</th><th className="num">New value</th><th>Modified by</th><th>Modified on</th></tr></thead>
              <tbody>{d.lines.map((l) => (
                <tr key={l.no}>
                  <td className="num">{l.no}</td>
                  <td>{l.place ? <button className="go-line" title="Go to it" onClick={() => onGo(l.place!)}><What l={l} /></button> : <What l={l} />}
                    <div className="muted small">{(ofRow(l) ? l.path.slice(0, -1) : l.path).join(" › ")}</div></td>
                  <td className="num wrap">{shown(l, l.old)}</td><td className="num wrap">{shown(l, l.new)}</td>
                  <td>{l.by || <span className="muted">the software</span>}</td><td className="nowrap">{dmyTime(l.at)}</td>
                </tr>
              ))}</tbody>
            </table>
          )}
          {d && d.pages > 1 && <Pages page={d.page} pages={d.pages} onPage={(page) => setF((s) => ({ ...s, page }))} />}
        </div>
      </div>
    </div>
  );
}

/** "Public provident fund (PPF-001): Amount": the row, then what of it. */
const What = ({ l }: { l: ChangeLine }) => (ofRow(l) ? <><b>{l.path.at(-1)}</b><span>: {l.particulars}</span></> : <b>{l.particulars}</b>);
/** not so for "Added: Gratuity", which names the row itself */
const ofRow = (l: ChangeLine) => l.path.length > 0 && !l.particulars.includes(": ");

export function Pages({ page, pages, onPage }: { page: number; pages: number; onPage: (n: number) => void }) {
  return (
    <div className="row" style={{ justifyContent: "center" }}>
      <button className="btn sm" disabled={page <= 1} onClick={() => onPage(page - 1)}>Earlier page</button>
      <span className="muted small">Page {page} of {pages}</span>
      <button className="btn sm" disabled={page >= pages} onClick={() => onPage(page + 1)}>Next page</button>
    </div>
  );
}
