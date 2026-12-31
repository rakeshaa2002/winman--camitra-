// The draft of the return, to read, print and send, and what the client answered. A yes holds for that draft only: when the return changes,
// the client has to be asked again. CA Mitra sends nothing by itself; it keeps the draft that was sent.
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { dmy, errorText, today } from "../format";
import { tds } from "../tdsApi";
import type { Header } from "../tdsApi";
import { out } from "../tdsFileApi";
import type { Approval } from "../tdsFileApi";
import { PaperPanel } from "./GstPaper";

const TONE = { "": "warn", APPROVED: "ok", CHANGES: "err" } as const;

function DraftPanel({ head, full, onFull, onClose }: { head: Header; full: boolean; onFull: (v: boolean) => void; onClose: () => void }) {
  const q = useQuery({ queryKey: ["tds-paper", head.id, "draft", full], queryFn: () => out.draft(head.id, full), staleTime: 0, gcTime: 0 });
  return <PaperPanel q={q} who={head.client_name} onFile={(as) => out.draftFile(head.id, full, as)} onClose={onClose}
                     extra={head.can.PAN && <label className="row small nowrap"><input type="checkbox" checked={full} onChange={(e) => onFull(e.target.checked)} />Full PANs</label>} />;
}

export default function TdsDraft({ head, open = false }: { head: Header; /** the paper is there at once */ open?: boolean }) {
  const ret = head.id, qc = useQueryClient();
  const q = useQuery({ queryKey: ["tds-return", ret, "approvals"], queryFn: () => out.approvals(ret), staleTime: 0 });
  const [paper, setPaper] = useState(open), [full, setFull] = useState(false), [form, setForm] = useState<"" | "send" | number>(""), [error, setError] = useState(""), [busy, setBusy] = useState(false);
  const d = q.data, can = head.can.PREPARE && !head.locked;
  const work = async (step: () => Promise<unknown>) => { setBusy(true); setError(""); try { await step(); setForm(""); await qc.invalidateQueries({ queryKey: ["tds-return", ret, "approvals"] }); } catch (x) { setError(errorText(x)); } finally { setBusy(false); } };
  const text = (e: React.FormEvent<HTMLFormElement>) => { e.preventDefault(); const f = new FormData(e.currentTarget); return { v: (k: string) => String(f.get(k) ?? ""), file: (f.get("file") as File | null)?.size ? (f.get("file") as File) : null }; };
  const line = (a: Approval) => (
    <tr key={a.id} data-approval={a.answer || "WAITING"}><td className="nowrap">{dmy(a.sent_on)}</td><td>{a.sent_to}<div className="muted small">{a.way}, sent by {a.by}</div></td>
      <td><span className={`badge ${TONE[a.answer]}`}>{a.answer_label}</span>{!a.current && <div className="small minus">The return has changed since. Ask again.</div>}</td>
      <td>{a.answer && <>{a.answered_by}, {dmy(a.answered_on)}</>}{a.note && <div className="small">{a.note}</div>}</td>
      <td className="acts"><button className="btn sm" disabled={!head.can.PAN} title={head.can.PAN ? a.draft.name : "Your role may not see full PANs"} onClick={() => tds.file(a.draft.id).catch((x) => setError(errorText(x)))}>The draft</button>
        {a.evidence && <button className="btn sm" title={a.evidence.name} onClick={() => tds.file(a.evidence!.id).catch((x) => setError(errorText(x)))}>The answer</button>}
        {can && !a.answer && <button className="btn sm" onClick={() => setForm(a.id)}>Enter the answer</button>}</td></tr>
  );
  return (
    <section className="card stack" data-part="draft">
      <div className="row wrap"><h3>Draft for the client</h3>{d?.approved && <span className="badge ok">Approved by the client</span>}<span className="grow" />
        <button className="btn" onClick={() => setPaper(true)}>Open the draft</button>{can && <button className="btn" onClick={() => setForm("send")}>It was sent to the client…</button>}</div>
      <p className="muted small">In the order of the official form. {head.locked ? "" : "Every page says DRAFT until the return is filed. "}Print it as a PDF or save it as Word, send it from your own email, and note it here: the draft as it is now is kept with the answer.</p>
      {(error || q.error) && <div className="alert err" role="alert">{error || errorText(q.error)}</div>}
      {form === "send" && d && <form className="row wrap ends" onSubmit={(e) => { const { v } = text(e); work(() => out.sentDraft(ret, { way: v("way"), sent_to: v("sent_to"), sent_on: v("sent_on"), full: v("full") === "1" })); }}>
        <label className="field"><span>How</span><select className="select" name="way" required defaultValue="" autoFocus><option value="" disabled>Choose</option>{d.ways.map((w) => <option key={w.value} value={w.value}>{w.label}</option>)}</select></label>
        <label className="field grow"><span>To whom</span><input className="input" name="sent_to" required maxLength={200} placeholder="Name, and the address or number" /></label>
        <label className="field"><span>On</span><input className="input" type="date" name="sent_on" required defaultValue={today()} max={today()} /></label>
        {head.can.PAN && <label className="row small nowrap tick"><input type="checkbox" name="full" value="1" defaultChecked={full} />With full PANs</label>}
        <button className="btn primary" disabled={busy}>Save</button><button type="button" className="btn" onClick={() => setForm("")}>Cancel</button></form>}
      {typeof form === "number" && <form className="row wrap ends" onSubmit={(e) => { const { v, file } = text(e); work(() => out.answered(form, { answer: v("answer"), answered_by: v("answered_by"), answered_on: v("answered_on"), note: v("note") }, file)); }}>
        <label className="field"><span>The answer</span><select className="select" name="answer" required defaultValue="" autoFocus><option value="" disabled>Choose</option><option value="APPROVED">Approved</option><option value="CHANGES">Wants changes</option></select></label>
        <label className="field"><span>Who answered</span><input className="input" name="answered_by" required maxLength={120} /></label>
        <label className="field"><span>On</span><input className="input" type="date" name="answered_on" required defaultValue={today()} max={today()} /></label>
        <label className="field grow"><span>Note, or what is to change</span><input className="input" name="note" maxLength={500} /></label>
        <label className="field"><span>The email or signed page, if there is one</span><input className="input" type="file" name="file" /></label>
        <button className="btn primary" disabled={busy}>Save</button><button type="button" className="btn" onClick={() => setForm("")}>Cancel</button></form>}
      {d && d.rows.length > 0 && <div className="grid-scroll"><table className="list tight"><thead><tr><th>Sent</th><th>To</th><th>Answer</th><th>By and note</th><th /></tr></thead><tbody>{d.rows.map(line)}</tbody></table></div>}
      {paper && <DraftPanel head={head} full={full} onFull={setFull} onClose={() => setPaper(false)} />}
    </section>
  );
}
