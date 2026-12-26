// To look up, without opening a return: where something is entered, and what every drop-down holds.
// With a return chosen, an answer also leads there.
import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../api";
import { HitLine, useSettled, wayTo } from "../components/Finder";
import { errorText } from "../format";
import type { Hit } from "../types";
import { goLink } from "../components/goLink";

export default function ReferencePage() {
  const nav = useNavigate();
  const [asked, setAsked] = useSearchParams();
  const get = (k: string) => asked.get(k) ?? "";
  const set = (data: Record<string, string>) => setAsked((p) => { const n = new URLSearchParams(p); Object.entries(data).forEach(([k, v]) => (v ? n.set(k, v) : n.delete(k))); return n; }, { replace: true });
  const [text, setText] = useState("");
  const [name, setName] = useState("");
  const q = useSettled(text), status = get("status");
  const comps = useQuery({ queryKey: ["computations"], queryFn: () => api.computations() });
  const comp = comps.data?.find((c) => String(c.id) === get("computation"));
  const of = comp ? { computation: comp.id } : { status };
  const found = useQuery({ queryKey: ["where", of, q], queryFn: () => api.where(q, of), enabled: q.length > 1, placeholderData: keepPreviousData });
  const ref = useQuery({ queryKey: ["reference", status], queryFn: () => api.reference("", status), staleTime: 300_000, placeholderData: keepPreviousData });
  const words = name.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const fits = (...said: string[]) => { const t = said.join(" ").toLowerCase(); return words.every((w) => t.includes(w)); };
  const lists = (ref.data?.lists ?? []).map((l) => ({ ...l, items: fits(l.title) ? l.items : l.items.filter((i) => fits(l.title, i.label, i.section)) })).filter((l) => l.items.length);

  return (
    <div className="stack" style={{ maxWidth: 1100, gap: 14 }}>
      <h1>Where do I enter this?</h1>
      <section className="card stack">
        <div className="row filters">
          <label className="field grow"><span>What you have in hand</span><input className="input find-box" name="where" autoFocus value={text} onChange={(e) => setText(e.target.value)} placeholder="gratuity, 80D parents, Form 16 TDS, 44AD" /></label>
          <label className="field"><span>For the return of</span><select className="select" name="computation" style={{ maxWidth: 300 }} value={get("computation")} onChange={(e) => set({ computation: e.target.value })}>
            <option value="">No return: only look it up</option>{comps.data?.map((c) => <option key={c.id} value={c.id}>{c.client.name}, A.Y. {c.ay}</option>)}</select></label>
        </div>
        {found.error && <div className="alert err">{errorText(found.error)}</div>}
        {q.length > 1 && found.data && <div className="find-results" aria-live="polite">
          {found.data.answers.map((h, i) => <HitLine key={i} h={h} onGo={comp ? (x: Hit) => nav(goLink(comp.id, x)) : undefined} />)}
          {!found.isPlaceholderData && found.data.answers.length === 0 && <div className="muted">No row or form answers to that. Try the section number, or another word for it.</div>}
          {!comp && found.data.answers.length > 0 && <div className="muted small">Choose a return above to go straight there.</div>}
        </div>}
      </section>

      <h2>What every drop-down holds</h2>
      <div className="row filters">
        <label className="field"><span>Status</span><select className="select" name="status" value={ref.data?.status ?? status} onChange={(e) => set({ status: e.target.value })}>{ref.data?.statuses.map((s) => <option key={s.code} value={s.code}>{s.label}</option>)}</select></label>
        <label className="field grow"><span>Show only</span><input className="input" name="filter" type="search" value={name} onChange={(e) => setName(e.target.value)} placeholder="allowances, 10(13A), capital gains" /></label>
      </div>
      {ref.error && <div className="alert err">{errorText(ref.error)}</div>}
      {ref.data?.closed.note && <div className="alert info" role="note">{ref.data.closed.note}
        {ref.data.closed.heads.map((h) => <div key={h.head} className="small"><b>{h.name}</b>: {h.why}</div>)}</div>}
      {lists.map((l) => (
        <details key={`${l.key}${words.length > 0}`} className="card ref-list" open={words.length > 0 || undefined}>
          <summary><b>{l.title}</b> <span className="muted">({l.items.length})</span>{l.path.length > 0 && <div className="muted small">{wayTo(l.path)}</div>}</summary>
          <table className="list"><thead><tr><th>Item</th><th>Section</th><th /></tr></thead>
            <tbody>{l.items.map((i) => (
              <tr key={i.key}><td>{i.label}</td><td className="nowrap">{i.section}</td>
                <td className="small muted">{[i.only, i.why_not, i.has_form ? "opens a form" : ""].filter(Boolean).join(" · ")}</td></tr>
            ))}</tbody></table>
        </details>
      ))}
      {ref.data && lists.length === 0 && <div className="muted">No list has that.</div>}
    </div>
  );
}
