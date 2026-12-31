// What has to be done soon, for the person who is signed in. A reminder goes away when the work is done, or when it is marked as seen.
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { errorText } from "../format";
import { firm } from "../tdsFirmApi";

const SHOWN = 3;

export default function TdsReminders() {
  const qc = useQueryClient(), [all, setAll] = useState(false), [more, setMore] = useState(false), [error, setError] = useState("");
  const q = useQuery({ queryKey: ["tds-reminders", all], queryFn: () => firm.reminders(all), staleTime: 0 });
  const act = async (what: () => Promise<unknown>) => { setError(""); try { await what(); await qc.invalidateQueries({ queryKey: ["tds-reminders"] }); } catch (x) { setError(errorText(x)); } };
  const rows = q.data?.rows ?? [];
  if (!q.data) return q.error ? <div className="alert err" role="alert">{errorText(q.error)}</div> : null;
  return (
    <section className="card reminders" aria-label="Reminders">
      <div className="row wrap"><h2>Reminders</h2><span className="muted small grow">{rows.length ? `${rows.length} open${q.data.late ? `, ${q.data.late} late` : ""}` : "Nothing is due soon."}</span>
        <label className="check small"><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> Of everybody</label>
        <button className="btn sm" onClick={() => act(firm.remindAgain)}>Look again</button></div>
      {error && <div className="alert err" role="alert">{error}</div>}
      {rows.length > 0 && <ul>{(more ? rows : rows.slice(0, SHOWN)).map((r) => (
        <li key={r.id} className={r.late ? "late" : ""} data-reminder={r.id}><Link to={r.link || "/tds/firm"} className="grow">{r.text}</Link>{all && <span className="muted small nowrap">{r.to_name || "Nobody in charge"}</span>}
          <button className="link-btn small" onClick={() => act(() => firm.reminderSeen(r.id))}>Mark as seen</button></li>))}</ul>}
      {rows.length > SHOWN && <button className="link-btn small" onClick={() => setMore(!more)}>{more ? "Show fewer" : `Show ${rows.length - SHOWN} more`}</button>}
      {!q.data.mail && rows.length > 0 && <div className="muted small">They are shown here only: e-mail is not set up on this installation.</div>}
    </section>
  );
}
