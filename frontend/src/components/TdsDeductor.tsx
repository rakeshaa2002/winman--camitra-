// The deductor and the responsible person of one year. Which boxes there are depends on the Act and on the type of deductor.
import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { errorText } from "../format";
import { tds, told } from "../tdsApi";
import type { Box, BoxValues, Header } from "../tdsApi";
import type { Aim } from "./GstGrid";
import { Masked } from "./TdsBits";

const ADDRESS = ["door", "building", "post", "road", "area", "city", "district", "state", "pincode", "country", "mobile_code", "mobile", "std", "phone", "email"];

export default function TdsDeductor({ head, aim, onDirty }: { head: Header; aim: Aim | null; onDirty: (dirty: boolean) => void }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["tds-deductor", head.id], queryFn: () => tds.deductor(head.id), staleTime: 0 });
  const [draft, setDraft] = useState<BoxValues>({});
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [type, setType] = useState<string | null>(null);
  const [note, setNote] = useState<{ ok: boolean; text: string } | null>(null);
  const [asking, setAsking] = useState<string[] | null>(null); // boxes that would be written over
  const dirty = Object.keys(draft).length > 0 || Object.keys(answers).length > 0;
  useEffect(() => { onDirty(dirty); return () => onDirty(false); }, [dirty]); // eslint-disable-line react-hooks/exhaustive-deps
  const d = q.data;
  useEffect(() => {
    const box = aim && d ? document.querySelector<HTMLElement>(`.tds-form [name="${CSS.escape(aim.field)}"]`) : null;
    box?.scrollIntoView({ block: "center" });
    box?.focus({ preventScroll: true });
  }, [aim, !d]); // eslint-disable-line react-hooks/exhaustive-deps
  if (q.error) return <div className="alert err">{errorText(q.error)}</div>;
  if (!d) return <div className="muted">Loading…</div>;
  const can = head.can.PREPARE && !head.locked && head.status !== "READY";
  const value = (k: string) => draft[k] ?? d.data[k] ?? "";
  const set = (k: string, v: string | boolean) => { setDraft((x) => ({ ...x, [k]: v })); setNote(null); };
  const after = async (text: string) => { await q.refetch(); setDraft({}); setAnswers({}); setNote({ ok: true, text }); qc.invalidateQueries({ queryKey: ["tds-return", head.id] }); };
  const save = async (e?: React.FormEvent) => {
    e?.preventDefault();
    try { await tds.saveDeductor(head.id, { data: draft, ...(Object.keys(answers).length ? { answers } : {}) }); await after("Saved."); } catch (x) { setNote({ ok: false, text: errorText(x) }); }
  };
  const every = [...d.deductor, ...d.person], labelOf = (k: string) => every.find((b) => b.key === k)?.label ?? k;
  const shown = (k: string, v: string | boolean) => every.find((b) => b.key === k)?.options.find((o) => o.value === v)?.label ?? String(v);
  const take = async (over: string[]) => { setAsking(null); try { const x = await tds.fromClient(head.id, over); await after(x.taken.length ? `Taken from the client: ${x.taken.map(labelOf).join(", ")}.` : "The client record has nothing new."); } catch (x) { setNote({ ok: false, text: errorText(x) }); } };
  const copyAddress = () => { const have = d.person.map((b) => b.key); setDraft((x) => ({ ...x, ...Object.fromEntries(ADDRESS.filter((k) => have.includes(`p_${k}`)).map((k) => [`p_${k}`, String(x[k] ?? d.data[k] ?? "")])) })); };
  const missing = new Set(d.missing.map((m) => m.key));

  const field = (b: Box) => {
    const v = value(b.key), common = { name: b.key, disabled: !can, className: b.kind === "list" || b.kind === "choice" ? "select" : "input", "aria-invalid": missing.has(b.key) && !v ? true : undefined };
    if (b.kind === "yes") return <label key={b.key} className="row tick-line"><input type="checkbox" name={b.key} disabled={!can} checked={v === true || v === "Y"} onChange={(e) => set(b.key, e.target.checked)} />{b.label}</label>;
    return (
      <label key={b.key} className={`field${["name", "dept_name", "p_name", "ministry_other"].includes(b.key) ? " two" : ""}`}><span>{b.label}{b.needed && <i className="must" title="Needed for the return">*</i>}{b.hint && <em className="small"> {b.hint}</em>}</span>
        {b.options.length ? <select {...common} value={String(v)} onChange={(e) => set(b.key, e.target.value)}><option value="" />{b.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select>
          : <span className="row with-show"><input {...common} type={b.kind === "email" ? "email" : "text"} inputMode={b.kind === "digits" ? "numeric" : undefined} maxLength={b.size} style={b.kind === "pan" ? { textTransform: "uppercase" } : undefined} value={String(v)} onChange={(e) => set(b.key, e.target.value)} />
            {b.kind === "pan" && String(d.data[b.key] ?? "").includes("•") && !(b.key in draft) && <Masked number=" " what={b.key === "pan" ? "deductor" : "person"} id={head.id} can={head.can.PAN} />}</span>}
      </label>
    );
  };
  return (
    <form className="stack tds-form" onSubmit={save} onKeyDown={(e) => { if (e.key === "s" && e.ctrlKey) { e.preventDefault(); save(); } }}>
      {d.copied && <div className="alert info">Taken over from another year. Check it and save it for {head.words.year} {head.fy}.</div>}
      {d.missing.length > 0 && <div className="alert warn">Still needed for the return: {d.missing.map((m) => m.label).join(", ")}.</div>}
      {note && <div className={`alert ${note.ok ? "info" : "err"}`} role={note.ok ? "status" : "alert"}>{note.text}</div>}
      <section className="card stack">
        <div className="row"><h2 className="grow">{head.words.deductor}</h2>{can && Object.keys(d.client_has).length > 0 && <button type="button" className="btn sm" onClick={() => (d.differs.length ? setAsking(d.differs) : take([]))}>Fill from the client record</button>}</div>
        {asking && <div className="alert warn stack"><b>These boxes have something else already. Which should be written over?</b>
          {d.differs.map((k) => <label key={k} className="row"><input type="checkbox" checked={asking.includes(k)} onChange={(e) => setAsking(e.target.checked ? [...asking, k] : asking.filter((x) => x !== k))} />{labelOf(k)}: {shown(k, d.data[k])} → {shown(k, d.client_has[k])}</label>)}
          <div className="row"><button type="button" className="btn sm primary" onClick={() => take(asking)}>Take over</button><button type="button" className="btn sm" onClick={() => setAsking(null)}>Cancel</button></div></div>}
        <div className="boxes">
          <div className="field-shown"><span>TAN</span><b><Masked number={head.tan} what="tan" id={head.tan_id} can={head.can.PAN} /></b></div>
          <label className="field"><span>{head.words.deductor} type<i className="must">*</i></span><select className="select" name="deductor_type" disabled={!can} value={type ?? d.deductor_type} onChange={async (e) => { setType(e.target.value); try { await tds.saveDeductor(head.id, { data: draft, deductor_type: e.target.value }); await after("Saved. The boxes below are those of this type."); } catch (x) { setNote({ ok: false, text: errorText(x) }); } setType(null); }}><option value="" />{d.types.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select></label>
          {d.deductor.map(field)}
        </div>
      </section>
      <section className="card stack">
        <div className="row"><h2 className="grow">Responsible person</h2>{can && <button type="button" className="btn sm" onClick={copyAddress}>{told(head, "Copy deductor's address")}</button>}</div>
        <div className="boxes">{d.person.map(field)}</div>
      </section>
      {d.since_last.length > 0 && <section className="card stack"><h2>For this return</h2><div className="boxes">{d.since_last.map((b) => <label key={b.key} className="field two"><span>{b.label}<i className="must">*</i></span><select className="select" name={b.key} disabled={!can} value={answers[b.key] ?? d.answers[b.key] ?? ""} onChange={(e) => setAnswers((x) => ({ ...x, [b.key]: e.target.value }))}><option value="" />{b.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select></label>)}</div></section>}
      {can && <div className="row form-foot"><span className="grow muted small">{dirty ? "Not saved yet." : ""}</span><button className="btn primary" disabled={!dirty && !d.copied}>Save</button></div>}
    </form>
  );
}
