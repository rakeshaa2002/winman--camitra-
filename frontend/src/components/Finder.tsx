// Finding things on a return. Two questions, one box:
//   Search this return       names, amounts and answers that are there, folded or not, in the forms behind the rows too
//   Where do I enter this?   what the preparer has in hand ("80D parents", "Form 16 TDS"): the row, the form and the way to it
// Down/Up move through the answers, Enter goes there. What is not on this return says why instead.
import { useEffect, useRef, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api } from "../api";
import { errorText, inr, sectionBeside } from "../format";
import type { Hit } from "../types";

export type FindMode = "search" | "where";

export const wayTo = (path: string[]) => path.filter(Boolean).join(" › ");

/** What is still to be done at the place the answer leads to. */
export const pickHint = (h: Hit) => (h.pick.length ? `Choose ${h.pick.map((p) => `"${p}"`).join(", then ")} from the list.` : "");

/** What was typed, once the typing pauses. */
export function useSettled(text: string, ms = 220) {
  const [settled, setSettled] = useState(text);
  useEffect(() => { const t = setTimeout(() => setSettled(text), ms); return () => clearTimeout(t); }, [text, ms]);
  return settled.trim();
}

export function HitLine({ h, onGo }: { h: Hit; onGo?: (h: Hit) => void }) {
  const section = sectionBeside(h.label, h.section);
  const said = <>
    <span className="row"><b className="grow">{h.label}{h.text && <span className="muted"> {h.text}</span>}</b>
      {section && <span className="badge">{section}</span>}{h.value !== null && h.value !== undefined && h.value !== "" && <span className="num">{inr(h.value)}</span>}</span>
    <span className="muted small">{wayTo(h.path) || "The sheet"}</span>
    {h.pick.length > 0 && !h.why_not && <span className="small pick-hint">{pickHint(h)}</span>}
    {h.why_not && <span className="small why-not">{h.why_not}</span>}
    {h.note && !h.why_not && <span className="small why-not">{h.note}</span>}
  </>;
  return onGo && h.place && !h.why_not
    ? <button type="button" className="hit" onClick={() => onGo(h)}>{said}</button>
    : <div className={`hit still${h.why_not ? " absent" : ""}`}>{said}</div>;
}

export default function Finder({ compId, mode, onMode, onGo, onClose }: {
  compId: number; mode: FindMode; onMode: (m: FindMode) => void; onGo: (h: Hit) => void; onClose: () => void;
}) {
  const [text, setText] = useState("");
  const q = useSettled(text);
  const box = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const found = useQuery({
    queryKey: ["find", compId, mode, q], enabled: q.length > 1, placeholderData: keepPreviousData, gcTime: 0,
    queryFn: async () => (mode === "search" ? (await api.search(compId, q)).groups : [{ code: "where", title: "", total: 0, hits: (await api.where(q, { computation: compId })).answers }]),
  });
  const groups = q.length > 1 ? found.data ?? [] : [];
  const nothing = found.data && !found.isPlaceholderData && q.length > 1 && !groups.some((g) => g.hits.length);

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") { e.preventDefault(); onClose(); return; }
    const hits = [...(box.current?.querySelectorAll<HTMLElement>("button.hit") ?? [])];
    const at = hits.indexOf(document.activeElement as HTMLElement);
    if (e.key === "ArrowDown") { e.preventDefault(); hits[Math.min(at + 1, hits.length - 1)]?.focus(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); if (at > 0) hits[at - 1].focus(); else input.current?.focus(); }
    else if (e.key === "Enter" && at < 0 && q === text.trim() && !found.isFetching) { e.preventDefault(); hits[0]?.click(); }
  };

  return (
    <div className="overlay" onMouseDown={onClose}>
      <div className="modal finder" ref={box} role="dialog" aria-label={mode === "search" ? "Search this return" : "Where do I enter this?"} onMouseDown={(e) => e.stopPropagation()} onKeyDown={onKeyDown}>
        <div className="row tabs-row">
          <div className="tabs grow" role="tablist">
            {([["search", "Search this return"], ["where", "Where do I enter this?"]] as const).map(([m, label]) => (
              <button key={m} role="tab" aria-selected={mode === m} className={`tab${mode === m ? " on" : ""}`} onClick={() => { onMode(m); input.current?.focus(); }}>{label}</button>
            ))}
          </div>
          <button className="btn ghost sm" onClick={onClose} aria-label="Close">✕</button>
        </div>
        <input ref={input} className="input find-box" autoFocus value={text} onChange={(e) => setText(e.target.value)} aria-label="What are you looking for?"
               placeholder={mode === "search" ? "A name, an amount or a section: gratuity, 1,50,000, 80C" : "What you have in hand: gratuity, 80D parents, Form 16 TDS, 44AD"} />
        <div className="find-results" aria-live="polite">
          {found.error && <div className="alert err">{errorText(found.error)}</div>}
          {groups.filter((g) => g.hits.length).map((g) => (
            <section key={g.code}>
              {g.title && <h3>{g.title} <span className="muted">({g.total})</span></h3>}
              {g.hits.map((h, i) => <HitLine key={`${g.code}${i}`} h={h} onGo={onGo} />)}
              {g.total > g.hits.length && <div className="muted small">and {g.total - g.hits.length} more: type more of the name</div>}
            </section>
          ))}
          {nothing && <div className="muted">{mode === "search" ? <>Nothing on this return is called that. <button className="crumb" onClick={() => { onMode("where"); input.current?.focus(); }}>Ask where it would be entered</button></> : "No row or form answers to that. Try the section number, or another word for it."}</div>}
          {q.length < 2 && <div className="muted small"><span className="kbd">↑↓</span> move · <span className="kbd">Enter</span> go there · <span className="kbd">Esc</span> close</div>}
        </div>
      </div>
    </div>
  );
}
