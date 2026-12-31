// One TAN and one year: every form by quarter, with where it stands and until when it is due.
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import PageHead from "../components/PageHead";
import { Demo, Masked, Status } from "../components/TdsBits";
import { dmy, errorText, inr, today } from "../format";
import { tds } from "../tdsApi";
import { TanForm } from "./Tds";

export default function TdsTan() {
  const id = Number(useParams().id), nav = useNavigate(), qc = useQueryClient();
  const [at, setAt] = useSearchParams();
  const fy = at.get("fy") ?? undefined;
  const q = useQuery({ queryKey: ["tds-tan", id, fy], queryFn: () => tds.tan(id, fy), staleTime: 0, placeholderData: (old) => old });
  const list = useQuery({ queryKey: ["tds-tans"], queryFn: tds.tans });
  const [details, setDetails] = useState(false);
  const [error, setError] = useState("");
  const d = q.data;
  const open = async (purpose: string, quarter: number, existing: number | null) => {
    if (existing) { nav(`/tds/returns/${existing}`); return; }
    try { nav(`/tds/returns/${(await tds.open(id, { purpose, fy: d!.fy, quarter })).id}`); } catch (x) { setError(errorText(x)); }
  };
  const remove = async () => {
    if (!window.confirm("Delete this TAN? It has nothing in it that would be lost: one with challans or deductions cannot be deleted.")) return;
    try { await tds.removeTan(id); qc.invalidateQueries({ queryKey: ["tds-tans"] }); nav("/tds/firm"); } catch (x) { setError(errorText(x)); }
  };
  const now = d?.years.find((y) => today() >= `${y.fy.slice(0, 4)}-04-01`)?.fy; // the year that is running: its sheet opens at this month
  if (q.error) return <div className="alert err">{errorText(q.error)}</div>;
  if (!d) return <div className="muted">Loading…</div>;
  return (
    <div className="stack">
      <PageHead title={<>{d.client_name} {d.demo && <Demo />}</>} way={<Link to="/tds/firm">TDS and TCS</Link>} said={<>TAN <Masked number={d.tan} what="tan" id={d.id} can={d.can.PAN} />{d.branch && `, ${d.branch}`}{d.deductor_type_label && `, ${d.deductor_type_label}`}{d.valid_to && `, until ${dmy(d.valid_to)}`}</>}>
        <select className="select" aria-label="Year" value={d.fy} onChange={(e) => setAt({ fy: e.target.value })}>{d.years.map((y) => <option key={y.fy} value={y.fy}>{y.label}</option>)}</select>
        <Link className="btn" to={`/tds/${id}/payments${d.fy === now ? "" : `?month=${Number(d.fy.slice(0, 4)) + 1}-03`}`}>Payment sheet</Link>
        {d.can.PREPARE && <button className="btn" onClick={() => setDetails(true)}>TAN details</button>}
        {d.can.PREPARE && <button className="btn" onClick={remove}>Delete</button>}
      </PageHead>
      {error && <div className="alert err" role="alert">{error}</div>}
      <div className="table-wrap"><table className="list quarter-table">
        <thead><tr><th>Form</th>{[1, 2, 3, 4].map((n) => <th key={n}>Quarter {n}</th>)}</tr></thead>
        <tbody>{d.forms.map((f) => <tr key={f.purpose}><td><b>{f.form}</b>{f.earlier && <span className="muted"> ({f.earlier})</span>}<div className="muted small">{f.title}</div></td>
          {f.quarters.map((c) => <td key={c.quarter}><button className="quarter-cell" data-form={f.form} data-quarter={c.quarter} disabled={!c.begun_yet && !c.return} onClick={() => open(f.purpose, c.quarter, c.return)}>
            <span className="small muted">{c.period}</span>
            {c.status ? <><Status code={c.status} label={c.status_label} />{c.rows > 0 && <span className="small">{c.rows} {c.rows === 1 ? "row" : "rows"}, tax {inr(c.tax) || "0"}</span>}</> : <span className="muted">{c.begun_yet ? "Not started" : "Not begun yet"}</span>}
            {c.due_date && <span className={`small${c.status && !["DRAFT", "REVIEW", "READY", "REJECTED"].includes(c.status) ? " muted" : c.status && c.due_date < today() ? " minus" : " muted"}`}>Due {dmy(c.due_date)}</span>}
          </button></td>)}</tr>)}</tbody>
      </table></div>
      {details && list.data && <TanForm tan={d} types={list.data.types} users={list.data.users} onCancel={() => setDetails(false)} onSaved={() => { setDetails(false); q.refetch(); list.refetch(); }} />}
    </div>
  );
}
