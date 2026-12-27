// Beside and after the lines of an import: the document as it came, the report of what did not go in, and the log of changes.
import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { dmyTime, errorText, figure, inr } from "../format";
import { gst } from "../gstApi";
import type { GstImport, LogLine } from "../gstApi";
import { LONG, nearRows, useNear } from "./useNear";

/** The records as they came. Nothing here can be changed; those the chosen line is made of are marked. */
export function Records({ imp, marked, onPick }: { imp: GstImport; marked: number[]; onPick: ((text: string) => void) | null }) {
  const [section, setSection] = useState(imp.sections[0].name);
  const q = useQuery({ queryKey: ["gst-records", imp.id, section, imp.parts.filter((p) => p.here).length], queryFn: () => gst.records(imp.id, section), staleTime: 300_000 });
  const rows = q.data?.rows ?? [], table = useRef<HTMLTableElement>(null), wrap = useRef<HTMLDivElement>(null);
  const near = useNear(table, rows.length, 25), long = rows.length > LONG;
  const on = new Set(marked), parts = new Set(rows.map((r) => r.part)).size > 1;
  const first = rows.findIndex((r) => on.has(r.number));
  useEffect(() => { // the first of them comes into view
    const w = wrap.current, tr = table.current?.querySelector<HTMLElement>("tr.text-row");
    if (first < 0 || !w || !tr) return;
    const top = first * tr.offsetHeight;
    if (top < w.scrollTop || top > w.scrollTop + w.clientHeight - 80) w.scrollTop = Math.max(0, top - 60);
  }, [first, marked.join()]);
  return (
    <section className="records" aria-label="The document as it came">
      <h3 className="grid-title">The document as it came <span className="muted small">not changed by anything done here</span></h3>
      {imp.sections.length > 1 && <div className="tabs">{imp.sections.map((s) => <button key={s.name} className={`tab${s.name === section ? " on" : ""}`} onMouseDown={(e) => { if (onPick) e.preventDefault(); /* the formula stays open */ }} onClick={() => setSection(s.name)}>{s.label}</button>)}</div>}
      {q.error && <div className="alert err">{errorText(q.error)}</div>}
      <div className="grid-scroll record-scroll" ref={wrap}>
        <table className="record-table" ref={table}>
          <thead><tr><th>No.</th>{parts && <th>File</th>}{q.data?.headings.map((h, i) => <th key={i}>{h}</th>)}</tr></thead>
          <tbody>{nearRows(rows.length, (i) => !long || (i >= near.from && i < near.to)).map((n) => {
            if ("skip" in n) return <tr key={`s${n.at}`} className="skipped" aria-hidden style={{ height: n.skip * near.height }}><td /></tr>;
            const r = rows[n.row];
            return <tr key={r.number} data-record={r.number} className={`text-row${on.has(r.number) ? " on" : ""}${onPick ? " pickable" : ""}`} onMouseDown={(e) => { if (onPick) { e.preventDefault(); onPick(`R${r.number}`); } }}><td className="address">R{r.number}</td>{parts && <td>{r.part}</td>}{r.cells.map((c, i) => <td key={i} className={/^-?[\d,]+(\.\d+)?$/.test(c) ? "num" : ""} title={c.length > 30 ? c : undefined}>{c}</td>)}</tr>;
          })}{!rows.length && !q.error && <tr><td className="muted">{q.data ? "Nothing in this part." : "Loading…"}</td></tr>}</tbody>
        </table>
      </div>
    </section>
  );
}

/** What GSTR-2B and the purchases are taken in for. */
const FOR_RECON = ["GSTR2B", "BOOKS"];

/** Where an import leads: back to the return, or to the page that works with what came in. */
export function leadsTo(imp: { form: string; registration: number; on: string; type?: string }): { to: string; name: string; go: string } {
  if (FOR_RECON.includes(imp.form)) return { to: `/gst/${imp.registration}/reconcile?on=${imp.on}`, name: "Back to the reconciliation", go: "Go on to the reconciliation" };
  if (imp.form === "IMS") return { to: `/gst/${imp.registration}/ims?on=${imp.on}`, name: "Back to the documents", go: "Go on to the documents" };
  return { to: `/gst/${imp.registration}?${new URLSearchParams({ on: imp.on, ...(imp.type === "YEAR" ? { type: "YEAR" } : {}) })}`, name: "Back to the return", go: "Open the return" };
}

/** What went in, and what did not: why, and what the preparer does about it. */
export function Report({ imp, back }: { imp: GstImport; back: string }) {
  const [only, setOnly] = useState("");
  const count = (r: string) => imp.exceptions.filter((x) => x.reason === r).length;
  const shown = imp.exceptions.filter((x) => !only || x.reason === only), tables = imp.outcome.tables ?? [];
  return (
    <div className="stack" style={{ gap: 16 }}>
      <section className="stack">
        <div className="row"><h2 className="grow">What went in</h2><Link className="btn primary" to={back}>{leadsTo(imp).go}</Link></div>
        {imp.outcome.reconciled?.map((x) => <div key={x} className="alert info">{x}</div>)}
        {tables.length ? <table className="list"><thead><tr><th>Table</th><th className="num">New</th><th className="num">The same already</th><th className="num">Replaced</th><th className="num">Left as they were</th></tr></thead>
          <tbody>{tables.map((t) => <tr key={t.dest}><td>{t.label}</td><td className="num">{t.new || ""}</td><td className="num">{t.same || ""}</td><td className="num">{t.replaced || ""}</td><td className="num">{t.kept || ""}</td></tr>)}</tbody></table> : <div className="muted">Nothing went in.</div>}
        {(imp.outcome.replaced_rows?.length ?? 0) > 0 && <details><summary className="small">What was replaced ({imp.outcome.replaced_rows!.length})</summary><ul className="plain-list">{imp.outcome.replaced_rows!.map((r) => <li key={`${r.dest}${r.name}`}><b>{r.name}</b> {r.changes.map((c) => `${c.label}: ${figure(c.old, "nothing")} to ${figure(c.new, "nothing")}`).join("; ")}</li>)}</ul></details>}
        {(imp.outcome.removed_rows?.length ?? 0) > 0 && <details><summary className="small">What was deleted ({imp.outcome.removed_rows!.length})</summary><ul className="plain-list">{imp.outcome.removed_rows!.map((r) => <li key={`${r.table}${r.name}`}>{r.name} <span className="muted small">{r.table}</span></li>)}</ul></details>}
      </section>
      <section className="stack">
        <h2>What did not go in, and what to do <span className="muted">{imp.exceptions.length || ""}</span></h2>
        {imp.exceptions.length === 0 ? <div className="alert info">{imp.typed ? "All of it is in the books." : "Everything in the file has its place."}</div> : <>
          {imp.kind !== "GSTR4A_EXCEL" && <div className="muted">Enter these in the return, or import the file again and correct them before they go in. What is in the return already does not come twice.</div>}
          <div className="row" style={{ flexWrap: "wrap" }}>{Object.entries(imp.reasons).filter(([r]) => count(r)).map(([r, label]) => <button key={r} className={`btn sm${only === r ? " primary" : ""}`} aria-pressed={only === r} title={r} onClick={() => setOnly(only === r ? "" : r)}>{label}: {count(r)}</button>)}</div>
          <table className="list exceptions"><thead><tr><th>What</th><th className="num">Figure</th><th>Why</th><th>What to do</th></tr></thead>
            <tbody>{shown.map((x, i) => <tr key={i}><td><b>{x.field}</b>{(x.rows?.length ?? 0) > 0 && <div className="muted small">{x.rows!.slice(0, 6).map((n) => `R${n}`).join(", ")}{x.rows!.length > 6 && ` and ${x.rows!.length - 6} more`}</div>}</td><td className="num">{/^-?\d/.test(x.figure) ? inr(x.figure) : x.figure}</td>
              <td>{x.why || imp.reasons[x.reason]}<div className="muted small">{x.reason}</div></td><td>{x.todo}</td></tr>)}</tbody></table>
        </>}
      </section>
    </div>
  );
}

/** Every change between reading the file and the commit. */
export const ImportLog = ({ id, typed, onClose }: { id: number; typed?: boolean; onClose: () => void }) => <ChangeLog about={typed ? "every cell that was typed" : "from reading the file until it went into the return"} name={["gst-import-log", id]} load={() => gst.importLog(id)} onClose={onClose} />;

export function ChangeLog({ about, name, load, onClose }: { about: string; name: (string | number)[]; load: () => Promise<LogLine[]>; onClose: () => void }) {
  const q = useQuery({ queryKey: name, queryFn: load, gcTime: 0, staleTime: 0 });
  const shown = (v: string) => v || <span className="muted">blank</span>;
  return (
    <div className="overlay" onMouseDown={onClose}>
      <div className="drawer wide-drawer" role="dialog" aria-label="What was changed" onMouseDown={(e) => e.stopPropagation()} onKeyDown={(e) => { if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); onClose(); } }}>
        <div className="drawer-head"><h2 className="grow">What was changed <span className="muted small">{about}</span></h2><button className="btn ghost" autoFocus aria-label="Close" onClick={onClose}>✕</button></div>
        <div className="drawer-body">
          {q.error && <div className="alert err">{errorText(q.error)}</div>}
          {q.data && !q.data.length && <div className="muted">Nothing yet.</div>}
          {q.data && q.data.length > 0 && <table className="list changes"><thead><tr><th>When</th><th>Who</th><th>Line</th><th>Column</th><th>Before</th><th>After</th></tr></thead>
            <tbody>{q.data.slice(0, 2000).map((x, i) => x.note ? <tr key={i}><td className="nowrap">{dmyTime(x.at)}</td><td>{x.user}</td><td colSpan={4}>{x.note}</td></tr>
              : <tr key={i}><td className="nowrap">{dmyTime(x.at)}</td><td>{x.user}</td><td>{x.what || x.line}<div className="muted small">{x.what ? x.line : ""}</div></td><td>{x.column}</td><td>{shown(x.old)}</td><td>{shown(x.new)}</td></tr>)}</tbody></table>}
          {q.data && q.data.length > 2000 && <div className="muted small">The first 2,000 of {inr(String(q.data.length))} are shown. All are kept.</div>}
        </div>
      </div>
    </div>
  );
}
