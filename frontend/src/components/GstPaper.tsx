// A return, a summary or a list, to read, print and keep. The server makes it; the PDF is what the browser prints.
import { useState } from "react";
import { createPortal } from "react-dom";
import { useQuery } from "@tanstack/react-query";
import { dmy, dmyTime, errorText, inr } from "../format";
import { gst } from "../gstApi";
import type { CellKind, GstPaper as Paper, PaperTable } from "../gstApi";
import { SidePanel } from "./GstForms";

const RIGHT: CellKind[] = ["amount", "number", "count"];
const said = (v: string | number | null, kind: CellKind) => (v === null || v === "" ? "" : kind === "amount" ? inr(String(v), { paise: true }) : kind === "date" && /^\d{4}-/.test(String(v)) ? dmy(String(v)) : String(v));

export function Table({ t }: { t: PaperTable }) {
  return (
    <table className="list paper-table"><thead><tr>{t.columns.map((c) => <th key={c.label} className={RIGHT.includes(c.kind) ? "num" : ""}>{c.label}</th>)}</tr></thead>
      <tbody>{t.rows.map((r, i) => <tr key={i} className={r.kind}>{r.cells.map((v, n) => <td key={n} className={RIGHT.includes(t.columns[n].kind) ? "num" : t.columns[n].kind === "date" ? "day" : ""}>{said(v, t.columns[n].kind)}</td>)}</tr>)}
        {!t.rows.length && <tr><td colSpan={t.columns.length} className="muted">None.</td></tr>}</tbody></table>
  );
}

/** The browser offers the page's title as the name of the PDF. */
function print(p: Paper, who: string) {
  const title = document.title;
  document.title = `${who} - ${p.title}`;
  window.addEventListener("afterprint", () => { document.title = title; }, { once: true });
  window.print();
}

export default function GstPaper({ reg, kind, on, type, onClose }: { reg: number; kind: string; on: string; type: string; onClose: () => void }) {
  const q = useQuery({ queryKey: ["gst-paper", reg, kind, on, type], queryFn: () => gst.paper(reg, kind, on, type), staleTime: 0, gcTime: 0 });
  return <PaperPanel q={q} who={q.data?.registration.gstin ?? ""} onFile={(as) => gst.paperFile(reg, kind, on, type, as)} onClose={onClose} />;
}

/** Any list the server makes for paper. who: what the PDF is called after. extra: more buttons. */
export function PaperPanel({ q, who, extra, onFile, onClose }: { q: { data?: Paper; error: unknown }; who: string; extra?: React.ReactNode; onFile: (as: "xlsx" | "docx") => Promise<unknown>; onClose: () => void }) {
  const [error, setError] = useState("");
  const d = q.data, cut = d?.tables.some((t) => t.more > 0);
  const save = (as: "xlsx" | "docx") => { setError(""); onFile(as).catch((e) => setError(errorText(e))); };
  return (
    <SidePanel title={d?.title ?? "Loading…"} wide onClose={onClose} foot={<><span className="grow" /><button className="btn" onClick={onClose}>Close</button></>}>
      {!!q.error && <div className="alert err">{errorText(q.error)}</div>}
      {d && <>
        <div className="row paper-head"><div className="grow">{d.sub.map((s) => <div key={s} className="muted small">{s}</div>)}</div>{d.flag && <span className="badge warn">{d.flag}</span>}
          <button className="btn primary" disabled={cut} title={cut ? "There are too many lines for the screen. Take Excel or Word: every line is in them." : "Choose 'Save as PDF' as the printer for a PDF"} onClick={() => print(d, who)}>Print / PDF</button>
          <button className="btn" onClick={() => save("xlsx")}>Excel</button><button className="btn" onClick={() => save("docx")}>Word</button>{extra}</div>
        {error && <div className="alert err" role="alert">{error}</div>}
        {d.tables.map((t) => <section key={t.title} data-table={t.title}><h3 className="grid-title">{t.title}</h3><div className="grid-scroll"><Table t={t} /></div>
          {t.more > 0 && <div className="muted small">{t.more} more lines are in the Excel and Word files.</div>}{t.note && <div className="muted small">{t.note}</div>}</section>)}
        {!d.tables.length && <div className="muted">There is nothing in it.</div>}
        {d.notes.map((n) => <div key={n} className="muted small">{n}</div>)}
        {createPortal(<div className="print-sheet gst-paper">{d.mark && <div className="print-mark" aria-hidden="true">{d.mark}</div>}<h1>{d.title}</h1>{d.sub.map((s) => <p key={s}>{s}</p>)}{d.tables.map((t) => <section key={t.title}><h2>{t.title}</h2><Table t={t} />{t.note && <p>{t.note}</p>}</section>)}
          {[...d.notes, d.flag].filter(Boolean).map((n) => <p key={n}>{n}</p>)}<p>Made on {dmyTime(d.made_at)}</p></div>, document.body)}
      </>}
    </SidePanel>
  );
}
