// The steps of a quarter, as the firm wants them: from the preparer to the reviewer, each counted from a last day.
import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { errorText } from "../format";
import { firm } from "../tdsFirmApi";
import type { Step } from "../tdsFirmApi";
import { SidePanel } from "./GstForms";

export default function TdsSteps({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient(), q = useQuery({ queryKey: ["tds-steps"], queryFn: firm.steps, staleTime: 0, gcTime: 0 }), d = q.data;
  const [rows, setRows] = useState<Step[]>([]), [error, setError] = useState(""), [busy, setBusy] = useState(false);
  useEffect(() => { if (d) setRows(d.steps); }, [d]);
  const set = (i: number, change: Partial<Step>) => setRows((old) => old.map((r, n) => (n === i ? { ...r, ...change } : r)));
  const move = (i: number, by: number) => setRows((old) => { const out = [...old], [r] = out.splice(i, 1); out.splice(i + by, 0, r); return out; });
  const save = async (steps: Step[] | null) => {
    setBusy(true); setError("");
    try { qc.setQueryData(["tds-steps"], await firm.saveSteps(steps)); onClose(); } catch (x) { setError(errorText(x)); setBusy(false); }
  };
  const may = !!d?.can.REVIEW;
  const pick = (i: number, k: "by" | "what" | "fact", label: string, of: { value: string; label: string }[]) => <select className="select" aria-label={`${label}, step ${i + 1}`} disabled={!may} value={rows[i][k]} onChange={(e) => set(i, { [k]: e.target.value })}>{of.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select>;
  return (
    <SidePanel title="Steps of a quarter" wide onClose={onClose} foot={<>{may && d?.own && <button className="btn" disabled={busy} onClick={() => save(null)}>Back to the usual steps</button>}<span className="grow" /><button className="btn" onClick={onClose}>{may ? "Cancel" : "Close"}</button>{may && <button className="btn primary" disabled={busy} onClick={() => save(rows)}>Save</button>}</>}>
      {!!q.error && <div className="alert err">{errorText(q.error)}</div>}{error && <div className="alert err" role="alert">{error}</div>}
      {d && <>
        <p className="muted">New tasks are made with these steps. Tasks that are there already stay as they are. A step that CA Mitra sees by itself is ticked when the return says so.</p>
        <div className="grid-scroll"><table className="list step-table"><thead><tr><th>What is done</th><th>By</th><th>Days before</th><th>Last day of</th><th>Ticked</th>{may && <th />}</tr></thead>
          <tbody>{rows.map((r, i) => <tr key={i} data-step={i + 1}><td><input className="input" aria-label={`Step ${i + 1}`} disabled={!may} maxLength={120} value={r.name} onChange={(e) => set(i, { name: e.target.value })} /></td><td>{pick(i, "by", "By", d.by)}</td>
            <td><input className="input num" type="number" aria-label={`Days before, step ${i + 1}`} title="Below zero: days after the last day" disabled={!may} value={r.days} onChange={(e) => set(i, { days: Number(e.target.value) })} /></td><td>{pick(i, "what", "Last day of", d.what)}</td><td>{pick(i, "fact", "Ticked", d.facts)}</td>
            {may && <td className="nowrap"><button className="btn sm" aria-label={`Up, step ${i + 1}`} disabled={!i} onClick={() => move(i, -1)}>↑</button> <button className="btn sm" aria-label={`Down, step ${i + 1}`} disabled={i === rows.length - 1} onClick={() => move(i, 1)}>↓</button> <button className="btn sm" aria-label={`Remove, step ${i + 1}`} onClick={() => setRows((old) => old.filter((_, n) => n !== i))}>×</button></td>}</tr>)}</tbody></table></div>
        {may && <button className="btn" onClick={() => setRows((old) => [...old, { name: "", by: "PREPARER", what: "STATEMENT", days: 7, fact: "" }])}>Add a step</button>}
      </>}
    </SidePanel>
  );
}
