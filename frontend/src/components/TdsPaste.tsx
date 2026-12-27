// Rows copied from Excel. The columns are matched by their headings, or in the order of the table from where one was typing; that can
// be changed here before anything is saved. All rows are saved, or none: the wrong ones say why.
import { useMemo, useState } from "react";
import type { Column, Values } from "../gstApi";
import { rowErrors } from "./TdsBits";
import { useEscape } from "./useEscape";

const SHOWN = 100;
const plain = (t: string) => t.toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
/** Headings people use in their own sheets. */
const ALSO: Record<string, string[]> = {
  name: ["party", "party name", "deductee", "deductee name", "employee name", "name of deductee"], pan: ["pan no", "pan number"], amount: ["amount paid", "gross amount", "amount paid credited", "value"], paid_on: ["date", "date paid", "paid on", "payment date", "date of payment", "invoice date"],
  deducted_on: ["deduction date", "date of deduction"], tax: ["tds", "tds amount", "tax deducted", "tcs"], code: ["code", "section", "section code", "payment code"], rate: ["rate", "tds rate"], challan: ["challan no", "challan", "challan serial no"],
  serial_no: ["challan no", "serial number", "challan serial no"], bsr: ["bsr"], date: ["challan date", "deposit date", "date of deposit"], certificate_no: ["certificate number", "certificate"],
};

/** The value of a cell as the server takes it. A list takes its code or its words. */
function valueOf(c: Column, text: string): Values {
  const t = text.trim();
  if (c.name === "challan") return { challan_no: t };
  if (c.kind === "yesno") return { [c.name]: /^(y|yes|true|1)$/i.test(t) };
  if (c.kind === "choice") return { [c.name]: c.options?.find((o) => plain(o.value) === plain(t) || plain(o.label) === plain(t))?.value ?? t };
  if (c.kind === "percent") return { [c.name]: t.replace("%", "") };
  return { [c.name]: t };
}

function matched(lines: string[][], columns: Column[], from: string): { heads: boolean; to: string[] } {
  const width = Math.max(...lines.map((l) => l.length));
  const found = lines[0].map((h) => columns.find((c) => plain(c.label) === plain(h) || ALSO[c.name]?.includes(plain(h)))?.name ?? "");
  if (new Set(found.filter(Boolean)).size >= 2) return { heads: true, to: [...found.map((n, i) => (found.indexOf(n) === i ? n : "")), ...Array(width - found.length).fill("")] };
  const start = Math.max(0, columns.findIndex((c) => c.name === from));
  return { heads: false, to: Array.from({ length: width }, (_, i) => columns[start + i]?.name ?? "") };
}

export default function TdsPaste({ lines, columns, from, what, onSave, onClose }: { lines: string[][]; columns: Column[]; from: string; what: string; onSave: (rows: Values[]) => Promise<void>; onClose: () => void }) {
  const can = useMemo(() => columns.filter((c) => !c.read_only && c.kind !== "link"), [columns]);
  const first = useMemo(() => matched(lines, can, from), [lines, can, from]);
  const [to, setTo] = useState(first.to);
  const [heads, setHeads] = useState(first.heads);
  const [wrong, setWrong] = useState<ReturnType<typeof rowErrors> | null>(null);
  const [busy, setBusy] = useState(false);
  const rows = (heads ? lines.slice(1) : lines).filter((l) => l.some((t) => t.trim()));
  useEscape(onClose);
  const save = async () => {
    setBusy(true); setWrong(null);
    try { await onSave(rows.map((l) => Object.assign({}, ...l.map((t, i) => { const c = can.find((x) => x.name === to[i]); return c && t.trim() ? valueOf(c, t) : {}; })))); } catch (x) { setWrong(rowErrors(x)); setBusy(false); }
  };
  const bad = wrong ? Object.keys(wrong.rows).map(Number) : [];
  const shown = bad.length ? bad.slice(0, SHOWN) : rows.slice(0, SHOWN).map((_, i) => i);
  return (
    <div className="overlay" onMouseDown={onClose}>
      <div className="modal stack paste-box" role="dialog" aria-label="Rows from Excel" onMouseDown={(e) => e.stopPropagation()} onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } }}>
        <h2>{rows.length} {rows.length === 1 ? "row" : "rows"} from Excel for {what}</h2>
        <p className="muted" style={{ margin: 0 }}>Say what each column is. Nothing is saved until you press Save. If one row is wrong, none is saved.</p>
        <label className="row small"><input type="checkbox" checked={heads} onChange={(e) => setHeads(e.target.checked)} />The first row has the headings</label>
        {wrong && <div className="alert err" role="alert">{wrong.all}</div>}
        <div className="grid-scroll" style={{ maxHeight: "50vh", overflow: "auto" }}>
          <table className="grid-table paste-table">
            <thead><tr><th style={{ width: 46 }}>Row</th>{to.map((n, i) => <th key={i}><select aria-label={`Column ${i + 1}`} value={n} onChange={(e) => setTo((x) => x.map((v, j) => (j === i ? e.target.value : v === e.target.value ? "" : v)))}><option value="">Leave out</option>{can.map((c) => <option key={c.name} value={c.name}>{c.label}</option>)}</select></th>)}</tr></thead>
            <tbody>{shown.map((i) => [<tr key={i} className={to.every((n) => !n) ? "repeated" : ""}><td className="num">{i + 1}</td>{to.map((n, j) => <td key={j} className={n ? "" : "repeated"}><span className="cell-text">{rows[i]?.[j]}</span></td>)}</tr>,
              wrong?.rows[i] && <tr key={`e${i}`} className="row-error"><td colSpan={to.length + 1} role="alert">{wrong.rows[i].message}</td></tr>])}</tbody>
          </table>
        </div>
        {(bad.length || rows.length) > SHOWN && <span className="muted small">The first {SHOWN} are shown.</span>}
        <div className="row"><span className="grow" /><button className="btn" onClick={onClose}>Cancel</button><button className="btn primary" autoFocus disabled={busy || !rows.length || to.every((n) => !n)} onClick={save}>{busy ? "Saving…" : `Save ${rows.length} rows`}</button></div>
      </div>
    </div>
  );
}
