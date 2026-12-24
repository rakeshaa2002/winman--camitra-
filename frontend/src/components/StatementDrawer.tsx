// A read-only schedule behind a computed row, e.g. the four advance tax instalments behind interest u/s 234C.
// Every figure comes from the server; there is nothing to type or save.
import { useEffect, useRef } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
import { errorText, inr } from "../format";

export default function StatementDrawer({ compId, nodeKey, onClose }: { compId: number; nodeKey: string; onClose: () => void }) {
  const q = useQuery({ queryKey: ["statement", compId, nodeKey], queryFn: () => api.statement(compId, nodeKey), gcTime: 0, staleTime: 0 });
  const ref = useRef<HTMLDivElement>(null);
  // after the mouse press that opened it: the press itself puts the focus back on the sheet, and Esc would go there
  useEffect(() => { const t = setTimeout(() => ref.current?.focus(), 0); return () => clearTimeout(t); }, []);
  const s = q.data;
  return (
    <div className="overlay" onMouseDown={onClose}>
      <div className="drawer" ref={ref} tabIndex={-1} role="dialog" aria-label={s?.title ?? "Schedule"} onMouseDown={(e) => e.stopPropagation()}
           onKeyDown={(e) => { if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); onClose(); } else if (e.key === "F11") e.preventDefault(); }}>
        <div className="drawer-head">
          <h2 className="grow">{s?.title ?? "Schedule"}</h2>
          <button className="btn ghost" onClick={onClose} aria-label="Close">✕</button>
        </div>
        <div className="drawer-body">
          {q.isLoading && <div className="muted">Loading…</div>}
          {q.error && <div className="alert err">{errorText(q.error)}</div>}
          {s && <>
            <table className="statement">
              <thead><tr><th>Particulars</th>{s.columns.map((c) => <th key={c} className="num">{c}</th>)}</tr></thead>
              <tbody>
                {s.rows.map((r) => (
                  <tr key={r.label} className={r.style}>
                    <th scope="row">{r.label}</th>
                    {r.values.map((v, i) => <td key={i} className="num">{v === null ? "" : r.kind === "percent" ? `${v}%` : inr(v)}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
            <ul className="statement-notes">{s.notes.map((n) => <li key={n}>{n}</li>)}</ul>
          </>}
        </div>
        <div className="drawer-foot">
          <span className="grow muted small">Worked out from the sheet; nothing to type here. <span className="kbd">F12</span> or <span className="kbd">Esc</span> close</span>
          <button className="btn" onClick={onClose}>Close</button>
        </div>
      </div>
    </div>
  );
}
