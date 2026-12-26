// "…" of an item of the Chapter VI-A list, as in the user's sample (ca-mitra-deductions-dropdown.zip, index.html): the amount
// and the boxes set for the item. The server says which boxes there are (apps/computation/deductions.py) and works out what is
// allowed; what is still missing stands in red under the row of the sheet and does not stop saving.
import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { errorText } from "../format";
import type { SchedulePayload, SheetPayload } from "../types";
import { Amount } from "./formBoxes";

interface Box { name: string; label: string; type: "n" | "t" | "d" | "c"; upper: boolean }
interface Item { label: string; auto: boolean; amt: string; boxes: Box[]; lists: Record<string, string[]> }

export default function DeductionForm({ compId, start, onClose, onSheet }: {
  compId: number; start: SchedulePayload; onClose: () => void; onSheet: (p: SheetPayload) => void;
}) {
  const item = start.outputs.item as Item;
  const [data, setData] = useState<Record<string, unknown>>(start.data);
  const [dirty, setDirty] = useState(false);
  const typed = useRef(false); // the amount goes back only if it was typed here
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const root = useRef<HTMLDivElement>(null);
  const locked = start.locked;

  useEffect(() => { (root.current?.querySelector<HTMLElement>("input:not(:disabled)") ?? root.current?.querySelector<HTMLElement>("button"))?.focus(); }, []);

  const set = (name: string, v: unknown) => { setData((d) => ({ ...d, [name]: v })); setDirty(true); setError(""); if (name === "amount") typed.current = true; };
  const save = async (): Promise<boolean> => {
    if (busy) return false;
    if (locked || !dirty) return true;
    setBusy(true);
    try {
      const { amount, ...boxes } = data;
      const r = await api.saveSchedule(compId, start.row_id, typed.current ? { ...boxes, amount } : boxes);
      setData(r.schedule.data); setDirty(false); onSheet(r.sheet);
      return true;
    } catch (e) { setError(errorText(e)); return false; } finally { setBusy(false); }
  };
  const done = () => { save().then((ok) => ok && onClose()); };
  const close = () => { if (dirty && !confirm("Close without saving the changes in this form?")) return; onClose(); };

  const keysAt = useRef<(e: KeyboardEvent) => void>(() => undefined);
  keysAt.current = (e) => {
    const ctrl = e.ctrlKey || e.metaKey;
    if (ctrl && e.key.toLowerCase() === "s") { e.preventDefault(); save(); }
    else if (ctrl && e.key === "Enter") { e.preventDefault(); if (!e.repeat) done(); }
    else if (e.key === "Escape") { e.preventDefault(); close(); }
  };
  useEffect(() => {
    const on = (e: KeyboardEvent) => keysAt.current(e);
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, []);
  const onKey = (e: React.KeyboardEvent) => {
    const t = e.target as HTMLElement;
    if (e.key === "Enter" && !e.ctrlKey && !e.metaKey && t.matches("input")) {
      e.preventDefault();
      const all = [...root.current!.querySelectorAll<HTMLElement>("input:not(:disabled), .go")];
      all[all.indexOf(t) + 1]?.focus();
    }
  };

  const box = (b: Box) => {
    const id = `ded-${b.name}`, list = item.lists[b.name];
    if (b.type === "c") return <label key={b.name} className="c"><input id={id} type="checkbox" checked={!!data[b.name]} disabled={locked} onChange={(e) => set(b.name, e.target.checked)} />{b.label}</label>;
    if (b.type === "d") return <label key={b.name}>{b.label}<input id={id} type="date" value={String(data[b.name] ?? "")} disabled={locked} onChange={(e) => set(b.name, e.target.value)} /></label>;
    return (
      <label key={b.name}>{b.label}
        <Amount id={id} label={b.label} cls={b.type === "n" ? "n" : b.upper ? "up" : ""} value={data[b.name]} disabled={locked} zero={b.type === "n"}
                more={list ? { list: `${id}-list` } : {}} onChange={(v) => set(b.name, b.upper ? v.toUpperCase() : v)} />
        {list && <datalist id={`${id}-list`}>{list.map((x) => <option key={x} value={x} />)}</datalist>}
      </label>);
  };
  return (
    <div className="overlay" onMouseDown={close}>
      <div className="ded" ref={root} role="dialog" aria-label={item.label} onMouseDown={(e) => e.stopPropagation()} onKeyDown={onKey}
           onFocus={(e) => { if ((e.target as HTMLElement).matches("input.n")) (e.target as HTMLInputElement).select(); }}>
        <h2>{item.label}</h2>
        <p>{item.auto ? "The amount fills by itself." : item.boxes.length ? "" : "Only the amount is needed."}</p>
        <div className="g">
          {!item.auto && <label>{item.amt}<Amount id="ded-amount" label={item.amt} cls="n" value={data.amount} disabled={locked} more={{}} onChange={(v) => set("amount", v)} /></label>}
          {item.boxes.map(box)}
        </div>
        {error && <div className="alert err" role="alert">{error}</div>}
        <button type="button" className="go" disabled={busy} onClick={done}>Done</button>
      </div>
    </div>
  );
}
