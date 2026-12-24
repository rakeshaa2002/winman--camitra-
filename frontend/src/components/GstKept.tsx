// A record that is kept with a return because it cannot be made again: the errors a check found, the error report of the
// portal, the rows that were deleted, what the portal held before a reset. It is opened by itself once, and can be had as
// an Excel file whenever it is needed again.
import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { dmy, dmyTime, errorText, figure } from "../format";
import { gst } from "../gstApi";

const TONE: Record<string, string> = { VALIDATION: "err", ERROR_REPORT: "err", DELETED_ROWS: "warn", RESET_CLEARED: "warn", RESET_CAPTURE: "info" };
const shown = (v: string | number | null) => (v === null || v === "" ? "" : /^\d{4}-\d\d-\d\d$/.test(String(v)) ? dmy(String(v)) : /^-?\d+\.\d\d$/.test(String(v)) ? figure(String(v)) : String(v).replace(/\b(\d{4})-(\d\d)-(\d\d)\b/g, "$3-$2-$1"));

export default function GstKept({ id, more, onClose }: { id: number; /** how many others wait to be shown after this one */ more?: number; onClose: () => void }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["gst-kept", id], queryFn: () => gst.kept(id), staleTime: Infinity });
  const k = q.data;
  const [error, setError] = useState("");
  // shown once by itself: from now on it is found in the list of what is kept
  useEffect(() => { if (k && !k.seen) gst.keptSeen(id).then(() => { qc.invalidateQueries({ queryKey: ["gst-screen"] }); qc.invalidateQueries({ queryKey: ["gst-filing"] }); }, () => {}); }, [k?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const get = (call: () => Promise<unknown>) => { setError(""); call().catch((e) => setError(errorText(e))); };
  const wide = (k?.columns.length ?? 0) > 5;
  return (
    <div className="overlay" onMouseDown={onClose}>
      <div className={`modal stack kept${wide ? " kept-wide" : ""}`} style={{ gap: 12 }} role="dialog" aria-label={k?.title ?? "Kept record"} data-kind={k?.kind} onMouseDown={(e) => e.stopPropagation()}
           onKeyDown={(e) => { e.stopPropagation(); if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); onClose(); } }}>
        <div className="row"><h2 className="grow">{k?.title ?? "…"}</h2>{k && <span className="badge">{k.kind_label}</span>}</div>
        {q.error && <div className="alert err">{errorText(q.error)}</div>}
        {k && <>
          <div className="muted small">{[k.of, k.gstin, `${dmyTime(k.at)}${k.by ? ` by ${k.by}` : ""}`].filter(Boolean).join(" · ")}</div>
          {k.message && <div className={`alert ${TONE[k.kind] ?? "info"}`} role={TONE[k.kind] === "err" ? "alert" : "status"}>{k.message}</div>}
          {k.facts.length > 0 && <div className="row facts">{k.facts.map(([label, value]) => <span key={label} className="fact"><b>{value}</b> {label}</span>)}</div>}
          {k.columns.length > 0 && (
            <div className="kept-scroll">
              <table className="list kept-table">
                <thead><tr>{k.columns.map((c, i) => <th key={i}>{c}</th>)}</tr></thead>
                <tbody>
                  {k.lines.map((line, i) => <tr key={i}>{line.map((v, j) => <td key={j} className={/^-?\d+(\.\d+)?$/.test(String(v ?? "")) && j > 1 ? "num" : ""}>{k.columns[j] === "Everything else" ? <span className="muted small rest">{String(v ?? "").replace(/^\{|\}$/g, "")}</span> : shown(v)}</td>)}</tr>)}
                  {!k.lines.length && <tr><td colSpan={k.columns.length} className="muted">No rows.</td></tr>}
                </tbody>
              </table>
            </div>
          )}
          {k.more > 0 && <div className="muted small">{k.more} more row{k.more === 1 ? "" : "s"}: all of them are in the Excel file.</div>}
          {k.notes.map((n) => <div key={n} className="muted small">{n}</div>)}
        </>}
        {error && <div className="alert err" role="alert">{error}</div>}
        <div className="row">
          {k && k.columns.length > 0 && <button className="btn" onClick={() => get(() => gst.keptExcel(id))}>Excel</button>}
          {k?.file && <button className="btn" title={k.file} onClick={() => get(() => gst.keptFile(id))}>Download the file</button>}
          <span className="grow" />
          <button className="btn primary" autoFocus onClick={onClose}>{more ? `Next (${more} more)` : "Close"}</button>
        </div>
      </div>
    </div>
  );
}
