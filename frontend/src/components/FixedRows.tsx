// Forms with fixed rows. What can be typed, what is worked out and what the portal sent comes with each cell.
import { useRef, useState } from "react";
import { inr, parseTyped } from "../format";
import type { Cell, Column, FormBlock, FormRow } from "../gstApi";

export default function FixedRows({ blocks, onPut, onPortal, onGo, onText, onChange, error }: {
  blocks: FormBlock[]; /** another figure where one is worked out, with the reason; all null gives them back */ onChange?: (values: Record<string, string | null>, reason: string) => Promise<boolean>; onPut: (key: string, value: string | null) => Promise<boolean>; onPortal?: (key: string, what: "convert" | "give_back") => void; /** to where a row comes from */ onGo?: (to: string, row: string) => void; onText?: (key: string, text: string) => Promise<boolean>; error: { key: string; text: string } | null;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [changing, setChanging] = useState("");
  /** Enter and the arrows go to the next place to type in the same column, over the blocks. */
  const go = (from: HTMLInputElement, by: number) => {
    const all = [...(box.current?.querySelectorAll<HTMLInputElement>("input[data-col]") ?? [])];
    const same = all.filter((x) => x.dataset.col === from.dataset.col);
    const to = same[same.indexOf(from) + by] ?? (by > 0 ? all[all.indexOf(from) + 1] : undefined);
    to?.focus(); to?.select();
  };
  return (
    <div className="stack" style={{ gap: 14 }} ref={box}>
      {blocks.map((b, i) => {
        const rate = b.rows.some((r) => r.rate);
        return (
          <section key={b.title || i}>
            {b.title && <h3 className="grid-title">{b.title} {b.ref && <span className="muted small">Table {b.ref}</span>}</h3>}
            <table className="fixed-form">
              <thead><tr><th className="ref">{b.ref_label ?? "Table"}</th><th>Particulars</th>{rate && <th className="num rate">Rate</th>}{b.columns.map((c) => <th key={c.name} className="num amt">{c.label}</th>)}</tr></thead>
              <tbody>
                {b.rows.map((r) => {
                  if (r.kind === "text") return <Reason key={r.key} row={r} columns={b.columns.length + Number(rate)} onText={onText} error={error?.key === r.key ? error.text : ""} />;
                  const bad = Object.values(r.cells).find((c) => c.key && c.key === error?.key);
                  return [
                    <tr key={r.key} className={r.kind ?? ""} data-row={r.key}>
                      <td className="ref">{r.ref}</td><th scope="row" colSpan={r.kind === "heading" ? b.columns.length + 1 + Number(rate) : 1}>{r.label}{r.change && onChange && <button className="mini row-go" type="button" aria-expanded={changing === r.change} data-change={r.change} title="This is worked out. Have another figure here, and say why" onClick={() => setChanging(changing === r.change ? "" : r.change!)}>Change…</button>}{r.note && <div className="muted small">{r.note}</div>}{r.go && onGo && <button className="mini row-go" type="button" onClick={() => onGo(r.go!, r.key)}>{r.go === "adjust" ? "Adjustments…" : "Open GSTR-2B vs Books"}</button>}</th>
                      {r.kind !== "heading" && <>{rate && <td className="num">{r.rate}</td>}{b.columns.map((c) => <td key={c.name} className={`num ${shade(r.cells[c.name])}`}>{r.cells[c.name] && <Figure cell={r.cells[c.name]} col={c.name} label={`${r.label}, ${c.label}`} onPut={onPut} onPortal={onPortal} go={go} />}</td>)}</>}
                    </tr>,
                    r.change && r.change === changing && onChange && <tr key={`${r.key}~`} className="row-change"><td colSpan={b.columns.length + 2 + Number(rate)}>
                      <Change rows={b.rows.filter((x) => Object.values(x.cells).some((c) => c.group === r.change))} columns={b.columns} error={error?.key === "change" ? error.text : ""} onSave={async (values, reason) => { if (await onChange(values, reason)) setChanging(""); }} onClose={() => setChanging("")} /></td></tr>,
                    bad && <tr key={`${r.key}!`} className="row-error"><td colSpan={b.columns.length + 2 + Number(rate)} role="alert">{error!.text}</td></tr>,
                  ];
                })}
              </tbody>
            </table>
            {b.notes.map((n) => <div key={n} className="muted small form-note">{n}</div>)}
          </section>
        );
      })}
    </div>
  );
}

/** Figures that are worked out, to be changed on purpose. The reason is kept in the change log. */
function Change({ rows, columns, error, onSave, onClose }: { rows: FormRow[]; columns: Column[]; error: string; onSave: (values: Record<string, string | null>, reason: string) => Promise<void>; onClose: () => void }) {
  const cells = rows.flatMap((r) => Object.values(r.cells).filter((c) => c.group && c.key));
  const [typed, setTyped] = useState<Record<string, string>>(() => Object.fromEntries(cells.map((c) => [c.key!, said(c.value) || "0"])));
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const send = async (values: Record<string, string | null>, why: string) => { setBusy(true); await onSave(values, why); setBusy(false); };
  const used = columns.filter((c) => rows.some((r) => r.cells[c.name]?.group));
  return (
    <form className="change-box stack" aria-label="Change what is worked out" onSubmit={(e) => { e.preventDefault(); send(Object.fromEntries(cells.map((c) => [c.key!, typed[c.key!].trim() === "" ? null : parseTyped(typed[c.key!]) ?? typed[c.key!]])), reason); }}
          onKeyDown={(e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); onClose(); } }}>
      <table><thead><tr><th />{used.map((c) => <th key={c.name} className="num">{c.label}</th>)}</tr></thead>
        <tbody>{rows.map((r) => <tr key={r.key}><th scope="row">{r.label}</th>{used.map((c) => { const x = r.cells[c.name]; return <td key={c.name}>{x?.group && <label><input className="input num" inputMode="decimal" aria-label={`${r.label}, ${c.label}: another figure`} data-new={x.key} value={typed[x.key!]} onFocus={(e) => e.target.select()} onChange={(e) => setTyped((t) => ({ ...t, [x.key!]: e.target.value }))} /><span className="muted small">worked out {said(x.suggested) || "0"}</span></label>}</td>; })}</tr>)}</tbody></table>
      <label className="field"><span>Why another figure is right here</span><input className="input" name="reason" required maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="For example: the split as it was made on the portal" /></label>
      {error && <div className="alert err" role="alert">{error}</div>}
      <div className="row"><button className="btn sm primary" disabled={busy}>Change it</button>
        {cells.some((c) => c.typed_over) && <button type="button" className="btn sm" disabled={busy} onClick={() => send(Object.fromEntries(cells.map((c) => [c.key!, null])), "")}>Back to what is worked out</button>}
        <button type="button" className="btn sm ghost" onClick={onClose}>Cancel</button></div>
    </form>
  );
}

/** The reasons for a difference: a text of the form, asked for only where there is a difference. */
function Reason({ row, columns, onText, error }: { row: FormRow; columns: number; onText?: (key: string, text: string) => Promise<boolean>; error: string }) {
  const [draft, setDraft] = useState<string | null>(null);
  const missing = row.needed && !(draft ?? row.text)?.trim();
  return (
    <tr className={`reason${missing ? " missing" : ""}`} data-row={row.key}>
      <td className="ref">{row.ref}</td>
      <td colSpan={columns + 1}><label className="field"><span>{row.label}{row.needed ? missing ? ": there is a difference, so a reason is needed. It does not have to be zero" : "" : " (no difference)"}</span>
        <textarea className="input" rows={2} maxLength={2000} data-key={row.key} disabled={!row.editable} value={draft ?? row.text ?? ""} placeholder={row.needed ? "For example: Round off" : ""} onChange={(e) => setDraft(e.target.value)}
          onBlur={async () => { if (draft === null || draft.trim() === (row.text ?? "")) { setDraft(null); return; } if (await onText?.(row.key, draft)) setDraft(null); }} /></label>
        {error && <div className="alert err" role="alert">{error}</div>}</td>
    </tr>
  );
}

const shade = (c?: Cell) => (!c ? "none" : c.portal && !c.converted ? "portal" : c.typed_over || c.converted ? "typed-over" : "");
const said = (v: string | null | undefined) => (v === null || v === undefined ? "" : inr(v));

function Figure({ cell: c, col, label, onPut, onPortal, go }: {
  cell: Cell; col: string; label: string; onPut: (key: string, value: string | null) => Promise<boolean>; onPortal?: (key: string, what: "convert" | "give_back") => void; go: (from: HTMLInputElement, by: number) => void;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  const sending = useRef<string | null>(null);
  if (!c.editable) return <>
    {said(c.value) || (c.key ? "" : "0")}
    {c.ours !== undefined && c.ours !== null && Number(c.ours) !== Number(c.value ?? 0) && <div className="ours" title="What the returns kept here give">Returns here: {said(c.ours) || "0"}</div>}
    {c.portal && <span className="cell-tools">{c.can_convert && <button className="mini" title="The portal worked this out. Type your own figure instead" onClick={() => onPortal?.(c.key!, "convert")}>Convert to input</button>}{c.fixed && <span className="more-mark" title={c.fixed}>?</span>}</span>}
  </>;
  const send = async (): Promise<boolean> => {
    const typed = draft === null ? null : draft.trim();
    if (typed === null || sending.current === typed) return true;
    const v = typed === "" ? null : parseTyped(typed) ?? typed;
    if (v === c.value || (v === null && !c.typed_over && (c.value === null || c.worked_out))) { setDraft(null); return true; }
    sending.current = typed;
    const ok = await onPut(c.key!, v);
    sending.current = null;
    if (ok) setDraft(null);
    return ok;
  };
  const why = c.typed_over ? `Typed over. Worked out: ${said(c.suggested) || "0"}${c.from ? `, from ${c.from}` : ""}` : c.worked_out ? `Worked out${c.from ? ` from ${c.from}` : ""}. A figure can be typed over it` : c.converted ? `The portal had ${said(c.portal_value) || "0"}` : undefined;
  return <span className="figure">
    {(c.typed_over || c.converted) && <button className="del" tabIndex={-1} title={c.converted ? `Back to the figure of the portal: ${said(c.portal_value) || "0"}` : `Back to the figure that is worked out: ${said(c.suggested) || "0"}`} aria-label={`${label}: undo`} onClick={() => { setDraft(null); if (c.converted) onPortal?.(c.key!, "give_back"); else onPut(c.key!, null); }}>↺</button>}
    <input data-col={col} data-key={c.key} aria-label={label} title={why} inputMode="decimal" className={c.worked_out ? "worked" : ""} value={draft ?? said(c.value)} placeholder="0" onFocus={(e) => e.target.select()} onChange={(e) => setDraft(e.target.value)} onBlur={send}
           onKeyDown={(e) => {
             const el = e.currentTarget;
             if (e.key === "Enter" || e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); if (!e.repeat || e.key !== "Enter") send().then((ok) => ok && go(el, e.key === "ArrowUp" ? -1 : 1)); }
             else if (e.key === "Escape" && draft !== null) { e.preventDefault(); e.stopPropagation(); setDraft(null); }
           }} />
  </span>;
}
