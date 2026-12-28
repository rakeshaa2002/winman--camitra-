// The worksheet: every value in the order in which the portal asks for it, each with a Copy button. A person fills the form there.
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { errorText } from "../format";
import { tds } from "../tdsApi";
import { byPan } from "../tdsByPanApi";
import type { PanForm, SheetLine } from "../tdsByPanApi";
import { Copy } from "./TdsBits";

export default function PanSheet({ d }: { d: PanForm }) {
  const q = useQuery({ queryKey: ["tds-pan-form", d.id, "sheet"], queryFn: () => byPan.worksheet(d.id), staleTime: 0 });
  const [full, setFull] = useState(false), [error, setError] = useState("");
  const s = q.data, wrong = d.problems.filter((p) => p.level === "error").length;
  if (q.error) return <div className="alert err">{errorText(q.error)}</div>;
  if (!s) return <div className="muted">Loading…</div>;
  const file = (as: string) => { setError(""); byPan.sheetFile(d.id, as, full).catch((x) => setError(errorText(x))); };
  const line = (x: SheetLine, i: number) => <tr key={i} data-line={x.label}><td>{x.label}</td><td><b>{x.value}</b></td><td className="acts">{x.secret ? d.can.PAN && <Copy what={x.label} value={async () => (await tds.reveal(x.secret!.what, x.secret!.id)).number} /> : x.copy && <Copy what={x.label} value={x.copy} />}</td></tr>;
  return (
    <div className="stack pan-sheet">
      {wrong > 0 && !d.locked && <div className="alert warn">{wrong} {wrong === 1 ? "thing is" : "things are"} still to be put right. See the list under Details.</div>}
      <section className="card stack"><div className="row wrap"><h2 className="grow">On the portal</h2>
        {d.can.PAN && <label className="row small nowrap"><input type="checkbox" checked={full} onChange={(e) => setFull(e.target.checked)} />With full PANs</label>}
        <button className="btn sm" onClick={() => file("pdf")}>PDF</button><button className="btn sm" onClick={() => file("xlsx")}>Excel</button><button className="btn sm" onClick={() => file("docx")}>Word</button>
        {s.portal?.url && <a className="btn primary" href={s.portal.url} target="_blank" rel="noreferrer">Open portal</a>}</div>
        {error && <div className="alert err" role="alert">{error}</div>}
        <ol className="tight">{s.steps.map((x) => <li key={x}>{x}</li>)}</ol>
        <p className="muted small" style={{ margin: 0 }}>You sign in, submit and pay there yourself. CA Mitra does not log in and sends nothing.</p></section>
      <div className="pan-sections">{s.sections.map((x, i) => <section key={i} className="card stack" data-section={x.title}><h3>{x.title}</h3><table className="list tight"><tbody>{x.lines.map(line)}</tbody></table>{x.note && <p className="muted small" style={{ margin: 0 }}>{x.note}</p>}</section>)}</div>
    </div>
  );
}
