// The Deductor screen: the deductor on the left, the responsible person on the right; the boxes of a government office below.
import { useEffect, useImperativeHandle, useRef, useState, type Ref } from "react";
import type { ListItem, WorkRow } from "../tdsWorkApi";
import { Cell, type CellHandle, type Typing } from "./TdsWorkTable";

const narrow = () => window.innerWidth <= 760;

export default function TdsWorkForm({ left, right, govt, wrong, lists, free, waiting, refused, locked, aim, onCell, onSay, onHelp, onCopy, onAt, typing }: {
  left: WorkRow[]; right: WorkRow[]; govt: WorkRow[]; wrong: (number | string)[]; lists: Record<string, ListItem[]>; free: string[]; waiting: Record<string, string>; refused: { key: string; text: string; n: number } | null; locked: boolean;
  /** the box to begin in */ aim: { key: string; n: number } | null; onCell: (key: string, text: string) => void; onSay: (text: string) => void; onHelp: (key: string) => void; onCopy: () => void; /** which box is active */ onAt: (row: WorkRow | null) => void; typing: Ref<Typing>;
}) {
  const cell = useRef<CellHandle>(null), desk = useRef<HTMLDivElement>(null);
  const order = [...left, ...right, ...govt].filter((r) => !r.flags.head && !r.flags.blank && !r.flags.lock);
  const [at, setAt] = useState(() => order[0]?.key ?? "");
  const [stacked, setStacked] = useState(narrow);
  useEffect(() => { const on = () => setStacked(narrow()); window.addEventListener("resize", on); return () => window.removeEventListener("resize", on); }, []);
  useEffect(() => { if (aim) setAt(aim.key); }, [aim]);
  useEffect(() => { onAt(order.find((r) => r.key === at) ?? null); }, [at]); // eslint-disable-line react-hooks/exhaustive-deps
  const commit = () => cell.current?.commit() ?? true;
  useImperativeHandle(typing, () => ({ commit, focus: () => cell.current?.focus(), edit: () => cell.current?.edit(), openList: () => cell.current?.openList() }));
  const step = (by: number) => { const i = order.findIndex((r) => r.key === at), to = order[Math.min(Math.max(i + by, 0), order.length - 1)]; if (to) setAt(to.key); };
  const go = (key: string) => { if (key === at) return; if (commit()) setAt(key); };

  const label = (r: WorkRow | undefined, k: string) => !r || r.flags.blank ? <td key={k} className="tw-blank" /> : r.flags.head
    ? <td key={k} className="tw-head">{r.label}{r.flags.h && <button type="button" className="tw-q" aria-label={`Help: ${r.label}`} onClick={() => onHelp(r.key)}>?</button>}</td>
    : <td key={k} className="tw-lab"><div className="tw-in"><span title={r.label}>{r.label}</span><span className="tw-end">{r.flags.h && <button type="button" className="tw-q" title="Help" aria-label={`Help: ${r.label}`} onClick={() => onHelp(r.key)}>?</button>}<span className="tw-star">{r.flags.r ? "*" : ""}</span></span></div></td>;
  const box = (r: WorkRow | undefined, k: string) => {
    if (!r || r.flags.blank) return <td key={k} className="tw-blank" />;
    if (r.flags.head) return <td key={k} className="tw-head">{r.key === left.find((x) => x.flags.head)?.key && !locked && <button type="button" className="tw-copy" title="Copy the address to the responsible person" onClick={() => { if (commit()) onCopy(); }}>&gt;&gt;</button>}</td>;
    const v = waiting[`|${r.key}`] ?? r.value ?? "", open = r.key === at && !r.flags.lock && !locked;
    return (
      <td key={k} data-key={r.key} className={`tw-val ${r.flags.lock ? "tw-lock" : ""} ${r.key === at ? "tw-now" : ""} ${wrong.includes(r.key) ? "tw-bad" : ""}`} title={v} onMouseDown={(e) => { if (r.key !== at && !r.flags.lock) { e.preventDefault(); go(r.key); } }}>
        {open ? <Cell key={`${r.key}${refused?.key === r.key ? refused.n : ""}`} ref={cell} value={v} start={refused?.key === r.key ? refused.text : undefined} label={r.label} items={r.list ? (lists[r.list] ?? []).map((x) => x.label) : null} free={!r.list || free.includes(r.list)}
          onTake={(text) => onCell(r.key, text)} onTaken={() => step(1)} onSay={onSay}
          onKeys={(e) => { if (e.ctrlKey || e.metaKey) return; if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); if (commit()) step(e.shiftKey ? -1 : 1); } else if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); if (commit()) step(e.key === "ArrowDown" ? 1 : -1); } }} /> : <span className="tw-text">{v}</span>}
      </td>);
  };
  const lines = stacked ? [...left, ...right.filter((r) => !r.flags.blank), ...govt].map((r) => [r]) : [...Array.from({ length: Math.max(left.length, right.length) }, (_, i) => [left[i], right[i]]), ...govt.map((r) => [r, undefined])];
  return (
    <div className="tw-desk" ref={desk} data-screen="deductor">
      <table className={`tw-pair${stacked ? " tw-one" : ""}`}><colgroup>{stacked ? <><col style={{ width: "44%" }} /><col /></> : <><col style={{ width: "23%" }} /><col style={{ width: "26%" }} /><col style={{ width: "23%" }} /><col /></>}</colgroup>
        <tbody>{lines.map((pair, i) => <tr key={i}>{pair.flatMap((r, j) => [label(r, `l${j}`), box(r, `b${j}`)])}</tr>)}</tbody></table>
    </div>
  );
}
