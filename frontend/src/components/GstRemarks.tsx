// Footnotes / Pending issues of a period: what somebody wrote beside the return. A pending issue is cleared, not deleted, and
// who cleared it and when stays with it.
import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { dmyTime, errorText } from "../format";
import { gst } from "../gstApi";
import type { Remark, Remarks } from "../gstApi";

const KINDS = [
  { kind: "FOOTNOTE", of: "footnotes", title: "Footnotes", one: "footnote", say: "A note that belongs to this return" },
  { kind: "PENDING", of: "pending", title: "Pending issues", one: "pending issue", say: "What is still to be asked, received or corrected" },
] as const;

export default function GstRemarks({ reg, on, type, found = [], onClose }: { reg: number; on: string; type: string; /** what the software itself has to say */ found?: string[]; onClose: () => void }) {
  const qc = useQueryClient();
  const key = ["gst-remarks", reg, on, type];
  const q = useQuery({ queryKey: key, queryFn: () => gst.remarks(reg, on, type), staleTime: 0, gcTime: 0 });
  const box = useRef<HTMLDivElement>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [text, setText] = useState<Record<string, string>>({ FOOTNOTE: "", PENDING: "" });
  const [change, setChange] = useState<{ id: number; text: string } | null>(null);
  useEffect(() => { if (q.data && !box.current?.contains(document.activeElement)) box.current?.querySelector<HTMLElement>("input[name=FOOTNOTE]")?.focus(); }, [!q.data]);
  const run = async (call: () => Promise<Remarks>): Promise<boolean> => {
    setBusy(true); setError("");
    try { qc.setQueryData(key, await call()); return true; } catch (e) { setError(errorText(e)); return false; } finally { setBusy(false); }
  };
  const close = () => { if ((Object.values(text).some((t) => t.trim()) || change) && !confirm("Something is written and not saved yet. Close without it?")) return; onClose(); };
  const line = (r: Remark, one: string) => (
    <li key={r.id} value={r.number} className={r.cleared_at ? "cleared" : ""} data-remark={r.number}>
      {change?.id === r.id ? <form className="row" onSubmit={async (e) => { e.preventDefault(); if (await run(() => gst.changeRemark(r.id, { text: change.text }))) setChange(null); }}>
        <input className="input grow" aria-label={`Text of ${one} ${r.number}`} autoFocus required maxLength={1000} value={change.text} onChange={(e) => setChange({ id: r.id, text: e.target.value })} /><button className="btn sm primary" disabled={busy}>Save</button><button type="button" className="btn sm" onClick={() => setChange(null)}>Cancel</button></form>
        : <div className="remark"><div className="grow"><div className="text">{r.text}</div>
          <div className="muted small">Written by {r.by || "?"} on {dmyTime(r.at)}{r.cleared_at && <> · <b>Cleared by {r.cleared_by || "?"} on {dmyTime(r.cleared_at)}</b></>}</div></div>
          {r.kind === "PENDING" && <button className={`btn sm${r.cleared_at ? "" : " primary"}`} disabled={busy} onClick={() => run(() => gst.changeRemark(r.id, { cleared: !r.cleared_at }))}>{r.cleared_at ? "Open again" : "Mark as cleared"}</button>}
          {!r.cleared_at && <><button className="btn sm" disabled={busy} onClick={() => setChange({ id: r.id, text: r.text })}>Change</button><button className="btn sm danger" disabled={busy} onClick={() => { if (confirm(`Delete ${one} ${r.number}?`)) run(() => gst.dropRemark(r.id)); }}>Delete</button></>}</div>}
    </li>
  );
  return (
    <div className="overlay" onMouseDown={close}>
      <div className="drawer" ref={box} tabIndex={-1} role="dialog" aria-label="Footnotes / Pending issues" onMouseDown={(e) => e.stopPropagation()}
           onKeyDown={(e) => { if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); if (e.repeat) return; if (change) setChange(null); else close(); } else if (e.key === "F11") e.preventDefault(); }}>
        <div className="drawer-head"><h2 className="grow">Footnotes / Pending issues {q.data && <span className="muted small">{q.data.period}</span>}</h2><button className="btn ghost" onClick={close} aria-label="Close">✕</button></div>
        <div className="drawer-body stack remarks" style={{ gap: 18 }}>
          {q.isLoading && <div className="muted">Loading…</div>}
          {q.error && !q.data && <div className="alert err">{errorText(q.error)}</div>}
          {error && <div className="alert err" role="alert">{error}</div>}
          {q.data && KINDS.map((k) => (
            <section key={k.kind} data-kind={k.kind}>
              <h3 className="grid-title">{k.title}</h3>
              {q.data[k.of].length ? <ol>{q.data[k.of].map((r) => line(r, k.one))}</ol> : <div className="muted small">None yet.</div>}
              <form className="row" onSubmit={async (e) => { e.preventDefault(); if (await run(() => gst.addRemark(reg, on, type, k.kind, text[k.kind]))) setText((t) => ({ ...t, [k.kind]: "" })); }}>
                <input className="input grow" name={k.kind} aria-label={`New ${k.one}`} placeholder={k.say} maxLength={1000} value={text[k.kind]} onChange={(e) => setText((t) => ({ ...t, [k.kind]: e.target.value }))} /><button className="btn sm primary" disabled={busy || !text[k.kind].trim()}>Add {k.one}</button></form>
            </section>
          ))}
          {found.length > 0 && <section><h3 className="grid-title">Found by the software</h3><ul className="statement-notes">{found.map((x) => <li key={x}>{x}</li>)}</ul><div className="muted small">These go away by themselves when they are put right.</div></section>}
        </div>
        <div className="drawer-foot"><div className="help-keys grow"><span><span className="kbd">Enter</span> add</span><span><span className="kbd">F12</span> or <span className="kbd">Esc</span> close</span></div><button className="btn" onClick={close}>Close</button></div>
      </div>
    </div>
  );
}
