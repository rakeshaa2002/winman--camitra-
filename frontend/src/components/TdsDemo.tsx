// The made-up client of the TDS module: one button takes it away, one opens it.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { errorText } from "../format";
import { work } from "../tdsWorkApi";

export default function TdsDemo() {
  const qc = useQueryClient(), nav = useNavigate(), q = useQuery({ queryKey: ["tds-where"], queryFn: work.where, staleTime: 0, retry: false }), there = q.data?.has_demo;
  const drop = useMutation({ mutationFn: work.removeDemo, onSuccess: () => qc.clear() }), load = useMutation({ mutationFn: work.demo, onSuccess: () => { qc.clear(); nav("/tds"); } });
  if (!q.data) return null; // no right to see TDS
  return (
    <section className="card stack">
      <h2>TDS demo client</h2>
      <p className="muted" style={{ margin: 0 }}>A made-up client to try everything with. It is never sent to a government site. Removing it takes away everything that was typed in it; your own clients are not touched.</p>
      <div>{there ? <button type="button" className="btn" disabled={drop.isPending} onClick={() => { if (window.confirm("Remove the demo client with everything that was typed in it?")) drop.mutate(); }}>Remove the demo data</button>
        : <button type="button" className="btn" disabled={load.isPending} onClick={() => load.mutate()}>Open demo client</button>}</div>
      {(drop.error || load.error) && <div className="alert err">{errorText(drop.error || load.error)}</div>}
    </section>
  );
}
