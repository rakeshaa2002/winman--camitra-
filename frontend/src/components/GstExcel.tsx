// The Excel control of one table, or of a whole return. Two ways out (only the format, or with the rows) and one way back.
import { useEffect, useRef, useState } from "react";
import { errorText } from "../format";
import { gst } from "../gstApi";

export default function GstExcel({ reg, form, on, table = "", what, locked, onExport, onImport, onError }: {
  reg: number; form: string; on: string; table?: string; what: string; locked: boolean; /** a form with fixed rows goes out another way */ onExport?: (data: boolean) => Promise<unknown>; onImport?: (file: File) => Promise<void>; onError: (text: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const box = useRef<HTMLDivElement>(null), file = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, [open]);
  const out = (data: boolean) => run(() => (onExport ? onExport(data) : gst.excel(reg, form, on, table, data)));
  const run = async (call: () => Promise<unknown>) => { setOpen(false); setBusy(true); onError(""); try { await call(); } catch (e) { onError(errorText(e)); } finally { setBusy(false); } };
  const onKey = (e: React.KeyboardEvent) => {
    if (!open) return;
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); setOpen(false); box.current?.querySelector("button")?.focus(); }
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); const all = [...(box.current?.querySelectorAll<HTMLElement>("[role=menuitem]") ?? [])]; all[(all.indexOf(document.activeElement as HTMLElement) + (e.key === "ArrowDown" ? 1 : -1) + all.length) % all.length]?.focus(); }
  };
  return (
    <div className="excel-menu" ref={box} onKeyDown={onKey}>
      <button type="button" className="btn sm" aria-haspopup="menu" aria-expanded={open} disabled={busy} onClick={() => setOpen(!open)}>{busy ? "Working…" : "Excel"} ▾</button>
      {open && <div role="menu" aria-label={`Excel: ${what}`}>
        <button type="button" role="menuitem" autoFocus onClick={() => out(false)}>Export format only<span className="muted small">an empty {table ? "table" : "workbook"} to fill in</span></button>
        <button type="button" role="menuitem" onClick={() => out(true)}>Export data only<span className="muted small">{table ? "the rows that are here now" : "every table as a sheet, with an index"}</span></button>
        {onImport && <button type="button" role="menuitem" disabled={locked} onClick={() => { setOpen(false); file.current?.click(); }}>Import from Excel…<span className="muted small">{locked ? "this return is locked" : "you see every line before it goes in"}</span></button>}
      </div>}
      {onImport && <input ref={file} type="file" hidden accept=".xlsx" aria-label={`Excel file for ${what}`} onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) run(() => onImport(f)); }} />}
    </div>
  );
}
