// Data into and out of one return as files: the Excel format, files brought in, and the last one taken back.
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router-dom";
import PageHead, { EmptyRow } from "../components/PageHead";
import { Demo } from "../components/TdsBits";
import { FileDrop, StateOf, summed } from "../components/TdsImportBits";
import { dmyTime, errorText } from "../format";
import { tds } from "../tdsApi";
import { intake, running } from "../tdsImportApi";

const ACCEPT = ".xlsx,.xlsm,.csv,.txt,.fvu,.tds,.zip,.pdf,.csi";

export default function TdsBring() {
  const id = Number(useParams().id), nav = useNavigate(), qc = useQueryClient();
  const head = useQuery({ queryKey: ["tds-return", id], queryFn: () => tds.header(id), staleTime: 0 });
  const q = useQuery({ queryKey: ["tds-imports", id], queryFn: () => intake.ofReturn(id), staleTime: 0, refetchInterval: (x) => (x.state.data?.imports.some(running) ? 1500 : false) });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const h = head.data, may = !!h?.can.PREPARE && !h.locked;
  const run = async (what: string, call: () => Promise<unknown>) => {
    setBusy(what); setError("");
    try { await call(); } catch (x) { setError(errorText(x)); }
    setBusy("");
  };
  if (head.error) return <div className="alert err">{errorText(head.error)}</div>;
  if (!h) return <div className="muted">Loading…</div>;
  const back = `/tds/returns/${id}`;
  const bring = (files: File[]) => run("bring", async () => {
    const got = (await intake.bring(id, files)).imports;
    if (got.length === 1) nav(`/tds/imports/${got[0].id}`); else await q.refetch();
  });
  const undo = (imp: number, name: string) => {
    if (window.confirm(`Take back "${name}"? The return becomes as it was before this file was saved.`)) run("undo", async () => { await intake.step(imp, "undo"); await q.refetch(); qc.removeQueries({ queryKey: ["tds-table", id] }); });
  };
  const get = (what: "blank" | "mine" | "only", year = false) => run(what + year, () => intake.workbook(id, what, year));
  return (
    <div className="stack mid tds-bring">
      <PageHead title={<>Import and export {h.demo && <Demo />}</>} way={<><Link to="/tds">TDS and TCS</Link> / <Link to={back}>{h.client_name}, Form {h.form}, Q{h.quarter} {h.fy}</Link></>} said="Bring a file in, check every row, then save. Until you save, nothing in the return changes.">
        <Link className="btn" to={back}>Back to the return</Link>
      </PageHead>
      {error && <div className="alert err" role="alert">{error}</div>}
      {h.locked && <div className="alert info">This return is filed, so nothing can be brought in. The data can still be downloaded.</div>}
      <div className="bring-cards">
        <section className="card stack"><h3>1. Fill in Excel</h3>
          <p className="muted small">One sheet for challans, one for {h.purpose === "TCS" ? "collections" : "deductions"}{q.data?.salary ? ", and the sheets for the yearly salary" : ""}. The first sheet explains every column.</p>
          <div className="row wrap"><button className="btn" disabled={!!busy} onClick={() => get("blank")}>Blank format</button><button className="btn" disabled={!!busy} onClick={() => get("mine")}>Format with my data</button></div>
          <div className="muted small">To read or send on, without bringing it back:</div>
          <div className="row wrap"><button className="btn sm" disabled={!!busy} onClick={() => get("only")}>Data of this quarter</button><button className="btn sm" disabled={!!busy} onClick={() => get("only", true)}>Data of the year</button></div>
        </section>
        <section className="card stack"><h3>2. Bring a file in</h3>
          {may ? <FileDrop label="Choose files" accept={ACCEPT} busy={busy === "bring"} onFiles={bring} hint="Or drop them here. The software sees by itself what each file is." /> : <p className="muted">{h.locked ? "Not possible in a filed return." : "You do not have the right to change this return."}</p>}
          <ul className="muted small plain-list tight"><li><b>Excel</b>: our format, or your own sheet</li><li><b>Old return</b>: .txt, .fvu, .tds or a zip of it</li><li><b>Challans</b>: receipts as PDF, or the list of payments as Excel or CSV</li></ul>
        </section>
      </div>
      <h3>Files of this return</h3>
      <div className="table-wrap"><table className="list">
        <thead><tr><th>File</th><th>What it is</th><th>Brought in</th><th>Rows</th><th>Status</th><th /></tr></thead>
        <tbody>{q.data?.imports.map((i) => <tr key={i.id} data-import={i.id}><td className="lead"><Link to={`/tds/imports/${i.id}`}>{i.name}</Link></td><td>{i.kind_label}</td><td className="nowrap">{dmyTime(i.at)}<div className="muted small">{i.by}</div></td><td>{summed(i)}</td><td><StateOf i={i} /></td>
          <td className="nowrap"><Link className="btn sm" to={`/tds/imports/${i.id}`}>{i.status === "posted" || i.status === "undone" ? "Report" : "Open"}</Link>{q.data.last === i.id && may && <button className="btn sm" style={{ marginLeft: 6 }} disabled={!!busy || running(i)} onClick={() => undo(i.id, i.name)}>Take back</button>}</td></tr>)}
          {q.data && !q.data.imports.length && <EmptyRow span={6} title="No file yet">A file you bring in is listed here, with what came of it.</EmptyRow>}</tbody>
      </table></div>
      {q.error && <div className="alert err">{errorText(q.error)}</div>}
    </div>
  );
}
