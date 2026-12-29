// Forms with fixed rows. What can be typed, what is worked out and what the portal sent comes with each cell.
import { useRef, useState } from "react";
import { inr, parseTyped } from "../format";
import type { Cell, Column, FormBlock, FormRow } from "../gstApi";
import { HelpDot } from "./GstRows";

export default function FixedRows({ blocks, onPut, onPortal, onBack, onGo, onText, onChange, error, noted, onEnd }: {
  blocks: FormBlock[]; /** the notes of the blocks are shown elsewhere */ noted?: boolean; /** Enter in the last place to type */ onEnd?: () => void; /** another figure where one is worked out, with the reason; all null gives them back */ onChange?: (values: Record<string, string | null>, reason: string) => Promise<boolean>; onPut: (key: string, value: string | null) => Promise<boolean>; /** another figure than the portal's, with the reason */ onPortal?: (key: string, value: string, reason: string) => Promise<boolean>; /** the portal's figure holds again */ onBack?: (key: string) => void; /** to where a row comes from */ onGo?: (to: string, row: string) => void; onText?: (key: string, text: string) => Promise<boolean>; error: { key: string; text: string } | null;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [changing, setChanging] = useState("");
  const [pink, setPink] = useState(""); // the figure of the portal that is being changed
  /** Enter goes to the right, then to the next row; the arrows stay in the column. Both go over the blocks. */
  const go = (from: HTMLInputElement, by: number, across?: boolean) => {
    const all = [...(box.current?.querySelectorAll<HTMLInputElement>("input[data-col]") ?? [])];
    if (across) { const to = all[all.indexOf(from) + 1]; if (to) { to.focus(); to.select(); } else onEnd?.(); return; }
    const same = all.filter((x) => x.dataset.col === from.dataset.col);
    const to = same[same.indexOf(from) + by] ?? (by > 0 ? all[all.indexOf(from) + 1] : undefined);
    to?.focus(); to?.select();
  };
  return (
    <div className="stack" style={{ gap: 14 }} ref={box}>
      {blocks.map((b, i) => {
        const rate = b.rate_label ?? (b.rows.some((r) => r.rate) ? "Rate" : ""), ref = !!b.ref_label, inner = b.rows.some((r) => r.inner), wide = b.columns.length + 1 + Number(!!rate) + Number(ref) + Number(inner);
        return (
          <section key={b.title || i}>
            {b.title && <h3 className="grid-title">{b.title}</h3>}
            <table className="fixed-form">
              <thead><tr><th>{b.first ?? "Particulars"}</th>{ref && <th className="ref">{b.ref_label}</th>}{rate && <th className={`num rate${b.rate_label ? " wide" : ""}`}>{rate}</th>}{inner && <th className="num amt" aria-label="Amounts that are added up" />}{b.columns.map((c) => <th key={c.name} className="num amt">{c.label}</th>)}</tr></thead>
              <tbody>
                {b.rows.map((r) => {
                  if (r.kind === "blank") return <tr key={r.key} className="blank" aria-hidden><td colSpan={wide} /></tr>;
                  if (r.kind === "text") return <Reason key={r.key} row={r} columns={wide} refs={ref} onText={onText} error={error?.key === r.key ? error.text : ""} />;
                  const bad = Object.values(r.cells).find((c) => c.key && c.key === error?.key);
                  return [
                    <tr key={r.key} className={r.kind ?? ""} data-row={r.key}>
                      <th scope="row" title={!ref && r.ref ? `Table ${r.ref}` : undefined} style={r.level ? { paddingLeft: 8 + r.level * 18 } : undefined} colSpan={r.kind === "heading" ? wide : 1}>{r.kind === "named" ? <Named row={r} onText={onText} /> : r.label}{r.note && b.quiet && !r.off && <HelpDot about={r.label} text={r.note} />}{r.change && onChange && <button className="mini row-go" type="button" aria-expanded={changing === r.change} data-change={r.change} title="This is worked out. Have another figure here, and say why" onClick={() => setChanging(changing === r.change ? "" : r.change!)}>Change…</button>}{r.note && (!b.quiet || r.off) && <div className={r.off ? "row-off small" : "muted small"}>{r.note}</div>}{r.go && onGo && <button className="mini row-go" type="button" onClick={() => onGo(r.go!, r.key)}>{r.go === "adjust" ? "Adjustments…" : "Open GSTR-2B vs Books"}</button>}</th>
                      {r.kind !== "heading" && <>{ref && <td className="ref">{r.ref}</td>}{rate && <td className="num">{r.rate}</td>}{inner && !r.inner && <td className="none" />}{b.columns.map((c) => <td key={c.name} className={`num ${shade(r.cells[c.name], r.pink)}`}>{r.cells[c.name] && <Figure cell={r.cells[c.name]} col={c.name} label={`${r.label}, ${c.label}`} onPut={onPut} onPink={onPortal && ((k) => setPink(pink === k ? "" : k))} onBack={onBack} go={go} />}</td>)}{inner && r.inner && <td className="none" />}</>}
                    </tr>,
                    r.change && r.change === changing && onChange && <tr key={`${r.key}~`} className="row-change"><td colSpan={wide}>
                      <Change rows={b.rows.filter((x) => Object.values(x.cells).some((c) => c.group === r.change))} columns={b.columns} error={error?.key === "change" ? error.text : ""} onSave={async (values, reason) => { if (await onChange(values, reason)) setChanging(""); }} onClose={() => setChanging("")} /></td></tr>,
                    error && r.kind === "named" && error.key === r.key && <tr key={`${r.key}?`} className="row-error"><td colSpan={wide} role="alert">{error.text}</td></tr>,
                    pink && onPortal && b.columns.filter((c) => r.cells[c.name]?.key === pink).map((c) => <tr key={`${r.key}^`} className="row-change"><td colSpan={wide}>
                      <Pink cell={r.cells[c.name]} label={`${r.label}, ${c.label}`} error={error?.key === `portal ${pink}` ? error.text : ""} onSave={async (value, reason) => { if (await onPortal(pink, value, reason)) setPink(""); }} onClose={() => setPink("")} /></td></tr>),
                    bad && <tr key={`${r.key}!`} className="row-error"><td colSpan={wide} role="alert">{error!.text}</td></tr>,
                  ];
                })}
              </tbody>
            </table>
            {!noted && b.notes.map((n) => <div key={n} className="muted small form-note">{n}</div>)}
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

/** A figure of the portal, to be changed on purpose: the other figure and why it is right. The portal's own stays on record. */
function Pink({ cell, label, error, onSave, onClose }: { cell: Cell; label: string; error: string; onSave: (value: string, reason: string) => Promise<void>; onClose: () => void }) {
  const [value, setValue] = useState(said(cell.value) || "0");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <form className="change-box stack" aria-label="Change a figure of the portal" onSubmit={async (e) => { e.preventDefault(); setBusy(true); await onSave(parseTyped(value) ?? value, reason); setBusy(false); }}
          onKeyDown={(e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); onClose(); } }}>
      <label className="field"><span>{label}: the portal has {said(cell.value) || "0"}</span><input className="input num" autoFocus inputMode="decimal" name="figure" required value={value} onFocus={(e) => e.target.select()} onChange={(e) => setValue(e.target.value)} /></label>
      <label className="field"><span>Why another figure is right here</span><input className="input" name="reason" required maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} /></label>
      {error && <div className="alert err" role="alert">{error}</div>}
      <div className="row"><button className="btn sm primary" disabled={busy}>Change it</button><button type="button" className="btn sm ghost" onClick={onClose}>Cancel</button></div>
    </form>
  );
}

/** One of several things under a row of the form: what it is, said by the preparer. */
function Named({ row, onText }: { row: FormRow; onText?: (key: string, text: string) => Promise<boolean> }) {
  const [draft, setDraft] = useState<string | null>(null);
  const send = async () => { if (draft === null || draft.trim() === (row.text ?? "")) { setDraft(null); return true; } const ok = !!(await onText?.(row.key, draft.trim())); if (ok) setDraft(null); return ok; };
  return <input className="input named" data-key={row.key} aria-label={`${row.label}: what it is`} maxLength={200} disabled={!row.editable} value={draft ?? row.text ?? ""} placeholder="What it is" onChange={(e) => setDraft(e.target.value)} onBlur={send}
                onKeyDown={(e) => { const el = e.currentTarget; if (e.key === "Enter") { e.preventDefault(); el.closest("tr")?.querySelector<HTMLInputElement>("input[data-col]")?.focus(); } else if (e.key === "Escape" && draft !== null) { e.preventDefault(); e.stopPropagation(); setDraft(null); } }} />;
}

/** The reasons for a difference: texts of the form, one in a line and an empty line at the end. They are asked for only where there is a difference. */
function Reason({ row, columns, refs, onText, error }: { row: FormRow; columns: number; refs: boolean; onText?: (key: string, text: string) => Promise<boolean>; error: string }) {
  const [draft, setDraft] = useState<string[] | null>(null);
  const kept = (row.text ?? "").split("\n").filter((x) => x.trim()), typed = draft ?? kept;
  const lines = !row.editable && typed.length ? typed : [...typed.slice(0, typed.length - Number(!!typed.length && !typed[typed.length - 1].trim())), ""];
  const missing = row.needed && !typed.some((x) => x.trim());
  const send = async () => { if (draft === null) return; const text = draft.map((x) => x.trim()).filter(Boolean).join("\n"); if (text === kept.join("\n") || (await onText?.(row.key, text))) setDraft(null); };
  return (
    <tr className={`reason${missing ? " missing" : ""}`} data-row={row.key}>
      <td colSpan={columns}><div className="field"><span>{row.label}{refs && row.ref && ` (${row.ref})`}{row.needed ? missing ? ": there is a difference, so a reason is needed. It does not have to be zero" : "" : " (no difference)"}</span>
        {lines.map((x, i) => <input key={i} className="input" maxLength={300} data-key={row.key} aria-label={`${row.label}, line ${i + 1}`} disabled={!row.editable} value={x} placeholder={row.needed && !i ? "For example: Round off" : ""} onChange={(e) => setDraft(lines.map((y, n) => (n === i ? e.target.value : y)))} onBlur={send}
          onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); const next = e.currentTarget.nextElementSibling as HTMLInputElement | null; if (next) next.focus(); else e.currentTarget.blur(); } }} />)}</div>
        {error && <div className="alert err" role="alert">{error}</div>}</td>
    </tr>
  );
}

const shade = (c?: Cell, pink?: boolean) => (!c ? "none" : c.portal && !c.converted ? "portal" : c.typed_over || c.converted ? "typed-over" : pink ? "pink" : c.editable ? "" : "worked-out");
const said = (v: string | null | undefined) => (v === null || v === undefined ? "" : inr(v));

function Figure({ cell: c, col, label, onPut, onPink, onBack, go }: {
  cell: Cell; col: string; label: string; onPut: (key: string, value: string | null) => Promise<boolean>; onPink?: (key: string) => void; onBack?: (key: string) => void; go: (from: HTMLInputElement, by: number, across?: boolean) => void;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  const sending = useRef<string | null>(null);
  if (!c.editable) return <>
    {said(c.value) || (c.key ? "" : "0")}
    {c.ours !== undefined && c.ours !== null && Number(c.ours) !== Number(c.value ?? 0) && <div className="ours" title="What the returns kept here give">Returns here: {said(c.ours) || "0"}</div>}
    {c.portal && <span className="cell-tools">{c.can_convert && <button type="button" className="mini" data-pink={c.key} title="The portal worked this out. Have another figure here, and say why" onClick={() => onPink?.(c.key!)}>Change…</button>}{c.fixed && <span className="more-mark" title={c.fixed}>?</span>}</span>}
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
  const why = c.typed_over ? `Typed over. Worked out: ${said(c.suggested) || "0"}${c.from ? `, from ${c.from}` : ""}` : c.worked_out ? `Worked out${c.from ? ` from ${c.from}` : ""}. A figure can be typed over it` : c.converted ? `The portal had ${said(c.portal_value) || "0"}.${c.why ? ` Changed because: ${c.why}` : ""}` : undefined;
  return <span className="figure">
    {(c.typed_over || c.converted) && <button className="del" tabIndex={-1} title={c.converted ? `Back to the figure of the portal: ${said(c.portal_value) || "0"}` : `Back to the figure that is worked out: ${said(c.suggested) || "0"}`} aria-label={`${label}: undo`} onClick={() => { setDraft(null); if (c.converted) onBack?.(c.key!); else onPut(c.key!, null); }}>↺</button>}
    <input data-col={col} data-key={c.key} aria-label={label} title={why} inputMode="decimal" className={c.worked_out ? "worked" : ""} value={draft ?? said(c.value)} placeholder="0" onFocus={(e) => e.target.select()} onChange={(e) => setDraft(e.target.value)} onBlur={send}
           onKeyDown={(e) => {
             const el = e.currentTarget;
             if (e.key === "Enter" || e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); if (!e.repeat || e.key !== "Enter") send().then((ok) => ok && go(el, e.key === "ArrowUp" ? -1 : 1, e.key === "Enter")); }
             else if (e.key === "Escape" && draft !== null) { e.preventDefault(); e.stopPropagation(); setDraft(null); }
           }} />
  </span>;
}
