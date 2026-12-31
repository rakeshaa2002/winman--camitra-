// Reports and small windows that are a table: the server makes them, the same for the screen and for Excel.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { errorText } from "../format";
import { tds } from "../tdsApi";
import { work, type ReportLine } from "../tdsWorkApi";
import { Btn, Frame, Lines, Wrong, useTry, type WinProps } from "./TdsWorkFrame";

const KEPT = ["interest", "short", "cd3"]; // their Excel file joins the saved reports

export function ReportWindow({ kind, more = {}, foot, top, onRow, place, page, onClose, onSay }: WinProps & { kind: string; more?: Record<string, string | number | null | undefined>; foot?: ReactNode; top?: ReactNode; onRow?: (row: ReportLine) => void }) {
  const q = useQuery({ queryKey: ["tds-report", place.file, place.form, place.quarter, kind, more], queryFn: () => work.report(place, kind, more), staleTime: 0, gcTime: 0, retry: false });
  const [tab, setTab] = useState(0), { busy, error, run } = useTry();
  const d = q.data, t = d?.tabs[tab] ?? d?.tabs[0];
  const excel = () => run(async () => {
    if (KEPT.includes(kind) && page.can.PREPARE) { const kept = await work.keep(place, kind, more); await tds.file(kept.id); } else await work.excel(place, kind, more);
  });
  return (
    <Frame title={d?.title ?? "Working it out…"} name={kind} width={d?.width || 1180} onClose={onClose} foot={<>{d?.excel && <Btn disabled={busy} onClick={excel}>Excel</Btn>}{foot}{d?.links.map((l) => page.file.demo ? <Btn key={l.url} disabled title="Demo data is never taken to a government site">Open {l.label}</Btn> : <a key={l.url} className="tw-btn" href={l.url} target="_blank" rel="noopener noreferrer">Open {l.label}</a>)}<Btn main onClick={onClose}>Close</Btn></>}>
      <div className="tw-rep">
        <Wrong text={error || (q.error ? errorText(q.error) : "")} />
        {top}
        {d && t && <>
          {d.meta.length > 0 && <><h2>{d.title}</h2><div className="tw-meta">{d.meta.map(([a, b]) => <span key={a}>{a}: <b>{b || "not entered"}</b></span>)}</div></>}
          {d.tabs.length > 1 && <div className="tw-tabbar" role="tablist">{d.tabs.map((x, i) => <button key={x.name} type="button" role="tab" aria-selected={x === t} className={x === t ? "tw-on" : ""} onClick={() => setTab(i)}>{x.name}</button>)}</div>}
          {t.note && <p>{t.note}</p>}
          <div className="tw-scroll"><Lines tab={t} onRow={onRow} onCopied={(v) => onSay(`${v} is copied.`)} /></div>
          {d.notes.map((n) => <p key={n} className="tw-small">{n}</p>)}
        </>}
      </div>
    </Frame>
  );
}

/** Bank Branch Codes: the name beside a code is typed here. */
export function BankWindow(p: WinProps) {
  const qc = useQueryClient(), q = useQuery({ queryKey: ["tds-report", p.place.file, p.place.form, p.place.quarter, "bank", {}], queryFn: () => work.report(p.place, "bank"), staleTime: 0, gcTime: 0 });
  const [typed, setTyped] = useState<Record<number, [string, string]>>({}), { busy, error, run } = useTry();
  const known = q.data?.tabs[0].rows.filter((r) => r.cells[0]).map((r) => [r.cells[0], r.cells[1] ?? ""] as [string, string]) ?? [], can = p.page.can.PREPARE;
  const extra = Math.max(1, ...Object.keys(typed).map((i) => Number(i) - known.length + 2)), rows = [...known, ...Array.from({ length: extra }, () => ["", ""] as [string, string])].map((r, i) => typed[i] ?? r);
  const set = (i: number, j: 0 | 1, v: string) => setTyped((t) => { const r: [string, string] = [...(t[i] ?? rows[i])]; r[j] = v; return { ...t, [i]: r }; });
  const save = () => run(async () => { await work.banks(Object.values(typed).map(([bsr, name]) => ({ bsr, name }))); await qc.invalidateQueries({ queryKey: ["tds-work"] }); p.onSay("The bank codes are saved."); p.onClose(); });
  return (
    <Frame title="Bank Branch Codes" name="bank" width={540} onClose={p.onClose} foot={<>{can && <Btn main disabled={busy || !Object.keys(typed).length} onClick={save}>Save</Btn>}<Btn onClick={p.onClose}>Close</Btn></>}>
      <Wrong text={error || (q.error ? errorText(q.error) : "")} />
      <div className="tw-scroll" style={{ maxHeight: 360 }}><table className="tw-tb tw-sw"><thead><tr><th style={{ width: 150 }}>Bank Branch Code</th><th>Bank and branch</th></tr></thead>
        <tbody>{rows.map(([a, b], i) => <tr key={i}><td>{i < known.length ? a : <input className="tw-l" aria-label={`Code ${i + 1}`} disabled={!can} inputMode="numeric" maxLength={7} value={a} onChange={(e) => set(i, 0, e.target.value)} />}</td>
          <td><input className="tw-l" aria-label={`Bank and branch ${i + 1}`} disabled={!can} value={b} onChange={(e) => set(i, 1, e.target.value)} /></td></tr>)}</tbody></table></div>
      {q.data?.tabs[0] && <p className="tw-small" style={{ marginTop: 8 }}>{q.data.notes[0]}</p>}
    </Frame>
  );
}

/** Everything of TDS that is a plain report, with the buttons each one has besides. */
export default function Reports(p: WinProps) {
  const nav = useNavigate(), { win, page, onOpen, onClose } = p, k = win.kind, last = win.trail?.[win.trail.length - 1] ?? "";
  const file = (r: ReportLine) => { if (r.file) tds.file(r.file).catch((x) => p.onSay(errorText(x))); };
  switch (k) {
    case "short": case "interest": return <ReportWindow {...p} kind={k} foot={<Btn onClick={() => onOpen({ kind: "check", text: k === "short" ? "deductions" : "interest" })}>Correct</Btn>} />;
    case "bank": return <BankWindow {...p} />;
    case "util": return <ReportWindow {...p} kind="util" more={{ column: win.column ?? page.challan }} />;
    case "validation": case "hint": return <ReportWindow {...p} kind={k} more={{ column: win.column }} />;
    case "previous": return <ReportWindow {...p} kind="previous" more={{ of: /year/i.test(last) ? "year" : "quarter" }} />;
    case "savedReturns": return <ReportWindow {...p} kind="saved" more={{ of: "returns" }} onRow={file} />;
    case "savedReports": return <ReportWindow {...p} kind="saved" more={{ of: "reports" }} onRow={file} />;
    case "paperChallan": return <ReportWindow {...p} kind="paperchallan" foot={<Btn onClick={() => window.print()}>Print</Btn>} />;
    case "echallan": return <ReportWindow {...p} kind="echallan" foot={<Btn onClick={() => onOpen({ kind: "dlChallan" })}>Download Challans</Btn>} />;
    case "status": return <ReportWindow {...p} kind="status" onRow={(r) => onOpen({ kind: "filing", ret: r.id })} foot={page.file.demo ? undefined : <Btn onClick={() => { onClose(); nav("/tds/status"); }}>Bring in the list of TRACES</Btn>} />;
    case "rates": return <ReportWindow {...p} kind="rates" foot={page.can.RATES ? <Btn onClick={() => { onClose(); nav(`/tds/rates?fy=${page.file.fy}`); }}>Change a rate</Btn> : undefined} />;
    case "cd3": return /manual/i.test(last) && win.text !== "report" ? null : <ReportWindow {...p} kind="cd3" foot={<Btn onClick={() => { if (!page.file.client) return p.onSay("Save the file first: the tax audit belongs to a client."); onClose(); nav(`/tds/audit/${page.file.client}/${page.file.fy}`); }}>Send to 3CD</Btn>} />;
    default: return <ReportWindow {...p} kind={k} />;
  }
}
