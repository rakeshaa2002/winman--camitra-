// One box of a form by PAN. Which boxes there are, and when they are asked, comes from the server.
import { useState } from "react";
import { inr, parseTyped } from "../format";
import { isAsked } from "../tdsByPanApi";
import type { PanBox, PanValues } from "../tdsByPanApi";

export function BoxField({ b, value, onChange, disabled, auto }: { b: PanBox; value: string; onChange: (v: string) => void; disabled?: boolean; auto?: boolean }) {
  const [typing, setTyping] = useState(false);
  const money = b.kind === "amount", common = { name: b.key, disabled, autoFocus: auto };
  return (
    <label className={`field${b.options.length && b.options.some((o) => o.label.length > 34) ? " two" : ""}`}><span>{b.label}{b.needed && <i className="must">*</i>}</span>
      {b.kind === "choice" || b.kind === "list" ? <select {...common} className="select" value={value} onChange={(e) => onChange(e.target.value)}><option value="" />{b.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select>
        : b.kind === "date" ? <input {...common} className="input" type="date" value={value} onChange={(e) => onChange(e.target.value)} />
        : money ? <input {...common} className="input num" inputMode="decimal" value={typing ? value : inr(value)} onFocus={(e) => { setTyping(true); const el = e.currentTarget; requestAnimationFrame(() => el.select()); }} onBlur={() => setTyping(false)} onChange={(e) => onChange(parseTyped(e.target.value) ?? "")} />
        : <input {...common} className={`input${b.kind === "percent" ? " num" : ""}`} inputMode={b.kind === "percent" ? "decimal" : b.kind === "digits" ? "numeric" : undefined} maxLength={b.kind === "percent" ? 9 : b.size} value={value} onChange={(e) => onChange(e.target.value)} />}
      {b.hint && <em className="small">{b.hint}</em>}</label>
  );
}

/** The boxes that are asked now. values: everything typed, also of the form a payee stands in. */
export function Boxes({ boxes, values, own, onChange, disabled, first }: { boxes: PanBox[]; values: PanValues; own: PanValues; onChange: (key: string, v: string) => void; disabled?: boolean; first?: boolean }) {
  return <>{boxes.filter((b) => isAsked(b, values)).map((b, i) => <BoxField key={b.key} b={b} value={own[b.key] ?? ""} onChange={(v) => onChange(b.key, v)} disabled={disabled} auto={first && i === 0} />)}</>;
}
