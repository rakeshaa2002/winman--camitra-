// Return files of many clients at once: how a firm brings in what it filed with another software. Each file says itself whose it is.
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import PageHead, { EmptyRow } from "../components/PageHead";
import { Demo } from "../components/TdsBits";
import { FileDrop, StateOf, count, summed, toSave, wrongIn } from "../components/TdsImportBits";
import { dmyTime, errorText } from "../format";
import { tds } from "../tdsApi";
import { intake, running } from "../tdsImportApi";
import type { ImportHead } from "../tdsImportApi";

const ready = (i: ImportHead) => i.status === "parsed" && !running(i) && !i.outcome.stopped && !i.outcome.stale && toSave(i) > 0;

export default function TdsMany() {
  const [at, setAt] = useSearchParams(), batch = at.get("batch") ?? "";
  const can = useQuery({ queryKey: ["tds-tans"], queryFn: tds.tans }).data?.can.PREPARE;
  const q = useQuery({ queryKey: ["tds-many", batch], queryFn: () => intake.many(batch), staleTime: 0, refetchInterval: (x) => (x.state.data?.imports.some(running) ? 1500 : false) });
  const [ticked, setTicked] = useState<Record<number, boolean>>({}); // what was ticked or cleared by hand
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => setTicked({}), [batch]);
  const all = q.data?.imports ?? [], can_save = all.filter(ready);
  const chosen = can_save.filter((i) => ticked[i.id] ?? wrongIn(i) === 0); // one with wrong rows is ticked only by hand
  const run = async (call: () => Promise<unknown>) => { setBusy(true); setError(""); try { await call(); } catch (x) { setError(errorText(x)); } setBusy(false); };
  const bring = (files: File[]) => run(async () => { const got = await intake.bringMany(files, password); if (got.batch) setAt({ batch: got.batch }); else setAt({}); await q.refetch(); });
  const save = () => run(async () => { await intake.saveMany(chosen.map((i) => i.id)); await q.refetch(); });
  const working = all.filter(running).length;
  return (
    <div className="stack tds-many">
      <PageHead title="Import return files" way={<Link to="/tds/firm">TDS and TCS</Link>} said="Bring in returns made with another software, for all clients at once. The TAN, form, year and quarter are read from each file." />
      {can && <section className="card stack">
        <FileDrop label="Choose return files" accept=".txt,.fvu,.tds,.zip" busy={busy} onFiles={bring} hint="Return input (.txt), checked file (.fvu), file from TRACES (.tds), or a zip of them. Up to 200 at once." />
        <label className="row small wrap">Password, if the files from TRACES have one<input className="input" type="password" autoComplete="off" style={{ width: 200 }} value={password} onChange={(e) => setPassword(e.target.value)} /><span className="muted">It is used once and not kept.</span></label>
      </section>}
      {error && <div className="alert err" role="alert">{error}</div>}
      {q.error && <div className="alert err">{errorText(q.error)}</div>}
      <div className="row wrap"><h3>{batch ? "These files" : "Files brought in"}</h3>{batch && <button className="btn sm" onClick={() => setAt({})}>Show all</button>}<span className="muted small" role="status">{working > 0 && `${count(working, "file")} still being worked on`}</span><span className="grow" />
        {can && can_save.length > 0 && <button className="btn primary" disabled={busy || !chosen.length} onClick={save}>{busy ? "Saving…" : `Save ${count(chosen.length, "file")}`}</button>}</div>
      <div className="table-wrap"><table className="list">
        <thead><tr><th style={{ width: 34 }} /><th>Client</th><th>TAN</th><th>Return</th><th>File</th><th>Rows</th><th>Status</th><th /></tr></thead>
        <tbody>{all.map((i) => <tr key={i.id} data-import={i.id}>
          <td>{ready(i) && can && <input type="checkbox" aria-label={`Save ${i.name}`} checked={ticked[i.id] ?? wrongIn(i) === 0} onChange={(e) => setTicked((t) => ({ ...t, [i.id]: e.target.checked }))} />}</td>
          <td className="lead">{i.client_name || <span className="muted">Not known</span>} {i.demo && <Demo />}</td><td className="nowrap">{i.tan}</td><td className="nowrap">{i.period && `Form ${i.period.form}, Q${i.period.quarter} ${i.period.fy}`}</td>
          <td>{i.name}<div className="muted small">{dmyTime(i.at)}</div></td><td>{summed(i)}{(i.error || i.job?.error) && <div className="small minus">{i.error || i.job?.error}</div>}</td><td><StateOf i={i} /></td>
          <td><Link className="btn sm" to={`/tds/imports/${i.id}`}>{i.offers.new || i.offers.client ? "Add this TAN" : i.status === "posted" ? "Report" : "Open"}</Link></td></tr>)}
          {q.data && !all.length && <EmptyRow span={8} title="No return file yet">Choose the files above. Nothing is saved before you say so.</EmptyRow>}</tbody>
      </table></div>
    </div>
  );
}
