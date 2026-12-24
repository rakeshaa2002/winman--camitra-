// What was changed here after it was sent: exactly what has to be uploaded again, with the figure the portal has and the one
// that is here now. And what the portal did to the return by itself.
import { useQuery } from "@tanstack/react-query";
import { dmy, dmyTime, errorText, figure } from "../format";
import { gst } from "../gstApi";

/** The name of a row with its date the way it is written everywhere else. */
const named = (name: string) => name.replace(/\b\d{4}-\d\d-\d\d\b/g, (d) => dmy(d));

export default function GstDrift({ ret, onOpen, onClose }: { ret: number; onOpen: (schedule: string) => void; onClose: () => void }) {
  const q = useQuery({ queryKey: ["gst-changed", ret], queryFn: () => gst.changed(ret), gcTime: 0, staleTime: 0 });
  const d = q.data;
  return (
    <div className="overlay" onMouseDown={onClose}>
      <div className="drawer wide-drawer" role="dialog" aria-label="Changed after it was sent" onMouseDown={(e) => e.stopPropagation()} onKeyDown={(e) => { if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); onClose(); } }}>
        <div className="drawer-head"><h2 className="grow">Changed after it was sent {d && <span className="muted small">{d.form_label}, {d.period}</span>}</h2><button className="btn ghost" autoFocus aria-label="Close" onClick={onClose}>✕</button></div>
        <div className="drawer-body stack" style={{ gap: 14 }}>
          {q.error && <div className="alert err">{errorText(q.error)}</div>}
          {d?.read_note && <div className="alert info">{d.read_note}{d.read_at && <span className="small"> ({dmyTime(d.read_at)})</span>}</div>}
          {d && d.lost_irn.length > 0 && <div className="alert warn"><b>Without their IRN now:</b> {d.lost_irn.map((x) => x.name.split(" / ")[0]).join(", ")}. The portal took it off because the invoice was changed after the e-invoice was made. An e-invoice is corrected by a credit or debit note.</div>}
          {d && (d.rows.length ? (
            <table className="list drift">
              <thead><tr><th>Row</th><th>What</th><th className="num">On the portal</th><th className="num">Here now</th><th>To do</th></tr></thead>
              <tbody>{d.rows.map((r) => {
                const n = Math.max(1, r.changes.length);
                return Array.from({ length: n }, (_, i) => (
                  <tr key={`${r.table}${r.id}${i}`} className={i ? "" : "first"}>
                    {i === 0 && <td rowSpan={n}>{r.schedule ? <button className="go-line" title="Open its schedule" onClick={() => onOpen(r.schedule)}><b>{named(r.name)}</b></button> : <b>{named(r.name)}</b>}<div className="muted small">{[r.party, r.label].filter(Boolean).join(" · ")}{r.irn && ` · IRN ${r.irn.slice(0, 8)}…`}</div>{r.error && <div className="late small">{r.error}</div>}</td>}
                    {r.changes[i] ? <><td>{r.changes[i].label}</td><td className="num">{figure(r.changes[i].old)}</td><td className="num"><b>{figure(r.changes[i].new)}</b></td></> : <td colSpan={3} className="muted">{r.note}</td>}
                    {i === 0 && <td rowSpan={n}><span className={`badge ${r.state === "DELETE_REQUESTED" ? "err" : "warn"}`}>{r.action}</span></td>}
                  </tr>
                ));
              })}</tbody>
            </table>
          ) : <div className="muted">Nothing was changed here since it was sent.</div>)}
          {d && d.refused.length > 0 && <section className="stack"><h3>Not taken by the portal</h3><table className="list"><tbody>{d.refused.map((r) => <tr key={`${r.table}${r.id}`}><td><b>{named(r.name)}</b></td><td>{r.error}</td></tr>)}</tbody></table></section>}
        </div>
      </div>
    </div>
  );
}
