// The boxes of the one-line-per-item windows (Form 16, house property).
import { useState } from "react";
import { inr } from "../format";

export const num = (v: unknown) => Number(String(v ?? "").replace(/[,\s₹]/g, "")) || 0;
export const fmt = (v: unknown) => (String(v ?? "").trim() === "" || num(v) === 0 ? "" : inr(String(Math.round(num(v)))));
export const rupees = (v: unknown) => inr(String(Math.round(num(v)))) || "0";

/** A box: an amount shows with Indian commas and no paise once the cursor leaves it; text as typed. */
export function Amount({ id, label, value, onChange, cls, disabled, more, zero = false }: {
  id: string; label: string; value: unknown; onChange: (v: string) => void; cls: string; disabled: boolean; zero?: boolean; more: React.InputHTMLAttributes<HTMLInputElement>;
}) {
  const [typing, setTyping] = useState<string | null>(null);
  const amount = cls === "n";
  const shown = typing ?? (amount ? fmt(value) || (zero && String(value ?? "").trim() !== "" ? "0" : "") : String(value ?? ""));
  return (
    <input id={id} aria-label={label} className={cls} autoComplete="off" inputMode={amount ? "numeric" : undefined} disabled={disabled} value={shown} {...more}
           onChange={(e) => { setTyping(e.target.value); onChange(e.target.value); }}
           onBlur={() => setTyping(null)}
           onKeyDown={(e) => { if (e.key === "Enter") setTyping(null); }} />);
}
