// Where TDS and TCS begin: the work of the firm, or with ?view=list every TAN. From here to the returns of one.
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../api";
import PageHead, { EmptyRow } from "../components/PageHead";
import { Demo } from "../components/TdsBits";
import TdsBoard from "../components/TdsBoard";
import TdsNav from "../components/TdsNav";
import { errorText } from "../format";
import { tds } from "../tdsApi";
import type { Tan, TanList } from "../tdsApi";
import type { Values } from "../gstApi";

/** A new TAN, or the details of one. */
export function TanForm({ tan, types, users, onSaved, onCancel }: { tan?: Tan; types: TanList["types"]; users: TanList["users"]; onSaved: (t: { id: number }) => void; onCancel: () => void }) {
  const clients = useQuery({ queryKey: ["clients", ""], queryFn: () => api.clients(), enabled: !tan }).data;
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const save = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const data = Object.fromEntries([...new FormData(e.currentTarget)].map(([k, v]) => [k, String(v)])) as Values;
    setBusy(true); setError("");
    try { onSaved(tan ? await tds.changeTan(tan.id, data) : await tds.addTan(data)); } catch (x) { setError(errorText(x)); setBusy(false); }
  };
  return (
    <div className="overlay" onMouseDown={onCancel}>
      <form className="modal stack" style={{ gap: 12, width: "min(620px, 94vw)" }} role="dialog" aria-label={tan ? "TAN details" : "Add TAN"} onSubmit={save} onMouseDown={(e) => e.stopPropagation()} onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onCancel(); } }}>
        <h2>{tan ? "TAN details" : "Add TAN"}</h2>
        <div className="grid-2">
          {!tan && <label className="field"><span>Client</span><select className="select" name="client" required autoFocus><option value="" />{clients?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></label>}
          {!tan && <label className="field"><span>TAN</span><input className="input" name="tan" required maxLength={10} placeholder="4 letters, 5 digits, 1 letter" style={{ textTransform: "uppercase" }} /></label>}
          <label className="field"><span>Branch or division, if there is more than one TAN</span><input className="input" name="branch" maxLength={75} defaultValue={tan?.branch} /></label>
          <label className="field"><span>Deductor type</span><select className="select" name="deductor_type" defaultValue={tan?.deductor_type}><option value="" />{types.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}</select></label>
          <label className="field"><span>In charge</span><select className="select" name="in_charge" defaultValue={tan?.in_charge ?? ""}><option value="" />{users.map((u) => <option key={u.value} value={u.value}>{u.label}</option>)}</select></label>
          <label className="field"><span>TAN from</span><input className="input" type="date" name="valid_from" defaultValue={tan?.valid_from ?? ""} /></label>
          {tan && <label className="field"><span>TAN until, if it was given up</span><input className="input" type="date" name="valid_to" defaultValue={tan.valid_to ?? ""} /></label>}
        </div>
        {error && <div className="alert err" role="alert">{error}</div>}
        <div className="row"><span className="grow" /><button type="button" className="btn" onClick={onCancel}>Cancel</button><button className="btn primary" disabled={busy}>Save</button></div>
      </form>
    </div>
  );
}

export default function Tds() {
  const qc = useQueryClient(), nav = useNavigate();
  const [text, setText] = useState("");
  const [adding, setAdding] = useState(false);
  const list = useSearchParams()[0].get("view") === "list";
  const q = useQuery({ queryKey: ["tds-tans"], queryFn: tds.tans });
  const t = text.trim().toLowerCase(), all = q.data?.tans ?? [];
  const found = all.filter((r) => !t || `${r.client_name} ${r.branch} ${r.tan} ${r.in_charge_name}`.toLowerCase().includes(t));
  const add = q.data?.can.PREPARE && <button className="btn primary" onClick={() => setAdding(true)}>Add TAN</button>;
  return (
    <div className="stack">
      <PageHead title="TDS and TCS" said={list ? "Every TAN of the firm. Click one to open its returns." : "What is due next for every TAN of the firm, and what is wrong."}>
        {list && <input className="input search" aria-label="Search" placeholder="Search client, branch or end of the TAN" value={text} onChange={(e) => setText(e.target.value)} />}
        {q.data?.can.PREPARE && <Link className="btn" to="/tds/import">Import return files</Link>}
        {add}
      </PageHead>
      <TdsNav />
      {q.error && <div className="alert err">{errorText(q.error)}</div>}
      {q.data && !all.length && <section className="card stack" data-part="begin">
        <h3>How to begin</h3>
        <ol style={{ margin: 0, paddingLeft: 22, lineHeight: 1.8 }}>
          <li><b>Add the TAN</b> of a client. One client can have more than one TAN.</li>
          <li><b>Pick the form and the quarter.</b> Salary, residents, non-residents and TCS each have their own form, for every quarter of the year.</li>
          <li><b>Fill the tabs in turn:</b> Deductor, Employees or Deductees, Challans, Deductions. Then Check, Return file and Filing.</li>
        </ol>
        <div>{add || <span className="muted small">Ask somebody who may prepare returns to add the TAN.</span>}</div>
      </section>}
      {!list ? <TdsBoard /> : <div className="table-wrap"><table className="list">
        <thead><tr><th>Client</th><th>TAN</th><th>Branch</th><th>Deductor type</th><th>In charge</th><th /></tr></thead>
        <tbody>
          {found.map((r) => <tr key={r.id} className="clickable" onClick={() => nav(`/tds/${r.id}`)}><td className="lead"><Link to={`/tds/${r.id}`} onClick={(e) => e.stopPropagation()}>{r.client_name}</Link> {r.demo && <Demo />}</td><td className="nowrap">{r.tan}</td><td>{r.branch}</td><td>{r.deductor_type_label}</td><td>{r.in_charge_name}</td><td className="acts"><Link className="btn sm" to={`/tds/firm/${r.id}`} title="Branch, type, who is in charge, and all quarters" onClick={(e) => e.stopPropagation()}>Details</Link></td></tr>)}
          {q.data && !found.length && (all.length ? <EmptyRow span={6} title="Nothing found">Try part of the name.</EmptyRow> : <EmptyRow span={6} title="No TAN entered yet" action={add}>Add the TAN of a client to begin their TDS returns.</EmptyRow>)}
        </tbody>
      </table></div>}
      {adding && q.data && <TanForm types={q.data.types} users={q.data.users} onCancel={() => setAdding(false)} onSaved={(x) => { qc.invalidateQueries({ queryKey: ["tds-tans"] }); setAdding(false); nav(`/tds/firm/${x.id}`); }} />}
    </div>
  );
}
