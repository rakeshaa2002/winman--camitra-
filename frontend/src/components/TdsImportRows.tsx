// The rows of one table of a file, and what each would do. A cell can be corrected here: it is written down, and the file itself stays as it came.
import { Fragment, useEffect, useRef, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { dmy, errorText, inr } from "../format";
import { intake } from "../tdsImportApi";
import type { Action, Detail, FileColumn, FileRow, RowChange, TableKey, TdsImport } from "../tdsImportApi";
import { DOES, TONE } from "./TdsImportBits";

const NUMBERS = new Set(["amount", "money", "rate"]);
const plain = (v: string) => /^-?\d+(\.\d+)?$/.test(v);
const shown = (kind: string, v: string) => (kind === "date" && /^\d{4}-\d\d-\d\d$/.test(v) ? dmy(v) : (kind === "amount" || kind === "money") && plain(v) ? inr(v, { paise: /[1-9]/.test(v.split(".")[1] ?? "") }) || "0" : v);
const FILTERS: [string, string][] = [["", "All"], ["error", "Wrong"], ["notes", "With a remark"], ["add", "New"], ["change", "Changed"], ["same", "Same"], ["skip", "Left out"]];

type Send = (changes: RowChange[]) => Promise<boolean>;

export default function TdsImportRows({ imp, table, busy, may, onChange }: { imp: TdsImport; table: TdsImport["tables"][number]; busy: boolean; may: boolean; onChange: Send }) {
  const counts = imp.outcome.counts?.[table.kind] ?? {};
  const [show, setShow] = useState(counts.error ? "error" : "");
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const q = useQuery({ queryKey: ["tds-import-rows", imp.id, table.kind, show, page, imp.job?.id ?? 0, imp.job?.state ?? "", imp.status], queryFn: () => intake.rows(imp.id, table.kind, show, page), staleTime: 0, placeholderData: keepPreviousData });
  const pick = (k: string) => { setShow(k); setPage(1); };
  const all = Object.values(counts).reduce((a, b) => a + (b ?? 0), 0);
  const rows = q.data?.rows ?? [], columns = table.columns, salary = table.kind === "S", deductions = table.kind === "D";
  const edit = may && imp.status === "parsed" && table.kind !== "H";
  /** A row like one that is here, and nothing says that it is the same: the user can say that it is a second one. */
  const twin = (r: FileRow) => edit && !salary && !r.cells.no && !r.skip && (r.again || r.action === "same");
  if (table.kind === "H") return <Deductor row={rows[0]} columns={columns} />;
  return (
    <div className="stack import-rows" data-table={table.kind}>
      <div className="row wrap filter-chips" role="group" aria-label="Show">{FILTERS.filter(([k]) => k === "" || k === show || k === "notes" || counts[k as Action]).map(([k, label]) => {
        const n = k === "" ? all : k === "notes" ? null : counts[k as Action] ?? 0;
        return <button key={k} className={`chip-btn${show === k ? " on" : ""}${k === "error" && n ? " bad" : ""}`} aria-pressed={show === k} onClick={() => pick(k)}>{label}{n !== null && <span className="count">{n.toLocaleString("en-IN")}</span>}</button>;
      })}<span className="grow" />{edit && rows.length > 0 && <span className="muted small">Click a cell to correct it.</span>}</div>
      {q.error && <div className="alert err">{errorText(q.error)}</div>}
      <div className="import-scroll"><table className="grid-table import-table" style={{ width: 200 + columns.reduce((n, c) => n + wide(c), 0) + (deductions ? 210 : salary ? 330 : 0) }}>
        <thead><tr><th style={{ width: 110 }}>Row in the file</th><th style={{ width: 86 }}>What it does</th>{columns.map((c) => <th key={c.key} className={NUMBERS.has(c.kind) ? "num" : ""} style={{ width: wide(c) }}>{c.label}</th>)}
          {deductions && <><th className="num" style={{ width: 80 }}>Rate used</th><th className="num" style={{ width: 110 }}>Tax used</th></>}{salary && <><th className="num" style={{ width: 120 }}>Total income</th><th className="num" style={{ width: 110 }}>Tax of the year</th></>}<th style={{ width: 104 }} /></tr></thead>
        <tbody>{rows.map((r) => {
          const said = [...new Set(Object.values(r.errors))], width = columns.length + 3 + (deductions || salary ? 2 : 0);
          return (
            <Fragment key={r.key}>
              <tr data-key={r.key} className={r.skip ? "dropped" : ""}><td className="muted"><span className="cell-text">{r.at.length > 1 ? `${table.title === String(r.at[0]) || String(r.at[0]).length > 12 ? "Row" : r.at[0]} ${r.at[1]}` : r.at[0] ?? ""}</span></td>
                <td><span className={`badge ${TONE[r.action] ?? ""}`} data-does={r.action}>{DOES[r.action] ?? ""}</span></td>
                {columns.map((c) => <Cell key={c.key} c={c} value={r.cells[c.key] ?? ""} was={r.action === "change" ? r.was[c.key] : undefined} wrong={r.errors[c.key]} can={edit && !r.skip && !busy} label={`${c.label}, ${r.label}`} onSave={(v) => onChange([{ key: r.key, cells: { [c.key]: v } }])} />)}
                {deductions && <><td className="num"><span className="cell-text">{r.worked.rate && !r.errors.tax ? `${Number(r.worked.rate)}%` : ""}</span></td><td className="num"><span className="cell-text" title={r.worked.why}>{r.worked.tax ? shown("amount", r.worked.tax) : ""}</span></td></>}
                {salary && <><td className="num"><span className="cell-text">{r.worked.total_income ? shown("amount", r.worked.total_income) : ""}</span></td><td className="num"><span className="cell-text">{r.worked.net_tax ? shown("amount", r.worked.net_tax) : ""}</span></td></>}
                <td className="act">{twin(r) ? <button className="btn sm" disabled={busy} title={r.again ? "It is the one that is here already" : "It only looks like one that is here: enter it as a second one"} onClick={() => onChange([{ key: r.key, again: !r.again }])}>{r.again ? "Same one" : "Enter too"}</button> : edit && <button className="btn sm" disabled={busy} onClick={() => onChange([{ key: r.key, skip: !r.skip }])}>{r.skip ? "Take in" : "Leave out"}</button>}</td></tr>
              {(said.length > 0 || r.notes.length > 0 || r.details.length > 0 || (r.worked.changes?.length ?? 0) > 0 || r.worked.new_payee) && !r.skip && <tr className="row-remarks"><td colSpan={width}>
                {said.map((t) => <span key={t} className="remark error">{t}</span>)}
                {r.worked.new_payee && r.action !== "error" && <span className="remark note">New here: {salary ? "the employee" : "this person"} is added too.</span>}
                {r.notes.map((n, i) => <span key={i} className={`remark ${n.level === "warning" ? "" : n.level}`}>{n.text}</span>)}
                {r.worked.changes?.map((t) => <span key={t} className="remark note">{t}</span>)}
                {r.details.length > 0 && <button className="link-btn small" aria-expanded={!!open[r.key]} onClick={() => setOpen((o) => ({ ...o, [r.key]: !o[r.key] }))}>{open[r.key] ? "Hide" : "Show"} its {r.details.reduce((n, d) => n + d.rows.length, 0)} detail rows</button>}
              </td></tr>}
              {open[r.key] && r.details.length > 0 && <tr className="detail-rows"><td colSpan={width}>{r.details.map((d) => <Details key={d.key} d={d} can={edit && !busy} onSave={(at, cells) => onChange([{ key: r.key, detail: [d.key, at], cells }])} />)}</td></tr>}
            </Fragment>
          );
        })}
          {q.data && !rows.length && <tr><td colSpan={columns.length + 5} className="empty-cell muted">{show === "error" ? "No row is wrong." : "No such row."}</td></tr>}</tbody>
      </table></div>
      {(q.data?.pages ?? 1) > 1 && <div className="row"><button className="btn sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>Before</button><span className="muted small">Page {q.data!.page} of {q.data!.pages}, {q.data!.total.toLocaleString("en-IN")} rows</span><button className="btn sm" disabled={page >= q.data!.pages} onClick={() => setPage(page + 1)}>Next</button></div>}
    </div>
  );
}

const wide = (c: FileColumn) => Math.max(84, Math.min(260, c.width * 7 + 18, c.kind === "text" || c.kind === "choice" ? 260 : 170));

/** One cell. Enter or leaving it saves, Esc leaves it as it was. */
function Cell({ c, value, was, wrong, can, label, onSave }: { c: FileColumn; value: string; was?: string; wrong?: string; can: boolean; label: string; onSave: (v: string) => Promise<boolean> }) {
  const [text, setText] = useState<string | null>(null);
  const done = useRef(false);
  const plain = c.kind === "date" ? shown("date", value) : c.options?.find((o) => o.value === value)?.label ?? value;
  const begin = () => { done.current = false; setText(plain); };
  const end = (save: boolean) => {
    if (done.current || text === null) return;
    done.current = true;
    if (save && text.trim() !== plain) onSave(text.trim());
    setText(null);
  };
  const number = NUMBERS.has(c.kind), said = (v: string) => c.options?.find((o) => o.value === v)?.label ?? shown(c.kind, v);
  if (text !== null) return <td className={wrong ? "wrong" : ""}><input autoFocus aria-label={label} className={number ? "num" : ""} value={text} onFocus={(e) => e.target.select()} onChange={(e) => setText(e.target.value)} onBlur={() => end(true)} list={c.options?.length ? `o-${c.key}` : undefined}
    onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); end(true); } else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); end(false); } }} /></td>;
  return (
    <td className={`${number ? "num" : ""}${wrong ? " wrong" : was !== undefined ? " moved" : ""}`} data-cell={c.key} title={wrong ?? (was !== undefined ? `Now: ${said(was) || "nothing"}` : undefined)} tabIndex={can ? 0 : undefined} role={can ? "button" : undefined} aria-label={can ? `${label}: ${said(value) || "empty"}` : undefined}
      onClick={can ? begin : undefined} onKeyDown={can ? (e) => { if (e.key === "Enter" || e.key === "F2") { e.preventDefault(); begin(); } } : undefined}>
      <span className="cell-text">{said(value)}</span>{was !== undefined && <span className="cell-text was">{said(was) || "nothing"}</span>}</td>
  );
}

/** Rows of another sheet that belong to one employee. */
function Details({ d, can, onSave }: { d: Detail; can: boolean; onSave: (row: number, cells: Record<string, string>) => Promise<boolean> }) {
  const used = d.columns.filter((c) => d.rows.some((r) => r.cells[c.key] || r.errors[c.key]));
  return (
    <div className="detail-block"><b className="small">{d.title}</b>
      <table className="grid-table" style={{ width: 70 + used.reduce((n, c) => n + wide(c), 0) }}><thead><tr><th style={{ width: 70 }}>Row</th>{used.map((c) => <th key={c.key} className={NUMBERS.has(c.kind) ? "num" : ""} style={{ width: wide(c) }}>{c.label}</th>)}</tr></thead>
        <tbody>{d.rows.map((r, i) => <tr key={i}><td className="muted"><span className="cell-text">{r.at[1]}</span></td>{used.map((c) => <Cell key={c.key} c={c} value={r.cells[c.key] ?? ""} wrong={r.errors[c.key]} can={can} label={`${d.title}, ${c.label}`} onSave={(v) => onSave(i, { [c.key]: v })} />)}</tr>)}</tbody></table>
      {used.map((c) => c.options?.length ? <datalist key={c.key} id={`o-${c.key}`}>{c.options.map((o) => <option key={o.value} value={o.label} />)}</datalist> : null)}
    </div>
  );
}

/** Of the deductor only what is taken over, and what is not and why. */
function Deductor({ row, columns }: { row?: FileRow; columns: FileColumn[] }) {
  if (!row) return <div className="muted">Loading…</div>;
  const label = (k: string) => columns.find((c) => c.key === k)?.label ?? k, taken = Object.keys(row.was);
  return (
    <div className="stack" data-table="H">
      {taken.length ? <table className="list" style={{ maxWidth: 760 }}><thead><tr><th>Field</th><th>In the file</th><th>Here until now</th></tr></thead><tbody>{taken.map((k) => <tr key={k}><td>{label(k)}</td><td><b>{row.cells[k]}</b></td><td className="muted">{row.was[k] || "nothing"}</td></tr>)}</tbody></table>
        : <p className="muted">The details of the deductor are here already. Nothing of them is changed.</p>}
      {row.notes.map((n, i) => <div key={i} className="small muted">{n.text}</div>)}
    </div>
  );
}

/** The key of what is shown changes with the file, so that the filter begins anew. */
export function useTab(imp: TdsImport | undefined): [TableKey | "", (k: TableKey) => void] {
  const [tab, setTab] = useState<TableKey | "">("");
  const has = imp?.tables.map((t) => t.kind).join("") ?? "";
  const wrong = imp?.tables.find((t) => imp.outcome.counts?.[t.kind]?.error)?.kind, first = wrong ?? imp?.tables.find((t) => t.kind === "D")?.kind ?? imp?.tables[0]?.kind ?? "";
  useEffect(() => { if (has && !has.includes(tab || "?")) setTab(first); }, [has]); // eslint-disable-line react-hooks/exhaustive-deps
  return [tab, setTab];
}
