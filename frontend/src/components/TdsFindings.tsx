// Everything that stands between this return and its file, in one list that stays open while it is worked through.
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { dmyTime, errorText } from "../format";
import { tds } from "../tdsApi";
import type { Finding, Header, Screen } from "../tdsApi";

const LEVEL: Record<Finding["level"], { label: string; tone: string }> = { error: { label: "Error", tone: "err" }, warning: { label: "Warning", tone: "warn" }, note: { label: "Note", tone: "" } };
/** Its key begins with that of the return, so every change of the return reads it again. */
const keyOf = (ret: number) => ["tds-return", ret, "findings"];
export const useFindings = (ret: number, on: boolean) => useQuery({ queryKey: keyOf(ret), queryFn: () => tds.findings(ret), staleTime: 0, enabled: on });
const many = (n: number, what: string) => `${n} ${what}${n === 1 ? "" : "s"}`;
export const counted = (c: { errors: number; warnings: number }) => (c.errors || c.warnings ? [c.errors && many(c.errors, "error"), c.warnings && many(c.warnings, "warning")].filter(Boolean).join(", ") : "Nothing to correct");

export default function TdsFindings({ head, screens, onGo, onClose }: { head: Header; screens: Record<string, string>; onGo: (screen: Screen, row: number | null, field: string) => void; onClose: () => void }) {
  const qc = useQueryClient(), q = useFindings(head.id, true);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [all, setAll] = useState(false); // the accepted ones and the notes too
  const [at, setAt] = useState("");
  const d = q.data, can = head.can.PREPARE && !head.locked;
  const work = async (f: () => Promise<unknown>) => { setError(""); try { qc.setQueryData(keyOf(head.id), await f()); setPicked(new Set()); setReason(""); } catch (x) { setError(errorText(x)); q.refetch(); } };
  const open = (d?.findings ?? []).filter((f) => f.level !== "note" && !f.accepted), rest = (d?.findings ?? []).filter((f) => f.level === "note" || f.accepted);
  const chosen = open.filter((f) => picked.has(f.key));
  const flip = (k: string) => setPicked((s) => { const n = new Set(s); if (!n.delete(k)) n.add(k); return n; });
  const line = (f: Finding) => (
    <tr key={f.key} className={`clickable${at === f.key ? " now" : ""}`} data-finding={f.code} onClick={() => { setAt(f.key); onGo(f.screen, f.row, f.field); }}>
      <td className="pick" onClick={(e) => e.stopPropagation()}>{f.level === "warning" && !f.accepted && can && <input type="checkbox" aria-label={`Accept: ${f.text}`} checked={picked.has(f.key)} onChange={() => flip(f.key)} />}</td>
      <td><span className={`badge ${f.accepted ? "ok" : LEVEL[f.level].tone}`}>{f.accepted ? "Accepted" : LEVEL[f.level].label}</span></td>
      <td><button type="button" className="as-text-btn">{f.text}</button>{f.accepted && <div className="muted small">{f.accepted.reason} ({f.accepted.by}, {dmyTime(f.accepted.at)}) {can && <button className="link-btn" onClick={(e) => { e.stopPropagation(); work(() => tds.takeBack(head.id, f.accepted!.id)); }}>Take back</button>}</div>}</td>
      <td className="nowrap">{screens[f.screen] ?? f.screen}</td><td>{f.where}</td><td>{f.column}</td>
    </tr>
  );
  return (
    <section className="tds-findings" aria-label="To correct">
      <div className="row head"><b>To correct</b><span className="grow small" role="status">{d ? counted(d.count) : "Looking…"}{d && !d.count.errors && d.count.warnings > 0 && ". Each warning needs a reason before the return can be made ready."}</span>
        {rest.length > 0 && <button className="btn sm ghost" aria-expanded={all} onClick={() => setAll(!all)}>{all ? "Hide" : "Show"} notes and accepted ({rest.length})</button>}
        <button className="btn sm ghost" aria-label="Close the list" onClick={onClose}>✕</button></div>
      {(error || q.error) && <div className="alert err" role="alert">{error || errorText(q.error)}</div>}
      {chosen.length > 0 && <form className="row accept" onSubmit={(e) => { e.preventDefault(); work(() => tds.accept(head.id, chosen.map((f) => f.key), reason)); }}>
        <label className="grow row"><span className="nowrap">{chosen.length === 1 ? "Why this may stay" : `Why these ${chosen.length} may stay`}</span><input className="input grow" name="reason" required maxLength={300} autoFocus value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Your name is noted with it; the reviewer sees both" /></label>
        <button className="btn sm primary">Accept</button><button type="button" className="btn sm" onClick={() => setPicked(new Set())}>Cancel</button></form>}
      {d && (open.length > 0 || (all && rest.length > 0)) && <div className="lines"><table className="list tight"><thead><tr><th /><th>Severity</th><th>Message</th><th>Screen</th><th>Row</th><th>Field</th></tr></thead><tbody>{open.map(line)}{all && rest.map(line)}</tbody></table></div>}
      {d && !open.length && <div className="muted small">{d.count.accepted ? "Every warning has a reason." : "Nothing stands in the way."}</div>}
    </section>
  );
}
