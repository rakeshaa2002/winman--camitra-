// The two windows of the Invoice Management System: one answer for many documents, and how much input credit is given back for the
// credit notes among those that are accepted.
import { useState } from "react";
import { errorText, inr, parseTyped } from "../format";
import type { ImsNote, ImsReduce } from "../gstApi";

const MOST = 250; // letters of a remark: what the portal takes
const stops = (close: () => void) => (e: React.KeyboardEvent) => { e.stopPropagation(); if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); close(); } };

export function RemarkDialog({ title, names, remark, onSend, onClose }: { title: string; names: string[]; remark: boolean; onSend: (remark: string | undefined) => void; onClose: () => void }) {
  const [text, setText] = useState("");
  return (
    <div className="overlay" onMouseDown={onClose}>
      <form className="modal stack" style={{ gap: 12, width: "min(560px, 95vw)" }} role="dialog" aria-label={title} onMouseDown={(e) => e.stopPropagation()} onKeyDown={stops(onClose)} onSubmit={(e) => { e.preventDefault(); onSend(text.trim() ? text : undefined); }}>
        <div className="row"><h2 className="grow">{title}</h2><button type="button" className="btn ghost" aria-label="Close" onClick={onClose}>✕</button></div>
        <ul className="plain-list ims-names">{names.slice(0, 12).map((n, i) => <li key={i}>{n}</li>)}{names.length > 12 && <li className="muted">and {names.length - 12} more</li>}</ul>
        {remark && <label className="field"><span>Remark, the same for all (optional)</span><input className="input" name="remark" maxLength={MOST} autoFocus value={text} onChange={(e) => setText(e.target.value)} /></label>}
        <div className="muted small">Documents for which this answer is not possible are left as they are, and named.</div>
        <div className="row"><span className="grow" /><button type="button" className="btn" onClick={onClose}>Cancel</button><button className="btn primary" name="go" autoFocus={!remark}>{title.split(/[: ]/)[0] === "No" ? "Take the answers back" : "Do it"}</button></div>
      </form>
    </div>
  );
}

type Part = "all" | "none" | "part";
interface Mine { part: Part; amounts: Record<string, string>; remarks: string }

export function ReduceDialog({ notes, heads, onSend, onClose }: { notes: ImsNote[]; heads: { name: string; label: string }[]; onSend: (reduce: ImsReduce) => Promise<void>; onClose: () => void }) {
  const [mine, setMine] = useState<Record<number, Mine>>(() => Object.fromEntries(notes.map((n) => [n.row, { part: "all", amounts: Object.fromEntries(heads.map((h) => [h.name, inr(n.tax[h.name]) || "0"])), remarks: n.remarks }])));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (row: number, of: Partial<Mine>) => setMine((m) => ({ ...m, [row]: { ...m[row], ...of } }));
  const send = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      await onSend(Object.fromEntries(notes.map((n) => {
        const m = mine[n.row], of = (h: string) => (m.part === "all" ? n.tax[h] : m.part === "none" ? "0" : parseTyped(m.amounts[h] ?? "") ?? n.tax[h]);
        return [n.row, { ...Object.fromEntries(Object.keys(n.tax).map((h) => [h, of(h)])), remarks: m.remarks }];
      })));
    } catch (x) { setError(errorText(x)); setBusy(false); }
  };
  return (
    <div className="overlay" onMouseDown={onClose}>
      <form className="modal stack" style={{ gap: 14, width: "min(900px, 95vw)" }} role="dialog" aria-label="Input credit to give back" onMouseDown={(e) => e.stopPropagation()} onKeyDown={stops(onClose)} onSubmit={send}>
        <div className="row"><h2 className="grow">How much input credit is given back?</h2><button type="button" className="btn ghost" aria-label="Close" onClick={onClose}>✕</button></div>
        <div className="muted small">A credit note that is accepted makes the credit smaller. If the credit was not taken in full, less is given back. Say why in the remark then: the supplier and the department see it.</div>
        <div className="grid-scroll" style={{ maxHeight: "52vh" }}>
          <table className="list ims-reduce"><thead><tr><th>Credit note</th><th className="num">Its tax</th><th>Give back</th><th>Remark</th></tr></thead>
            <tbody>{notes.map((n, i) => { const m = mine[n.row]; return (
              <tr key={n.row} data-note={n.doc_no}><td><b>{n.doc_no}</b><div className="muted small">{n.party_name}</div></td>
                <td className="num">{inr(String(Object.values(n.tax).reduce((a, v) => a + Number(v), 0))) || "0"}</td>
                <td><select className="select" name={`part${i}`} aria-label={`Credit to give back for ${n.doc_no}`} autoFocus={i === 0} value={m.part} onChange={(e) => set(n.row, { part: e.target.value as Part })}><option value="all">The whole tax</option><option value="part">A part of it</option><option value="none">Nothing</option></select>
                  {m.part === "part" && <div className="ims-parts">{heads.filter((h) => Number(n.tax[h.name])).map((h) => <label key={h.name} className="field"><span>{h.label}</span><input className="input num" name={`${h.name}${i}`} inputMode="decimal" value={m.amounts[h.name]} onFocus={(e) => e.target.select()} onChange={(e) => set(n.row, { amounts: { ...m.amounts, [h.name]: e.target.value } })} /></label>)}</div>}</td>
                <td><input className="input" name={`remark${i}`} aria-label={`Remark for ${n.doc_no}`} maxLength={MOST} required={m.part !== "all"} value={m.remarks} onChange={(e) => set(n.row, { remarks: e.target.value })} /></td></tr>); })}</tbody></table>
        </div>
        {error && <div className="alert err" role="alert">{error}</div>}
        <div className="row"><span className="grow" /><button type="button" className="btn" onClick={onClose}>Cancel</button><button className="btn primary" name="go" disabled={busy}>Accept</button></div>
      </form>
    </div>
  );
}
