// Clients' books: one line for each client of the firm (B6).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { demoClients, firmPage } from "./api";
import "./accounting.css";
import { Busy, Empty, Ic, why } from "./ui";

export default function Firm() {
  const [f, setF] = useState("All clients"), nav = useNavigate();
  const q = useQuery({ queryKey: ["ac", "firm", f], queryFn: () => firmPage(f), placeholderData: (old) => old }), d = q.data, all = useQueryClient();
  const demo = useMutation({ mutationFn: demoClients, onSettled: () => all.invalidateQueries() });
  return (
    <div className="ac firm">
      <div className="ph"><h1>Clients' books</h1><div className="grow" />{d?.canSetUp && <button type="button" className="btn main" onClick={() => nav("/accounting/new")}><Ic n="plus" />Set up the books of a client</button>}</div>
      <div className="tools">{(d?.filters ?? [f]).map((x) => <button type="button" key={x} className={`btn sm ${x === f ? "main" : ""}`} onClick={() => setF(x)}>{x}</button>)}<span className="grey">A click on a client opens the books.</span><div className="grow" />{!!d?.demos && <button type="button" className="btn sm" disabled={demo.isPending} onClick={() => demo.mutate()}>{demo.isPending ? "Adding the demo clients…" : "Add the demo clients"}</button>}</div>
      {demo.error && <p className="grey" role="alert">{why(demo.error)}</p>}
      {q.error ? <Empty t="The list cannot be shown" p={why(q.error)} /> : !d ? <Busy on /> : d.rows.length ? <div className="ofl"><table className="t"><thead><tr>{d.cols.map((c, n) => <th key={c} className={n > 2 && n < 6 ? "r" : ""}>{c}</th>)}</tr></thead>
        <tbody>{d.rows.map((r) => <tr key={r.id} className="go" tabIndex={0} onClick={() => nav(`/accounting/${r.id}/home`)} onKeyDown={(e) => { if (e.key === "Enter") nav(`/accounting/${r.id}/home`); }}>{r.v.map((x, n) => <td key={n} className={n > 2 && n < 6 ? "r" : ""}>{n ? x : <><b>{x}</b>{r.demo && <> <span className="chip n">Demo</span></>}</>}</td>)}</tr>)}</tbody></table></div>
        : <Empty t={f === "All clients" ? "No books yet" : "No client in this view"} p={f === "All clients" ? "Set up the books of a client. Name, PAN and GSTIN come from the client." : "Choose All clients above."} />}
    </div>
  );
}
