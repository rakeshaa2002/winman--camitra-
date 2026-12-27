// The returns and statements of a year in one list: what is here, and what the portal still has to be asked for. They are
// asked for one after the other; it stops where somebody has to sign in, or where the portal refuses.
import { useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { dmy, dmyTime, errorText } from "../format";
import { gst, plainWhy } from "../gstApi";
import type { SignIn, YearLine } from "../gstApi";
import { SidePanel } from "./GstForms";
import { SignInDialog } from "./GstImportDialog";

const lineOf = (r: YearLine) => `${r.form}${r.on}`;

export default function GstYearData({ reg, on, onGoTo, onClose }: { reg: number; on: string; /** to that period on the return screen */ onGoTo: (on: string, type: string) => void; onClose: () => void }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["gst-year-data", reg, on], queryFn: () => gst.yearData(reg, on), staleTime: 0, gcTime: 0 });
  const [asking, setAsking] = useState("");
  const [error, setError] = useState("");
  const [signIn, setSignIn] = useState<{ ask: SignIn; rest: YearLine[] } | null>(null);
  const stop = useRef(false);
  const d = q.data, wanted = d?.rows.filter((r) => r.can && !r.here && !r.import) ?? [];
  const fetch = async (rows: YearLine[]) => {
    stop.current = false; setError("");
    for (let i = 0; i < rows.length && !stop.current; i++) {
      const r = rows[i];
      setAsking(lineOf(r));
      try {
        const got = await gst.askYear(reg, r.form, r.on);
        if (got.waiting) { setSignIn({ ask: got.waiting, rest: rows.slice(i + 1) }); break; } // this one goes on by itself after signing in
      } catch (e) { setError(`${r.name} ${r.period}: ${errorText(e)}`); break; }
    }
    setAsking(""); await q.refetch(); qc.invalidateQueries({ queryKey: ["gst-screen"] });
  };
  const close = () => { stop.current = true; onClose(); };
  return (
    <>
      <SidePanel title="GSTR-1 & 3B annual data" note={d ? `FY ${d.fy}` : ""} onClose={close} foot={<><span className="grow muted small">{asking && "Asking the portal, one after the other…"}</span>{asking && <button className="btn" onClick={() => { stop.current = true; }}>Stop</button>}<button className="btn" onClick={close}>Close</button></>}>
        {q.error && <div className="alert err">{errorText(q.error)}</div>}
        {!d && !q.error && <div className="muted">Loading…</div>}
        {d && <>
          <div className="row"><span className="grow">{d.missing ? <><b>{d.missing}</b> of {d.rows.length} are not here yet.</> : "Everything of the year is here."}{d.unfiled > 0 && ` ${d.unfiled} return${d.unfiled === 1 ? " is" : "s are"} not recorded as filed.`}</span>
            {wanted.length > 0 && <button className="btn primary" disabled={!!asking} onClick={() => fetch(wanted)}>Fetch all {wanted.length} from the portal</button>}</div>
          {d.not_connected && <div className="alert info" data-not-connected>The portal is not connected yet. Download each file there and import it: open the period and choose Import.</div>}
          {error && <div className="alert err" role="alert">{error}</div>}
          {d.groups.map((g) => { const rows = d.rows.filter((r) => g.forms.includes(r.form)); return rows.length > 0 && (
            <section key={g.key} data-year={g.key}><h3 className="grid-title">{g.label}</h3>
              <table className="list"><thead><tr><th>Period</th><th>Here</th><th>Filed</th><th>From the portal on</th><th /></tr></thead>
                <tbody>{rows.map((r) => <tr key={lineOf(r)} data-year-line={lineOf(r)} data-here={r.here}>
                  <td className="nowrap"><button className="go-line link" onClick={() => onGoTo(r.on, r.type)}>{r.period}</button>{r.form === "IFF" && <span className="muted small"> IFF</span>}</td>
                  <td>{r.here ? <span className="badge ok">Yes</span> : r.over ? <span className="badge warn">No</span> : <span className="muted small">not over yet</span>}</td>
                  <td>{r.filed_on ? <>{dmy(r.filed_on)}{r.arn && <div className="muted small">{r.arn}</div>}</> : ["GSTR2B", "GSTR2A"].includes(r.form) ? "" : <span className="muted">Not recorded</span>}</td>
                  <td className="nowrap">{r.read_at ? dmyTime(r.read_at) : ""}</td>
                  <td className="nowrap">{asking === lineOf(r) ? "Asking…" : r.import ? <Link className="btn sm" to={`/gst/imports/${r.import}`}>{r.import_status}</Link>
                    : r.over && <span title={plainWhy(r.why) || undefined}><button className="btn sm" disabled={!r.can || !!asking} onClick={() => fetch([r])}>{r.here ? "Fetch again" : "Fetch"}</button></span>}</td></tr>)}</tbody></table></section>); })}
        </>}
      </SidePanel>
      {signIn && <SignInDialog ask={signIn.ask} onLater={() => { setSignIn(null); q.refetch(); }} onDone={() => { const { rest } = signIn; setSignIn(null); fetch(rest); }} />}
    </>
  );
}
