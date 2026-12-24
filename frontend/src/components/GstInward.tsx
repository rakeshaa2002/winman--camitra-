// Purchases of a period as they were taken in: from the books, from GSTR-2A or from GSTR-2B.
import { Fragment } from "react";
import { useQuery } from "@tanstack/react-query";
import { dmy, errorText, inr } from "../format";
import { gst } from "../gstApi";

const HEADS = ["taxable_value", "igst", "cgst", "sgst", "cess"];

export default function GstInward({ reg, source, on, onClose }: { reg: number; source: string; on: string; onClose: () => void }) {
  const q = useQuery({ queryKey: ["gst-inward", reg, source, on], queryFn: () => gst.inward(reg, source, on), gcTime: 0, staleTime: 0 });
  const d = q.data, statement = source !== "BOOKS";
  return (
    <div className="overlay" onMouseDown={onClose}>
      <div className="drawer full-drawer" role="dialog" aria-label={d?.label ?? "Purchases"} onMouseDown={(e) => e.stopPropagation()} onKeyDown={(e) => { if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); onClose(); } }}>
        <div className="drawer-head"><h2 className="grow">{d?.label ?? "Purchases"} {d && <span className="muted small">{d.period}, {d.rows.length} document{d.rows.length === 1 ? "" : "s"}</span>}</h2><button className="btn ghost" autoFocus aria-label="Close" onClick={onClose}>✕</button></div>
        <div className="drawer-body stack">
          {q.error && <div className="alert err">{errorText(q.error)}</div>}
          {d && !d.rows.length && <div className="muted">Nothing was taken in for this period yet.</div>}
          {d && d.rows.length > 0 && <table className="list inward">
            <thead><tr><th>Supplier</th><th>Document</th><th>Date</th><th className="num">Value</th><th className="num">Rate</th><th className="num">Taxable value</th><th className="num">IGST</th><th className="num">Central Tax</th><th className="num">State Tax</th><th className="num">Cess</th><th>Reverse Charge</th>{statement && <th>Credit</th>}{statement && <th>Filed on</th>}</tr></thead>
            <tbody>{d.rows.map((r) => <Fragment key={r.id}>{r.lines.map((x, i) => (
              <tr key={i}>{i === 0 && <><td rowSpan={r.lines.length}><b>{r.supplier || r.gstin || "Import"}</b><div className="muted small">{r.gstin}</div></td><td rowSpan={r.lines.length}>{r.no}<div className="muted small">{r.kind}{r.amended && `, amends ${r.original_no}`}</div></td><td rowSpan={r.lines.length} className="nowrap">{dmy(r.date)}</td><td rowSpan={r.lines.length} className="num">{inr(r.value)}</td></>}
                <td className="num">{x.rate === null ? <span className="muted" title="The statement gives only the sum of all rates">all</span> : `${Number(x.rate)}%`}</td>{HEADS.map((h) => <td key={h} className="num">{Number(x[h]) ? inr(x[h]) : ""}</td>)}
                {i === 0 && <><td rowSpan={r.lines.length}>{r.reverse_charge ? "Yes" : ""}</td>{statement && <td rowSpan={r.lines.length} title={r.why || undefined}>{r.credit}{r.why && <div className="muted small">{r.why}</div>}</td>}{statement && <td rowSpan={r.lines.length} className="nowrap">{dmy(r.filed_on)}</td>}</>}</tr>
            ))}</Fragment>)}</tbody>
            <tfoot><tr><td colSpan={5}><b>Total</b></td>{HEADS.map((h) => <td key={h} className="num"><b>{inr(d.total[h])}</b></td>)}<td colSpan={statement ? 3 : 1} /></tr></tfoot>
          </table>}
          {d && <div className="muted small">{d.note}</div>}
        </div>
      </div>
    </div>
  );
}

/** Every import of a GSTIN, the finished ones too: their reports stay. */
export function ImportList({ reg, onGo, onClose }: { reg: number; onGo: (id: number) => void; onClose: () => void }) {
  const q = useQuery({ queryKey: ["gst-imports", reg], queryFn: () => gst.imports(reg), gcTime: 0, staleTime: 0 });
  return (
    <div className="overlay" onMouseDown={onClose}>
      <div className="drawer" role="dialog" aria-label="Imports" onMouseDown={(e) => e.stopPropagation()} onKeyDown={(e) => { if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); onClose(); } }}>
        <div className="drawer-head"><h2 className="grow">Imports of this GSTIN</h2><button className="btn ghost" autoFocus aria-label="Close" onClick={onClose}>✕</button></div>
        <div className="drawer-body">
          {q.error && <div className="alert err">{errorText(q.error)}</div>}
          {q.data && !q.data.length && <div className="muted">Nothing was imported yet.</div>}
          {q.data && q.data.length > 0 && <table className="list"><thead><tr><th>For</th><th>From</th><th>State</th><th className="num">Not taken in</th></tr></thead>
            <tbody>{q.data.map((i) => <tr key={i.id}><td><button className="go-line" onClick={() => onGo(i.id)}><b>{i.form_label}, {i.period}</b></button><div className="muted small">{dmy(i.created_at)} {i.by}</div></td><td>{i.kind_label}<div className="muted small">{i.name}</div></td><td>{i.status_label}</td><td className="num">{i.status === "posted" ? i.left || "" : ""}</td></tr>)}</tbody></table>}
        </div>
      </div>
    </div>
  );
}
